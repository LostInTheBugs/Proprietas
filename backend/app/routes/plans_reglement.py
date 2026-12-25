"""Plans de règlement (tâche 143) : suivi des sommes dues décidées en AG.

Le syndic crée un plan (saisie des montants) depuis la page d'une résolution d'AG ou depuis la
page « Suivi des sommes dues ». Chaque copropriétaire ne reçoit QUE sa ligne : le filtrage est fait
côté serveur (lignes dont le propriétaire actuel du lot principal est l'utilisateur connecté).
"""
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core import audit
from app.core.database import get_db
from app.core.deps import get_current_user, require_syndic
from app.core.money import D, arrondi
from app.models.copropriete import Copropriete
from app.models.exercice import Exercice
from app.models.lot import Lot
from app.models.plan_reglement import PlanReglement, PlanReglementLigne, PlanReglementRappel
from app.models.user import User
from app.routes.copro import get_or_create_copro
from app.schemas import (
    PlanReglementApercuOut,
    PlanReglementArrieresIn,
    PlanReglementArrieresOut,
    PlanReglementCreditIn,
    PlanReglementEnvoiOut,
    PlanReglementEnsembleOut,
    PlanReglementIn,
    PlanReglementLigneOut,
    PlanReglementMajIn,
    PlanReglementOut,
    PlanReglementRappelIn,
    PlanReglementRappelOut,
    PlanReglementTableauBordOut,
)
from app.services import ensembles
from app.services import plans_reglement as svc
from app.services.plan_reglement_pdf import generer_courriers_pdf

router = APIRouter(prefix="/api/plans-reglement", tags=["plans-reglement"])


def _plan_ou_404(db: Session, copro: Copropriete, plan_id: int) -> PlanReglement:
    plan = db.query(PlanReglement).filter(PlanReglement.id == plan_id,
                                          PlanReglement.copropriete_id == copro.id).first()
    if plan is None:
        raise HTTPException(404, "Plan de règlement introuvable")
    return plan


def _avancement(db: Session, copro: Copropriete):
    plans = svc.plans_de_la_copro(db, copro)
    return plans, svc.calcul_avancement(db, copro, plans)


def _ligne_visible(ligne: PlanReglementLigne, personne: User | None, user: User) -> bool:
    return user.role == "syndic" or (personne is not None and personne.id == user.id)


def _plan_out(db: Session, plan: PlanReglement, av: dict, user: User,
              plans_tous: list[PlanReglement] | None = None) -> PlanReglementOut:
    lignes = []
    total_du = total_verse = total_reste = D(0)
    for ligne in plan.lignes:
        info = av.get((plan.id, ligne.id))
        if info is None:
            continue
        personne = svc.proprietaire(db, ligne)
        if not _ligne_visible(ligne, personne, user):
            continue
        lot = ligne.lot if ligne.lot is not None else db.get(Lot, ligne.lot_id)
        membres = ensembles.membres(db, lot) if lot is not None else []
        appel = ligne.appel
        appel_ex = db.get(Exercice, appel.exercice_id) if appel is not None else None
        lignes.append(PlanReglementLigneOut(
            id=ligne.id, lot_id=ligne.lot_id, lot_numero=lot.numero if lot is not None else "",
            libelle_ensemble=ensembles.libelle(membres) if membres else "",
            personne_id=personne.id if personne is not None else None,
            personne_nom=(f"{personne.prenom} {personne.nom}".strip()
                          if personne is not None else "—"),
            personne_email=(personne.email if personne is not None else ""),
            adresse=((personne.adresse or "") if personne is not None else ""),
            notification_postale=bool(personne.notification_postale) if personne is not None else False,
            montant_du=info["montant_du"], verse=info["verse"], reste=info["reste"],
            echeance=info["echeance"], rappel_actif=bool(ligne.rappel_actif),
            statut=info["statut"], statut_label=svc.LIBELLES_STATUT[info["statut"]],
            appel_id=ligne.appel_id, appel_libelle=appel.libelle if appel is not None else "",
            appel_exercice_id=appel.exercice_id if appel is not None else None,
            appel_exercice_annee=appel_ex.annee if appel_ex is not None else None,
            appele=bool(info.get("appele")),
            credit_impute=bool(ligne.credit_impute),
        ))
        if info["montant_du"] > 0:
            total_du = arrondi(total_du + info["montant_du"])
            total_verse = arrondi(total_verse + info["verse"])
            if info["reste"] > 0:
                total_reste = arrondi(total_reste + info["reste"])
    ag_date = svc.date_ag(db, plan)
    return PlanReglementOut(
        id=plan.id, libelle=plan.libelle, resolution_id=plan.resolution_id,
        ag_date=ag_date, date_constat=plan.date_constat, echeance=plan.echeance,
        statut=plan.statut,
        rappel_periodicite_mois=plan.rappel_periodicite_mois,
        rappel_destinataires=plan.rappel_destinataires,
        rappel_j30=bool(plan.rappel_j30), rappel_lendemain=bool(plan.rappel_lendemain),
        lignes=lignes, total_du=total_du, total_verse=total_verse, total_reste=total_reste,
        cree_le=plan.cree_le,
    )


@router.get("", response_model=list[PlanReglementOut])
def liste(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Plans de règlement de la copropriété. Un copropriétaire ne reçoit que ses propres lignes."""
    copro = get_or_create_copro(db, user)
    plans, av = _avancement(db, copro)
    out = []
    for plan in plans:
        sortie = _plan_out(db, plan, av, user)
        if user.role == "syndic" or sortie.lignes:
            out.append(sortie)
    return out


@router.post("", response_model=PlanReglementOut)
def creer(data: PlanReglementIn, request: Request, db: Session = Depends(get_db),
          user: User = Depends(require_syndic)):
    """Crée un plan de règlement (montants saisis à partir de la décision d'AG)."""
    copro = get_or_create_copro(db, user)
    plan = svc.creer_plan(db, copro, data, user)
    audit.enregistrer(db, "plan_reglement_cree", user=user, copro_id=copro.id, request=request,
                      detail=f"« {plan.libelle} » — échéance {plan.echeance:%d/%m/%Y}, "
                             f"{len(plan.lignes)} ligne(s)")
    db.commit()
    db.refresh(plan)
    _, av = _avancement(db, copro)
    return _plan_out(db, plan, av, user)


@router.get("/tableau-bord", response_model=PlanReglementTableauBordOut)
def tableau_bord(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Tuile « Sommes dues » : synthèse pour le syndic, SES lignes pour un copropriétaire."""
    copro = get_or_create_copro(db, user)
    return PlanReglementTableauBordOut(**svc.tableau_bord(db, copro, user))


@router.get("/ensembles", response_model=list[PlanReglementEnsembleOut])
def liste_ensembles(db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Ensembles de lots (lot principal + annexes) et propriétaires actuels : pré-remplissage du tableau."""
    copro = get_or_create_copro(db, user)
    out = []
    for groupe in ensembles.ensembles(db, copro.id):
        lot = groupe[0]
        p = db.get(User, lot.proprietaire_id) if lot.proprietaire_id else None
        out.append(PlanReglementEnsembleOut(
            lot_id=lot.id, lot_numero=lot.numero, libelle=ensembles.libelle(groupe),
            personne_id=p.id if p is not None else None,
            personne_nom=(f"{p.prenom} {p.nom}".strip() if p is not None else "—"),
            personne_email=(p.email if p is not None else ""),
            adresse=((p.adresse or "") if p is not None else ""),
            notification_postale=bool(p.notification_postale) if p is not None else False,
        ))
    return out


@router.get("/{plan_id}", response_model=PlanReglementOut)
def detail(plan_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    copro = get_or_create_copro(db, user)
    plan = _plan_ou_404(db, copro, plan_id)
    plans, av = _avancement(db, copro)
    out = _plan_out(db, plan, av, user, plans)
    if user.role != "syndic" and not out.lignes:
        raise HTTPException(404, "Plan de règlement introuvable")
    return out


@router.put("/{plan_id}", response_model=PlanReglementOut)
def modifier(plan_id: int, data: PlanReglementMajIn, request: Request,
             db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Modifie le plan : réglages, statut, montants et échéances ligne par ligne."""
    copro = get_or_create_copro(db, user)
    plan = _plan_ou_404(db, copro, plan_id)
    if data.libelle is not None:
        plan.libelle = data.libelle.strip() or plan.libelle
    if data.echeance is not None:
        if data.echeance < plan.date_constat:
            raise HTTPException(422, "L'échéance ne peut pas précéder la date du constat.")
        plan.echeance = data.echeance
    if data.statut is not None:
        if data.statut not in ("actif", "clos"):
            raise HTTPException(422, "Statut invalide (actif ou clos).")
        plan.statut = data.statut
    if data.rappel_periodicite_mois is not None:
        if data.rappel_periodicite_mois not in svc.PERIODICITES:
            raise HTTPException(422, "Périodicité de rappel invalide (0, 1, 2, 3 ou 6 mois).")
        plan.rappel_periodicite_mois = data.rappel_periodicite_mois
    if data.rappel_destinataires is not None:
        if data.rappel_destinataires not in svc.DESTINATAIRES:
            raise HTTPException(422, "Destinataires invalides.")
        plan.rappel_destinataires = data.rappel_destinataires
    if data.rappel_j30 is not None:
        plan.rappel_j30 = data.rappel_j30
    if data.rappel_lendemain is not None:
        plan.rappel_lendemain = data.rappel_lendemain
    if data.lignes is not None:
        par_lot = {l.lot_id: l for l in plan.lignes}
        for l in data.lignes:
            lot = db.query(Lot).filter(Lot.id == l.lot_id, Lot.copropriete_id == copro.id).first()
            if lot is None:
                raise HTTPException(422, f"Lot {l.lot_id} introuvable dans cette copropriété.")
            principal = ensembles.principal(db, lot)
            existante = par_lot.get(principal.id)
            if existante is None:
                existante = PlanReglementLigne(lot_id=principal.id,
                                               personne_id=principal.proprietaire_id,
                                               montant_du=arrondi(D(l.montant_du)),
                                               echeance=l.echeance, rappel_actif=l.rappel_actif)
                plan.lignes.append(existante)
                par_lot[principal.id] = existante
            else:
                existante.montant_du = arrondi(D(l.montant_du))
                existante.echeance = l.echeance
                existante.rappel_actif = l.rappel_actif
    audit.enregistrer(db, "plan_reglement_modifie", user=user, copro_id=copro.id, request=request,
                      detail=f"« {plan.libelle} » — statut {plan.statut}")
    db.commit()
    db.refresh(plan)
    plans, av = _avancement(db, copro)
    return _plan_out(db, plan, av, user)


@router.post("/{plan_id}/rappels/apercu", response_model=PlanReglementApercuOut)
def apercu(plan_id: int, data: PlanReglementRappelIn, db: Session = Depends(get_db),
           user: User = Depends(require_syndic)):
    """Aperçu du rappel avant envoi (tous les débiteurs ou une seule ligne)."""
    copro = get_or_create_copro(db, user)
    plan = _plan_ou_404(db, copro, plan_id)
    plans, av = _avancement(db, copro)
    if data.ligne_id is not None and not any(l.id == data.ligne_id for l in plan.lignes):
        raise HTTPException(404, "Ligne introuvable dans ce plan")
    return PlanReglementApercuOut(**svc.apercu_rappels(db, copro, plan, av, data.ligne_id))


@router.post("/{plan_id}/rappels/envoyer", response_model=PlanReglementEnvoiOut)
def envoyer_rappel(plan_id: int, data: PlanReglementRappelIn, request: Request,
                   db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Envoie un rappel maintenant (tous les débiteurs ou un seul) et journalise chaque envoi."""
    copro = get_or_create_copro(db, user)
    plan = _plan_ou_404(db, copro, plan_id)
    if plan.statut != "actif":
        raise HTTPException(409, "Plan clos : aucun rappel n'est envoyé.")
    plans, av = _avancement(db, copro)
    if data.ligne_id is not None and not any(l.id == data.ligne_id for l in plan.lignes):
        raise HTTPException(404, "Ligne introuvable dans ce plan")
    stats = svc.envoyer_rappels(db, copro, plan, av, "manuel", data.ligne_id,
                                syndic_nom=(user.nom or None))
    audit.enregistrer(db, "plan_reglement_rappel", user=user, copro_id=copro.id, request=request,
                      detail=f"« {plan.libelle} » — {stats['envoyes']} envoyé(s), "
                             f"{stats['sans_email']} sans e-mail, {len(stats['erreurs'])} erreur(s)")
    db.commit()
    return PlanReglementEnvoiOut(envoyes=stats["envoyes"], sans_email=stats["sans_email"],
                                 deja_envoyes=stats["deja_envoyes"], erreurs=stats["erreurs"])


@router.get("/{plan_id}/rappels", response_model=list[PlanReglementRappelOut])
def historique_rappels(plan_id: int, db: Session = Depends(get_db),
                       user: User = Depends(require_syndic)):
    """Historique des rappels du plan (date, destinataire, type, résultat)."""
    copro = get_or_create_copro(db, user)
    plan = _plan_ou_404(db, copro, plan_id)
    out = []
    for r in (db.query(PlanReglementRappel).filter(PlanReglementRappel.plan_id == plan.id)
              .order_by(PlanReglementRappel.date_envoi.desc(), PlanReglementRappel.id.desc()).all()):
        lot_numero = r.ligne.lot.numero if r.ligne is not None and r.ligne.lot is not None else ""
        out.append(PlanReglementRappelOut(
            id=r.id, plan_id=r.plan_id, ligne_id=r.ligne_id, lot_numero=lot_numero,
            personne_nom=(f"{r.personne.prenom} {r.personne.nom}".strip()
                          if r.personne is not None else ""),
            email=r.email or "", type=r.type, jour=r.jour, date_envoi=r.date_envoi,
            statut=r.statut, reste=r.reste or D(0), message=r.message or "",
        ))
    return out


@router.get("/{plan_id}/courriers.pdf")
def courriers_pdf(plan_id: int, ligne_id: int | None = None, db: Session = Depends(get_db),
                  user: User = Depends(require_syndic)):
    """Courrier(s) de rappel en PDF : une lettre par copropriétaire débiteur (ou une seule ligne)."""
    copro = get_or_create_copro(db, user)
    plan = _plan_ou_404(db, copro, plan_id)
    plans, av = _avancement(db, copro)
    elements = [e for e in svc.courriers_a_envoyer(db, plan, av) if e["debiteur"]]
    if ligne_id is not None:
        elements = [e for e in elements if e["ligne_id"] == ligne_id]
        if not elements:
            raise HTTPException(404, "Aucun courrier pour cette ligne (ligne soldée, crédit ou inconnue).")
    if not elements:
        raise HTTPException(404, "Aucun débiteur à relancer sur ce plan.")
    syndic_nom = (user.nom or "").strip() or "Le syndic"
    pdf = generer_courriers_pdf(copro, plan, elements, svc.date_ag(db, plan), syndic_nom)
    base = (f"courrier-rappel-plan-{plan.id}-lot-{elements[0]['ligne'].lot.numero}"
            if ligne_id is not None else f"courriers-rappel-plan-{plan.id}")
    nom = "".join(c if c.isalnum() or c in "-_." else "-" for c in base) + ".pdf"
    return Response(content=pdf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{nom}"'})


# ---------- Appel des arriérés (tâche 146) ----------
@router.get("/{plan_id}/arrieres/apercu", response_model=PlanReglementArrieresOut)
def apercu_arrieres(plan_id: int, date_emission: str | None = None, db: Session = Depends(get_db),
                    user: User = Depends(require_syndic)):
    """Ce que « Appeler les arriérés » créerait à cette date d'émission (un appel par débiteur)."""
    copro = get_or_create_copro(db, user)
    plan = _plan_ou_404(db, copro, plan_id)
    if date_emission is None:
        date_em = date.today()
    else:
        try:
            date_em = date.fromisoformat(date_emission)
        except ValueError:
            raise HTTPException(422, "Date d'émission invalide : format attendu AAAA-MM-JJ.")
        if not 2000 <= date_em.year <= 2100:
            raise HTTPException(422, "Date d'émission invalide : l'année doit être comprise "
                                     "entre 2000 et 2100.")
    return PlanReglementArrieresOut(**svc.apercu_arrieres(db, copro, plan, date_em))


@router.post("/{plan_id}/arrieres/appeler", response_model=PlanReglementArrieresOut)
def appeler_arrieres(plan_id: int, data: PlanReglementArrieresIn, request: Request,
                     db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Crée UN appel d'arriérés par ligne débitrice (aucun doublon, aucun appel pour un crédit)."""
    copro = get_or_create_copro(db, user)
    plan = _plan_ou_404(db, copro, plan_id)
    res = svc.appeler_arrieres(db, copro, plan, data.date_emission or date.today())
    ex, ap = res["exercice"], res["apercu"]
    audit.enregistrer(db, "plan_reglement_arrieres_appeles", user=user, copro_id=copro.id, request=request,
                      detail=f"« {plan.libelle} » — {res['appels_crees']} appel(s) d'arriérés dans l'exercice "
                             f"{ex.annee}, total {ap['total']:.2f} €")
    db.commit()
    return PlanReglementArrieresOut(**ap)


@router.post("/{plan_id}/lignes/{ligne_id}/imputer-credit")
def imputer_credit(plan_id: int, ligne_id: int, data: PlanReglementCreditIn, request: Request,
                   db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Impute le crédit d'une ligne (montant négatif) sur les provisions de l'exercice choisi."""
    copro = get_or_create_copro(db, user)
    plan = _plan_ou_404(db, copro, plan_id)
    ligne = next((l for l in plan.lignes if l.id == ligne_id), None)
    if ligne is None:
        raise HTTPException(404, "Ligne introuvable dans ce plan")
    res = svc.imputer_credit(db, copro, plan, ligne, data.exercice_annee)
    audit.enregistrer(db, "plan_reglement_credit_impute", user=user, copro_id=copro.id, request=request,
                      detail=f"« {plan.libelle} » — ligne #{ligne.id} : crédit {res['credit']:.2f} € imputé "
                             f"sur l'exercice {res['exercice_annee']} ({len(res['avoirs'])} avoir(s))")
    db.commit()
    return {**res, "credit": float(res["credit"]), "impute": float(res["impute"]),
            "avoirs": [{**a, "montant": float(a["montant"])} for a in res["avoirs"]]}
