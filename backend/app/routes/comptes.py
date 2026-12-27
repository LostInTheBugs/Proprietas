from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.deps import get_current_user, require_syndic
from app.models.user import User, UserCopro
from app.models.lot import Lot
from app.models.exercice import Exercice, BudgetLine
from app.models.appel import AppelFonds, AppelLot
from app.models.mouvement import Mouvement
from app.models.contrat import Contrat
from app.models.document import Document
from app.core.scoping import get_owned, get_owned_via
from app.routes.copro import get_or_create_copro
from app.services.country_rules import repartir_par_tantiemes
from app.services.fonds_travaux import cotisation_fonds_travaux
from app.services.regime import regime_copro
from app.core.money import D, arrondi, somme
from app.schemas import (
    AvancePersonneOut, FactureAPayerOut, PayerIn,
    MouvementsGroupeIn,
    ExerciceIn, ExerciceOut, BudgetLineIn, BudgetLineOut, GenerationAppelsIn,
    AppelIn, AppelModifIn, AppelOut, AppelLotOut, ChargesRecuperablesOut, ComptesParAnneeOut, MouvementIn, MouvementOut, RecapOut, EtatDateLot,
    RegularisationIn, RegularisationOut, ReclasserIn, EnsembleSolde,
)
from app.core import audit
from app.services import appels_provisions, avances, cles, factures, idempotence, regularisation, reprise
from app.services.soldes import totaux_lot
from app.services import ensembles
from app.services.exercices import exiger_date_dans_exercice, exiger_ouvert

router = APIRouter(prefix="/api", tags=["comptes"])


def get_exercice(db: Session, exercice_id: int, copro) -> Exercice:
    return get_owned(db, Exercice, exercice_id, copro, label="Exercice")


def _lots_du_coproprietaire(db: Session, copro, user: User) -> set[int]:
    """Lots (annexes comprises, même propriétaire) dont ce copropriétaire est propriétaire."""
    return {lot_id for (lot_id,) in db.query(Lot.id).filter(
        Lot.copropriete_id == copro.id, Lot.proprietaire_id == user.id)}


# ---------- Exercices ----------
def _approbation_ag(ex: Exercice) -> bool:
    """L'approbation vient-elle d'une résolution adoptée en AG (sinon : date saisie à la main, par exemple pour un
    exercice approuvé avant Proprietas) ?"""
    if ex.comptes_approuves_le is None:
        return False
    from sqlalchemy.orm import object_session
    from app.models.ag import AG, Resolution
    return object_session(ex).query(Resolution).join(AG, Resolution.ag_id == AG.id).filter(
        Resolution.exercice_id == ex.id, Resolution.nature == "approbation_comptes",
        Resolution.statut == "adoptee", AG.date == ex.comptes_approuves_le).first() is not None


def _exercice_out(ex: Exercice) -> ExerciceOut:
    return ExerciceOut(id=ex.id, annee=ex.annee, cloture=ex.cloture,
                       comptes_approuves_le=ex.comptes_approuves_le, fonds_travaux_montant=ex.fonds_travaux_montant,
                       approbation_ag=_approbation_ag(ex),
                       budget_total=arrondi(somme(b.montant for b in ex.budget_lines)))


def _controler_approbation(data: ExerciceIn) -> None:
    """Approbation des comptes par l'AG : exercice clôturé, date passée, pas avant l'exercice."""
    d = data.comptes_approuves_le
    if d is None:
        return
    if not data.cloture:
        raise HTTPException(422, "Les comptes ne peuvent être approuvés que sur un exercice clôturé.")
    if d > date.today():
        raise HTTPException(422, "La date d'approbation des comptes ne peut pas être dans le futur.")
    if d.year < data.annee:
        raise HTTPException(422, f"Les comptes de l'exercice {data.annee} ne peuvent pas avoir été "
                                 f"approuvés avant {data.annee}.")


@router.get("/exercices", response_model=list[ExerciceOut])
def list_exercices(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    copro = get_or_create_copro(db, user)
    exercices = db.query(Exercice).filter(Exercice.copropriete_id == copro.id).order_by(Exercice.annee.desc()).all()
    return [_exercice_out(ex) for ex in exercices]


@router.post("/exercices", response_model=ExerciceOut)
def create_exercice(data: ExerciceIn, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    if db.query(Exercice).filter(Exercice.copropriete_id == copro.id, Exercice.annee == data.annee).first():
        raise HTTPException(400, "Cet exercice existe déjà")
    _controler_approbation(data)
    ex = Exercice(copropriete_id=copro.id, annee=data.annee, cloture=data.cloture,
                  comptes_approuves_le=data.comptes_approuves_le,
                  fonds_travaux_montant=data.fonds_travaux_montant)
    db.add(ex)
    db.commit()
    db.refresh(ex)
    return _exercice_out(ex)


@router.put("/exercices/{exercice_id}", response_model=ExerciceOut)
def update_exercice(exercice_id: int, data: ExerciceIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    _controler_approbation(data)
    avant = ex.comptes_approuves_le
    ex.annee = data.annee
    ex.cloture = data.cloture
    ex.comptes_approuves_le = data.comptes_approuves_le
    ex.fonds_travaux_montant = data.fonds_travaux_montant
    if avant != ex.comptes_approuves_le:
        # Saisie à la main (hors vote d'une résolution) : tracée, et affichée comme telle (approbation_ag).
        audit.enregistrer(db, "approbation_comptes_saisie", user=user, copro_id=copro.id, request=request,
                          detail=f"exercice {ex.annee} : "
                                 + (f"approuvé le {ex.comptes_approuves_le:%d/%m/%Y}" if ex.comptes_approuves_le
                                    else "approbation retirée"))
    db.commit()
    db.refresh(ex)
    return _exercice_out(ex)


@router.delete("/exercices/{exercice_id}")
def delete_exercice(exercice_id: int, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    if any(a.reprise_etat_id is not None for a in ex.appels):
        raise HTTPException(422, "Cet exercice porte un appel de reprise de l'historique : "
                                 "il ne peut pas être supprimé.")
    db.delete(ex)
    db.commit()
    return {"ok": True}


# ---------- Budget ----------
@router.get("/exercices/{exercice_id}/budget", response_model=list[BudgetLineOut])
def get_budget(exercice_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    return ex.budget_lines


def _controler_ligne_budget(data: BudgetLineIn) -> None:
    if data.montant is None or data.montant < 0:
        raise HTTPException(422, "Le montant d'une ligne de budget ne peut pas être négatif.")
    from app.services.annexes_comptables import GROUPES
    if data.categorie not in GROUPES:
        raise HTTPException(422, f"Catégorie de charges inconnue : {data.categorie}.")


@router.post("/exercices/{exercice_id}/budget", response_model=BudgetLineOut)
def add_budget_line(exercice_id: int, data: BudgetLineIn, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    _controler_ligne_budget(data)
    cles.controler(db, copro.id, data.cle_id)
    line = BudgetLine(exercice_id=ex.id, **data.model_dump())
    db.add(line)
    db.commit()
    db.refresh(line)
    return line


@router.put("/budget/{line_id}", response_model=BudgetLineOut)
def update_budget_line(line_id: int, data: BudgetLineIn, db: Session = Depends(get_db),
                       user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    line = get_owned_via(db, BudgetLine, Exercice, line_id, copro, "exercice_id", label="Ligne")
    _controler_ligne_budget(data)
    cles.controler(db, copro.id, data.cle_id)
    for champ, valeur in data.model_dump().items():
        setattr(line, champ, valeur)
    db.commit()
    db.refresh(line)
    return line


@router.delete("/budget/{line_id}")
def delete_budget_line(line_id: int, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    line = get_owned_via(db, BudgetLine, Exercice, line_id, copro, "exercice_id", label="Ligne")
    db.delete(line)
    db.commit()
    return {"ok": True}


# ---------- Appels de fonds ----------
def _etat_mouvements(db: Session, appel_id: int) -> tuple[int, int]:
    """(nombre d'encaissements imputés, nombre total de mouvements rattachés) à l'appel."""
    q = db.query(Mouvement).filter(Mouvement.appel_id == appel_id)
    return q.filter(Mouvement.type == "encaissement").count(), q.count()


def _eur(v) -> str:
    return f"{D(v or 0):.2f}".replace(".", ",")


def _resume_appel(appel: AppelFonds, parts=None) -> str:
    """Résumé lisible d'un appel (avant/après au journal d'audit)."""
    echeance = f"{appel.date_echeance:%d/%m/%Y}" if appel.date_echeance else "—"
    morceaux = [
        f"« {appel.libelle} », émis le {appel.date_emission:%d/%m/%Y}, échéance {echeance}",
        f"total {_eur(appel.montant_total)} €, fonds de travaux {_eur(appel.fonds_travaux_montant)} €",
    ]
    src = appel.parts if parts is None else parts
    details = []
    for p in src:
        if isinstance(p, dict):
            lot_id, mc, mf = p["lot_id"], p["montant_charges"], p["montant_fonds_travaux"]
        else:
            lot_id, mc, mf = p.lot_id, p.montant_charges, p.montant_fonds_travaux
        details.append(f"lot #{lot_id} : {_eur(mc)} + {_eur(mf)} FT")
    if details:
        morceaux.append("parts : " + ", ".join(details))
    return " ; ".join(morceaux)


@router.get("/exercices/{exercice_id}/appels", response_model=list[AppelOut])
def list_appels(exercice_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Appels de l'exercice ; un copropriétaire ne reçoit que ses parts, sans total collectif."""
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    appels = db.query(AppelFonds).filter(AppelFonds.exercice_id == ex.id).order_by(AppelFonds.date_emission).all()
    if user.role == "syndic":
        return [_appel_out(db, a) for a in appels]
    lots_visibles = _lots_du_coproprietaire(db, copro, user)
    return [_appel_out(db, a, lots_visibles) for a in appels]


@router.post("/exercices/{exercice_id}/appels", response_model=AppelOut)
def create_appel(exercice_id: int, data: AppelIn, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    exiger_ouvert(ex)
    exiger_date_dans_exercice(ex, data.date_emission, provisions=(data.nature or "provisions") == "provisions")
    lots = db.query(Lot).filter(Lot.copropriete_id == ex.copropriete_id).all()
    if not lots:
        raise HTTPException(400, "Créez d'abord des lots avec des tantièmes")
    if data.montant_total is None or data.montant_total <= 0:
        raise HTTPException(422, "Le montant d'un appel de fonds doit être positif (un trop-perçu se rend par la "
                                 "régularisation des charges).")
    cles.controler(db, copro.id, data.cle_id)

    # Cotisation de l'exercice : montant voté (Comptes) s'il est saisi, sinon taux × montant de l'appel.
    # Avec un montant voté, un appel manuel de provisions en porte sa quote-part du budget voté
    # (montant voté × montant de l'appel / budget de l'exercice), plafonnée au reste à appeler de l'année :
    # des appels de 2 800 sur un budget de 11 200 portent chacun 1 200 d'un montant voté de 4 800, et la
    # somme des parts ne dépasse jamais le montant voté. Sans budget voté (0), il porte tout le reste à appeler.
    if data.inclut_fonds_travaux and data.nature != "travaux":
        if ex.fonds_travaux_montant is not None:
            vote = cotisation_fonds_travaux(copro, ex)     # 0 si fonds inactif ou avant « fonds de travaux depuis »
            budget = arrondi(somme(D(b.montant or 0) for b in ex.budget_lines))
            deja = somme(D(x.montant_fonds_travaux or 0)
                         for a in ex.appels if a.reprise_etat_id is None for x in a.parts)
            reste = max(D(0), vote - deja)
            cotisation = arrondi(vote * data.montant_total / budget) if budget > 0 else reste
            cotisation = min(cotisation, reste)
        else:
            cotisation = cotisation_fonds_travaux(copro, ex, base=data.montant_total)
    else:
        cotisation = D(0)
    appel = AppelFonds(
        exercice_id=ex.id,
        libelle=data.libelle,
        date_emission=data.date_emission,
        date_echeance=data.date_echeance,
        montant_total=data.montant_total,
        # Appel de travaux : jamais de cotisation au fonds de travaux (assise sur le budget, art. 14-2-1).
        inclut_fonds_travaux=cotisation > 0,
        fonds_travaux_montant=D(0),
        cle_id=data.cle_id,
        nature=data.nature,
    )
    db.add(appel)
    db.flush()

    # Charges : sur une seule clé, ou comme le budget de l'exercice, clé par clé (services/cles.py).
    # Fonds de travaux : par les tantièmes généraux.
    # Appel de travaux sans clé : tantièmes généraux (cles.repartir avec None), pas « comme le budget ».
    charges = (cles.repartir(db, copro.id, data.montant_total, data.cle_id)
               if data.cle_id is not None or data.nature == "travaux"
               else cles.repartir_selon_budget(db, copro.id, ex.id, data.montant_total))
    fonds = ({p["lot"].id: p["montant_charges"]
              for p in repartir_par_tantiemes(cotisation, lots)} if cotisation > 0 else {})
    for lot in sorted(lots, key=lambda l: l.id):
        mc, mf = charges.get(lot.id, D(0)), fonds.get(lot.id, D(0))
        if mc or mf:
            db.add(AppelLot(appel_id=appel.id, lot_id=lot.id, montant_charges=mc, montant_fonds_travaux=mf))
    appel.fonds_travaux_montant = somme(fonds.values())
    # Avertissement non bloquant : un appel saisi à la main n'est pas le budget de l'exercice.
    avertissement = None
    if "budget" in (data.libelle or "").lower():
        avertissement = ("Ce libellé mentionne « budget » : un appel de fonds saisi à la main ne compte pas "
                         "comme budget de l'exercice. Les appels de provisions se génèrent depuis les lignes "
                         "de budget (bouton « + Ligne budget »).")
    db.commit()
    db.refresh(appel)
    return _appel_out(db, appel, avertissement=avertissement)


def _appel_out(db: Session, a: AppelFonds, lots_visibles: set[int] | None = None,
               avertissement: str | None = None) -> AppelOut:
    """Un appel ; pour un copropriétaire (lots_visibles), seules ses parts sortent et les totaux sont masqués."""
    parts = []
    for p in a.parts:
        if lots_visibles is not None and p.lot_id not in lots_visibles:
            continue
        lot = db.query(Lot).filter(Lot.id == p.lot_id).first()
        # Rattachement à l'ensemble : le lot principal n'est retenu que s'il appartient à la MÊME
        # copropriété que le lot (isolation ; même règle que services/ensembles.principal).
        principal = None
        if lot is not None and lot.lot_principal_id and lot.lot_principal_id != lot.id:
            candidat = db.get(Lot, lot.lot_principal_id)
            if candidat is not None and candidat.copropriete_id == lot.copropriete_id:
                principal = candidat
        porteur = principal if principal is not None else lot
        proprietaire_nom = ""
        if porteur is not None and porteur.proprietaire_id:
            proprio = (db.query(User).join(UserCopro, UserCopro.user_id == User.id)
                       .filter(User.id == porteur.proprietaire_id,
                               UserCopro.copropriete_id == porteur.copropriete_id).first())
            if proprio is not None:
                proprietaire_nom = f"{proprio.prenom or ''} {proprio.nom or ''}".strip()
        parts.append(AppelLotOut(
            id=p.id, lot_id=p.lot_id,
            lot_numero=lot.numero if lot else f"#{p.lot_id}",
            lot_principal_id=principal.id if principal is not None else None,
            lot_principal_numero=principal.numero if principal is not None else "",
            proprietaire_nom=proprietaire_nom,
            montant_charges=p.montant_charges,
            montant_fonds_travaux=p.montant_fonds_travaux,
        ))
    paye, nb_mouvements = (0, 0) if lots_visibles is not None else _etat_mouvements(db, a.id)
    return AppelOut(
        id=a.id, exercice_id=a.exercice_id, libelle=a.libelle,
        date_emission=a.date_emission, date_echeance=a.date_echeance,
        montant_total=None if lots_visibles is not None else a.montant_total,
        inclut_fonds_travaux=a.inclut_fonds_travaux,
        fonds_travaux_montant=None if lots_visibles is not None else a.fonds_travaux_montant,
        cle_id=a.cle_id, nature=a.nature or "provisions",
        paye=paye > 0, nb_mouvements=nb_mouvements, parts=parts, avertissement=avertissement,
    )


@router.post("/exercices/{exercice_id}/appels/generer", response_model=list[AppelOut])
def generer_appels_provisions(exercice_id: int, data: GenerationAppelsIn, request: Request,
                              db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Génère les appels de provisions de l'exercice depuis le budget voté (cotisation fonds de travaux incluse)."""
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    appels = appels_provisions.generer(db, copro, ex, data.nb_appels)
    audit.enregistrer(db, "appels_provisions_generes", user=user, copro_id=copro.id, request=request,
                      detail=f"Exercice {ex.annee} — {len(appels)} appel(s) de provisions, fonds de travaux "
                             f"{somme(a.fonds_travaux_montant for a in appels):.2f} €")
    db.commit()
    return [_appel_out(db, a) for a in appels]


@router.delete("/appels/{appel_id}")
def delete_appel(appel_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    appel = get_owned_via(db, AppelFonds, Exercice, appel_id, copro, "exercice_id", label="Appel")
    ex = db.get(Exercice, appel.exercice_id)
    if appel.reprise_etat_id is not None:
        raise HTTPException(422, "Appel de reprise de l'historique : il se gère depuis l'écran Historique.")
    if appel.regularisation_de_id is not None:
        raise HTTPException(422, "Appel de régularisation des charges : il est recalculé depuis l'écran de "
                                 "régularisation et ne peut pas être supprimé ici.")
    encaissements, mouvements = _etat_mouvements(db, appel.id)
    if encaissements:
        raise HTTPException(422, f"Impossible de supprimer l'appel « {appel.libelle} » : {encaissements} "
                                 "encaissement(s) y sont déjà imputés (appel payé).")
    if mouvements:
        raise HTTPException(422, f"Impossible de supprimer l'appel « {appel.libelle} » : {mouvements} mouvement(s) "
                                 "y sont rattachés. Supprimez-les ou détachez-les d'abord.")
    exiger_ouvert(ex)
    detail = (f"Exercice {ex.annee if ex else '?'} — « {appel.libelle} », total {_eur(appel.montant_total)} €, "
              f"{len(appel.parts)} part(s)")
    # Appel d'arriérés supprimé : la ligne du plan de règlement redevient « non appelée ».
    from app.models.plan_reglement import PlanReglementLigne
    for ligne_plan in db.query(PlanReglementLigne).filter(PlanReglementLigne.appel_id == appel.id).all():
        ligne_plan.appel_id = None
    db.delete(appel)
    audit.enregistrer(db, "appel_supprime", user=user, copro_id=copro.id, request=request, detail=detail)
    db.commit()
    return {"ok": True}


def _controler_appel_modifiable(db: Session, appel: AppelFonds, ex: Exercice) -> None:
    if appel.reprise_etat_id is not None:
        raise HTTPException(422, "Appel de reprise de l'historique : il se gère depuis l'écran Historique.")
    if appel.regularisation_de_id is not None:
        raise HTTPException(422, "Appel de régularisation des charges : il est recalculé depuis l'écran de "
                                 "régularisation, pas modifié ici.")
    if (appel.nature or "provisions") == "arrieres":
        raise HTTPException(422, "Appel d'arriérés constatés en AG : ses montants viennent du plan de règlement "
                                 "et ne se modifient pas ici (le supprimer libère la ligne du plan).")
    exiger_ouvert(ex)
    encaissements, _ = _etat_mouvements(db, appel.id)
    if encaissements:
        raise HTTPException(422, f"Impossible de modifier l'appel « {appel.libelle} » : {encaissements} "
                                 "encaissement(s) y sont déjà imputés.")


@router.put("/appels/{appel_id}", response_model=AppelOut)
def update_appel(appel_id: int, data: AppelModifIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_syndic)):
    """Modification d'un appel (libellé, dates, montant) tant qu'aucun paiement n'y est imputé et que
    l'exercice n'est ni clôturé ni approuvé ; nouvelle répartition selon la règle de la création."""
    copro = get_or_create_copro(db, user)
    appel = get_owned_via(db, AppelFonds, Exercice, appel_id, copro, "exercice_id", label="Appel")
    ex = db.get(Exercice, appel.exercice_id)
    _controler_appel_modifiable(db, appel, ex)
    exiger_date_dans_exercice(ex, data.date_emission, provisions=(appel.nature or "provisions") == "provisions")
    if data.montant_total is None or data.montant_total <= 0:
        raise HTTPException(422, "Le montant d'un appel de fonds doit être positif (un trop-perçu se rend par la "
                                 "régularisation des charges).")
    libelle = (data.libelle or "").strip()
    if not libelle:
        raise HTTPException(422, "Le libellé de l'appel est obligatoire.")
    new_total = arrondi(data.montant_total)
    old_total = D(appel.montant_total or 0)
    old_ft = D(appel.fonds_travaux_montant or 0)
    new_ft = arrondi(old_ft * new_total / old_total) if old_total > 0 else old_ft
    lots = db.query(Lot).filter(Lot.copropriete_id == copro.id).order_by(Lot.id).all()
    if data.parts is None:
        charges = (cles.repartir(db, copro.id, new_total, appel.cle_id)
                   if appel.cle_id is not None or appel.nature == "travaux"
                   else cles.repartir_selon_budget(db, copro.id, ex.id, new_total))
        fonds = ({p["lot"].id: p["montant_charges"]
                  for p in repartir_par_tantiemes(new_ft, lots)} if new_ft > 0 else {})
        parts = []
        for lot in lots:
            mc, mf = charges.get(lot.id, D(0)), fonds.get(lot.id, D(0))
            if mc or mf:
                parts.append({"lot_id": lot.id, "montant_charges": mc, "montant_fonds_travaux": mf})
    else:
        lot_ids = {l.id for l in lots}
        vus = set()
        parts = []
        for p in data.parts:
            if p.lot_id not in lot_ids:
                raise HTTPException(422, "Un lot de la répartition n'appartient pas à la copropriété.")
            if p.lot_id in vus:
                raise HTTPException(422, "Un lot apparaît deux fois dans la répartition.")
            if p.montant_charges < 0 or p.montant_fonds_travaux < 0:
                raise HTTPException(422, "Une part ne peut pas être négative.")
            vus.add(p.lot_id)
            parts.append({"lot_id": p.lot_id, "montant_charges": arrondi(p.montant_charges),
                          "montant_fonds_travaux": arrondi(p.montant_fonds_travaux)})
        total_charges = arrondi(somme(D(p["montant_charges"]) for p in parts))
        if total_charges != new_total:
            raise HTTPException(422, f"La somme des parts ({_eur(total_charges)} €) doit être égale au montant total "
                                     f"de l'appel ({_eur(new_total)} €).")
        total_ft = arrondi(somme(D(p["montant_fonds_travaux"]) for p in parts))
        if total_ft != new_ft:
            raise HTTPException(422, f"La somme des parts du fonds de travaux ({_eur(total_ft)} €) doit être égale "
                                     f"à {_eur(new_ft)} € (part proportionnelle du fonds de travaux).")
        parts = [p for p in parts if p["montant_charges"] or p["montant_fonds_travaux"]]
    avant = _resume_appel(appel)
    appel.libelle = libelle
    appel.date_emission = data.date_emission
    appel.date_echeance = data.date_echeance
    appel.montant_total = new_total
    appel.fonds_travaux_montant = new_ft
    appel.inclut_fonds_travaux = new_ft > 0
    for p in list(appel.parts):
        db.delete(p)
    db.flush()
    for p in parts:
        db.add(AppelLot(appel_id=appel.id, lot_id=p["lot_id"], montant_charges=p["montant_charges"],
                        montant_fonds_travaux=p["montant_fonds_travaux"]))
    db.flush()
    db.expire(appel, ["parts"])
    apres = _resume_appel(appel, parts=parts)
    audit.enregistrer(db, "appel_modifie", user=user, copro_id=copro.id, request=request,
                      detail=f"Exercice {ex.annee} — avant : {avant} → après : {apres}")
    db.commit()
    db.refresh(appel)
    return _appel_out(db, appel)


def _controler_regeneration(db: Session, ex: Exercice) -> list[AppelFonds]:
    exiger_ouvert(ex)
    appels = db.query(AppelFonds).filter(AppelFonds.exercice_id == ex.id).order_by(AppelFonds.id).all()
    autres = [a for a in appels if a.reprise_etat_id is not None or a.regularisation_de_id is not None
              or (a.nature or "provisions") != "provisions" or a.cle_id is not None]
    if autres:
        raise HTTPException(422, "La régénération ne s'applique qu'aux appels de provisions générés depuis le budget : "
                                 f"{len(autres)} appel(s) de l'exercice ne peuvent pas être recréés (travaux, arriérés, "
                                 "clé de répartition, reprise ou régularisation).")
    ids = [a.id for a in appels]
    if ids:
        q = db.query(Mouvement).filter(Mouvement.appel_id.in_(ids))
        encaissements = q.filter(Mouvement.type == "encaissement").count()
        if encaissements:
            raise HTTPException(422, f"Impossible de régénérer les appels de l'exercice {ex.annee} : "
                                     f"{encaissements} encaissement(s) y sont déjà imputés (au moins un appel est payé).")
        mouvements = q.count()
        if mouvements:
            raise HTTPException(422, f"Impossible de régénérer les appels de l'exercice {ex.annee} : "
                                     f"{mouvements} mouvement(s) y sont rattachés.")
    return appels


@router.get("/exercices/{exercice_id}/appels/regeneration/apercu")
def apercu_regeneration_appels(exercice_id: int, nb_appels: int | None = None, db: Session = Depends(get_db),
                               user: User = Depends(require_syndic)):
    """Aperçu des montants que la régénération créerait, sans rien modifier."""
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    _controler_regeneration(db, ex)
    specs = appels_provisions.previsualiser(db, copro, ex, nb_appels)
    return {
        "appels": [{"libelle": s["libelle"], "date_emission": s["date_emission"],
                    "date_echeance": s["date_echeance"], "montant_total": float(s["montant_total"]),
                    "inclut_fonds_travaux": s["inclut_fonds_travaux"],
                    "fonds_travaux_montant": float(s["fonds_travaux_montant"])} for s in specs],
        "total": float(arrondi(somme(s["montant_total"] for s in specs))),
        "fonds_travaux_total": float(arrondi(somme(s["fonds_travaux_montant"] for s in specs))),
    }


@router.post("/exercices/{exercice_id}/appels/regenerer", response_model=list[AppelOut])
def regenerer_appels_provisions(exercice_id: int, data: GenerationAppelsIn, request: Request,
                                db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Supprime les appels de provisions de l'exercice et les recrée depuis le budget voté."""
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    existants = _controler_regeneration(db, ex)
    # Préparer AVANT de supprimer : un budget absent ou un nombre invalide n'efface rien.
    specs = appels_provisions.preparer(db, copro, ex, data.nb_appels, verifier_existants=False)
    supprimes = [(a.libelle, D(a.montant_total or 0)) for a in existants]
    for a in existants:
        db.delete(a)
    db.flush()
    appels = appels_provisions.ecrire(db, specs)
    for libelle, montant in supprimes:
        audit.enregistrer(db, "appel_supprime", user=user, copro_id=copro.id, request=request,
                          detail=f"Exercice {ex.annee} — « {libelle} », total {_eur(montant)} € "
                                 "(régénération des appels)")
    audit.enregistrer(db, "appels_provisions_regeneres", user=user, copro_id=copro.id, request=request,
                      detail=f"Exercice {ex.annee} — {len(appels)} appel(s) de provisions recréés "
                             f"(remplace {len(supprimes)} appel(s)), fonds de travaux "
                             f"{_eur(somme(a.fonds_travaux_montant for a in appels))} €")
    db.commit()
    for a in appels:
        db.refresh(a)
    return [_appel_out(db, a) for a in appels]

# ---------- Mouvements ----------
# ---------- Régularisation des charges (loi art. 14-1 ; décret art. 6-2, 3°) ----------
@router.get("/exercices/{exercice_id}/regularisation", response_model=RegularisationOut)
def apercu_regularisation(exercice_id: int, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Écart par lot entre provisions appelées et charges réelles de l'exercice."""
    ex = get_exercice(db, exercice_id, get_or_create_copro(db, user))
    return regularisation.calcul(db, ex)


@router.post("/exercices/{exercice_id}/regularisation", response_model=RegularisationOut)
def creer_regularisation(exercice_id: int, data: RegularisationIn, request: Request,
                         db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Appel de régularisation (complément ou crédit par lot), une fois les comptes approuvés."""
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    appel = regularisation.creer(db, ex, data.date_echeance)
    audit.enregistrer(db, "regularisation_charges", user=user, copro_id=copro.id, request=request,
                      detail=f"Exercice {ex.annee} — écart total {appel.montant_total:.2f} €, "
                             f"échéance {data.date_echeance:%d/%m/%Y}")
    db.commit()
    return regularisation.calcul(db, ex)


@router.get("/exercices/{exercice_id}/mouvements", response_model=list[MouvementOut])
def list_mouvements(exercice_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Mouvements de l'exercice ; un copropriétaire voit ses encaissements et les dépenses collectives."""
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    q = db.query(Mouvement).filter(Mouvement.exercice_id == ex.id)
    if user.role != "syndic":
        lots_visibles = _lots_du_coproprietaire(db, copro, user)
        q = q.filter(or_(
            and_(Mouvement.type == "depense",
                 or_(Mouvement.lot_id.is_(None), Mouvement.lot_id.in_(lots_visibles))),
            and_(Mouvement.type == "encaissement", Mouvement.lot_id.in_(lots_visibles)),
        ))
    return q.order_by(Mouvement.date.desc(), Mouvement.id.desc()).all()


TYPES_MOUVEMENT = ("encaissement", "depense")
CATEGORIES_MOUVEMENT = ("charges", "fonds_travaux", "travaux", "assurance", "energie", "entretien", "autre", "avoir")


def _controler_mouvement(db: Session, copro, data: MouvementIn, mouvement=None) -> bool:
    """Type et catégorie connus ; lot et appel rattachés de la même copropriété ; règles des avances
    (services/avances.py). Renvoie la valeur de `hors_banque`."""
    if data.type not in TYPES_MOUVEMENT:
        raise HTTPException(422, "Type de mouvement inconnu (encaissement ou dépense).")
    if data.montant is None or data.montant <= 0:
        # Le sens est donné par le type : un montant négatif fausserait les totaux (encaissement « négatif »
        # compté comme un encaissement). Un avoir se saisit en encaissement, un remboursement en dépense.
        raise HTTPException(422, "Le montant doit être positif : le type (encaissement ou dépense) donne le sens.")
    if data.categorie not in CATEGORIES_MOUVEMENT + (avances.CATEGORIE,):
        raise HTTPException(422, f"Catégorie inconnue : {data.categorie}.")
    if data.lot_id is not None and not db.query(Lot).filter(
            Lot.id == data.lot_id, Lot.copropriete_id == copro.id).first():
        raise HTTPException(422, "Ce lot n'appartient pas à la copropriété.")
    if data.appel_id is not None and not (db.query(AppelFonds).join(Exercice, AppelFonds.exercice_id == Exercice.id)
                                          .filter(AppelFonds.id == data.appel_id,
                                                  Exercice.copropriete_id == copro.id).first()):
        raise HTTPException(422, "Cet appel de fonds n'appartient pas à la copropriété.")
    if data.appel_id is not None and data.lot_id is not None:
        # Un lettrage vers un appel qui ne porte pas de part sur ce lot (ni sur son ensemble) est refusé.
        lot = db.get(Lot, data.lot_id)
        ids = [l.id for l in ensembles.membres(db, lot)] if lot is not None else []
        if not db.query(AppelLot).filter(AppelLot.appel_id == data.appel_id,
                                         AppelLot.lot_id.in_(ids)).first():
            raise HTTPException(422, "Cet appel ne concerne pas ce lot (ni son ensemble) : lettrage refusé.")
    if data.categorie == "avoir" and data.type != "encaissement":
        raise HTTPException(422, "La catégorie « avoir » est réservée à un encaissement interne.")
    if data.contrat_id is not None and not db.query(Contrat).filter(
            Contrat.id == data.contrat_id, Contrat.copropriete_id == copro.id).first():
        raise HTTPException(422, "Ce contrat n'appartient pas à la copropriété.")
    if data.document_id is not None and not db.query(Document).filter(
            Document.id == data.document_id, Document.copropriete_id == copro.id).first():
        raise HTTPException(422, "Ce document n'appartient pas à la copropriété.")
    factures.controler(data)
    if data.cle_id is not None:
        if data.type != "depense" or data.lot_id is not None or data.categorie == avances.CATEGORIE:
            raise HTTPException(422, "Une clé de répartition ne s'applique qu'à une dépense commune (pas à un lot, "
                                     "ni à un encaissement ou un remboursement d'avance).")
        cles.controler(db, copro.id, data.cle_id)
    return avances.controler(db, copro, data, mouvement) or data.categorie == "avoir"


def _resume_mouvement(m) -> str:
    sens = "+" if m.type == "encaissement" else "−"
    montant = f"{D(m.montant or 0):.2f}".replace(".", ",")
    return (f"{m.date:%d/%m/%Y} « {m.libelle} » {m.categorie} {sens}{montant} €"
            + (f" lot #{m.lot_id}" if m.lot_id else "")
            + (f" lettré appel #{m.appel_id}" if m.appel_id else ""))


@router.post("/exercices/{exercice_id}/mouvements", response_model=MouvementOut)
def create_mouvement(exercice_id: int, data: MouvementIn, request: Request,
                     db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    deja = idempotence.deja_repondu(db, copro.id, request, "mouvement")
    if deja is not None:
        return deja
    ex = get_exercice(db, exercice_id, copro)
    exiger_ouvert(ex)
    exiger_date_dans_exercice(ex, data.date)
    hors_banque = _controler_mouvement(db, copro, data)
    m = Mouvement(copropriete_id=ex.copropriete_id, exercice_id=ex.id, hors_banque=hors_banque,
                  **data.model_dump(exclude={"exercice_id", "echeance"}),
                  echeance=data.echeance if data.a_payer else None)
    db.add(m)
    db.commit()
    db.refresh(m)
    reponse = MouvementOut.model_validate(m).model_dump(mode="json")
    idempotence.memoriser(db, copro.id, request, "mouvement", reponse)
    return reponse


@router.put("/mouvements/{mouvement_id}", response_model=MouvementOut)
def update_mouvement(mouvement_id: int, data: MouvementIn, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_syndic)):
    """Correction d'un mouvement, y compris son exercice ; avant et après au journal d'audit."""
    copro = get_or_create_copro(db, user)
    m = get_owned(db, Mouvement, mouvement_id, copro, label="Mouvement")
    source = db.get(Exercice, m.exercice_id)
    exiger_ouvert(source)
    hors_banque = _controler_mouvement(db, copro, data, m)
    avant = _resume_mouvement(m)
    deplacement = ""
    cible = source
    if data.exercice_id is not None and data.exercice_id != m.exercice_id:
        cible = db.query(Exercice).filter(Exercice.id == data.exercice_id,
                                          Exercice.copropriete_id == copro.id).first()
        if cible is None:
            raise HTTPException(422, "Cet exercice n'appartient pas à la copropriété.")
        exiger_ouvert(cible)
        if data.type == "depense" or m.type == "depense":
            _controler_regularisation(db, (source, cible))
        deplacement = f", exercice {source.annee} → {cible.annee}"
        m.exercice_id = cible.id
    exiger_date_dans_exercice(cible, data.date)
    for champ, valeur in data.model_dump(exclude={"exercice_id"}).items():
        setattr(m, champ, valeur)
    m.hors_banque = hors_banque
    if not m.a_payer:
        m.echeance = None
    elif m.paye_le is not None:            # remise « à payer » : le paiement noté n'a pas eu lieu
        m.paye_le = None
    audit.enregistrer(db, "mouvement_modifie", user=user, copro_id=copro.id, request=request,
                      detail=f"Mouvement #{m.id} : {avant} → {_resume_mouvement(m)}{deplacement}")
    db.commit()
    db.refresh(m)
    return m


def _controler_regularisation(db: Session, exercices) -> None:
    """Une dépense ne quitte pas (et n'entre pas dans) un exercice dont les charges sont régularisées."""
    for ex in exercices:
        if regularisation.appel_existant(db, ex) is not None:
            raise HTTPException(422, f"Les charges de l'exercice {ex.annee} sont déjà régularisées : "
                                     "y ajouter ou en retirer une dépense fausserait la régularisation.")


@router.post("/exercices/{exercice_id}/mouvements/reclasser")
def reclasser_mouvements(exercice_id: int, data: ReclasserIn, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(require_syndic)):
    """Déplace vers l'exercice de leur année les mouvements datés d'une autre année que l'exercice."""
    copro = get_or_create_copro(db, user)
    ex = get_exercice(db, exercice_id, copro)
    exiger_ouvert(ex)
    hors = (db.query(Mouvement).filter(Mouvement.exercice_id == ex.id).order_by(Mouvement.date, Mouvement.id).all())
    hors = [m for m in hors if m.date.year != ex.annee]
    liste = [{"id": m.id, "date": m.date, "libelle": m.libelle, "type": m.type, "montant": float(m.montant or 0),
              "vers": m.date.year} for m in hors]
    if data.simuler or not hors:
        return {"simulation": data.simuler, "mouvements": liste}
    cibles = {}
    for annee in sorted({m.date.year for m in hors}):
        cible = db.query(Exercice).filter(Exercice.copropriete_id == copro.id, Exercice.annee == annee).first()
        if cible is None:
            cible = Exercice(copropriete_id=copro.id, annee=annee, cloture=annee < date.today().year)
            exiger_ouvert(cible)
            db.add(cible)
            db.flush()
        else:
            exiger_ouvert(cible)
        cibles[annee] = cible
    for m in hors:
        if m.type == "depense":
            _controler_regularisation(db, (ex, cibles[m.date.year]))
    for m in hors:
        m.exercice_id = cibles[m.date.year].id
    par_annee = ", ".join(f"{sum(1 for m in hors if m.date.year == a)} vers {a}" for a in sorted(cibles))
    audit.enregistrer(db, "mouvements_reclasses", user=user, copro_id=copro.id, request=request,
                      detail=f"Exercice {ex.annee} : {len(hors)} mouvement(s) déplacé(s) ({par_annee})")
    db.commit()
    return {"simulation": False, "mouvements": liste}


@router.post("/mouvements/groupe")
def modifier_mouvements_groupe(data: MouvementsGroupeIn, request: Request, db: Session = Depends(get_db),
                               user: User = Depends(require_syndic)):
    """Change l'exercice, le type, la catégorie et/ou le contrat de plusieurs mouvements (tout ou rien)."""
    copro = get_or_create_copro(db, user)
    champs = data.model_fields_set - {"ids"}
    champs -= {c for c in ("exercice_id", "type", "categorie") if getattr(data, c) is None}
    ids = sorted(set(data.ids))
    if not ids:
        raise HTTPException(422, "Aucun mouvement sélectionné.")
    if not champs:
        raise HTTPException(422, "Aucune modification demandée.")
    mouvements = db.query(Mouvement).filter(Mouvement.id.in_(ids), Mouvement.copropriete_id == copro.id).all()
    if len(mouvements) != len(ids):
        raise HTTPException(422, "Certains mouvements n'appartiennent pas à la copropriété.")
    for m in mouvements:
        exiger_ouvert(db.get(Exercice, m.exercice_id))
    if champs & {"type", "categorie"} and any(m.avance_par_id is not None or m.a_payer for m in mouvements):
        raise HTTPException(422, "Avances, remboursements, déductions et factures à payer : leur type et leur "
                                 "catégorie se modifient un par un.")
    if "type" in champs and data.type not in TYPES_MOUVEMENT:
        raise HTTPException(422, "Type de mouvement inconnu (encaissement ou dépense).")
    if "categorie" in champs and data.categorie not in CATEGORIES_MOUVEMENT:   # « avance » : un par un
        raise HTTPException(422, f"Catégorie inconnue : {data.categorie}.")
    if "contrat_id" in champs and data.contrat_id is not None and not db.query(Contrat).filter(
            Contrat.id == data.contrat_id, Contrat.copropriete_id == copro.id).first():
        raise HTTPException(422, "Ce contrat n'appartient pas à la copropriété.")
    cible = None
    if "exercice_id" in champs:
        cible = db.query(Exercice).filter(Exercice.id == data.exercice_id,
                                          Exercice.copropriete_id == copro.id).first()
        if cible is None:
            raise HTTPException(422, "Cet exercice n'appartient pas à la copropriété.")
        exiger_ouvert(cible)
        for m in mouvements:
            exiger_date_dans_exercice(cible, m.date)
        for m in mouvements:
            nouveau_type = data.type if "type" in champs else m.type
            if m.exercice_id != cible.id and "depense" in (m.type, nouveau_type):
                _controler_regularisation(db, (db.get(Exercice, m.exercice_id), cible))
    for m in mouvements:
        if cible is not None:
            m.exercice_id = cible.id
        for champ in champs - {"exercice_id"}:
            setattr(m, champ, getattr(data, champ))
    contrat = db.get(Contrat, data.contrat_id) if data.contrat_id else None
    changements = ", ".join(filter(None, [
        f"exercice {cible.annee}" if cible is not None else "",
        f"type {data.type}" if "type" in champs else "",
        f"catégorie {data.categorie}" if "categorie" in champs else "",
        (f"contrat « {contrat.libelle} »" if contrat else "sans contrat") if "contrat_id" in champs else "",
    ]))
    audit.enregistrer(db, "mouvements_modifies", user=user, copro_id=copro.id, request=request,
                      detail=f"{len(mouvements)} mouvement(s) (#{', #'.join(map(str, ids))}) : {changements}"[:1000])
    db.commit()
    return {"modifies": len(mouvements)}


@router.delete("/mouvements/{mouvement_id}")
def delete_mouvement(mouvement_id: int, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    m = get_owned(db, Mouvement, mouvement_id, copro, label="Mouvement")
    exiger_ouvert(db.get(Exercice, m.exercice_id))
    avances.controler_suppression(db, copro, m)
    db.delete(m)
    db.commit()
    return {"ok": True}


# ---------- Compte de chaque copropriétaire, année par année ----------
@router.get("/comptes-par-annee", response_model=ComptesParAnneeOut)
def comptes_par_annee(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Appelé, payé, solde et non appelé (estimé) de chaque copropriétaire par exercice ; le syndic voit tout le
    monde, un copropriétaire seulement sa ligne (services/comptes_par_annee.py)."""
    from app.services import comptes_par_annee as service
    copro = get_or_create_copro(db, user)
    d = service.calcul(db, copro.id)
    if user.role != "syndic":
        d["lignes"] = [l for l in d["lignes"] if l["personne_id"] == user.id]
    return d


@router.get("/comptes-par-annee/pdf")
def comptes_par_annee_pdf(annee: int, cumul: int = 0, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    """Export PDF de l'écran « Comptes par année » : année seule ou cumul, mêmes droits que l'API
    (le syndic obtient tout le monde, un copropriétaire seulement sa ligne)."""
    from app.services import comptes_par_annee as service
    from app.services.comptes_par_annee_pdf import tableau_pdf
    copro = get_or_create_copro(db, user)
    d = service.calcul(db, copro.id)
    if annee not in d["annees"]:
        raise HTTPException(404, f"Aucun exercice {annee} dans cette copropriété.")
    if user.role != "syndic":
        d["lignes"] = [l for l in d["lignes"] if l["personne_id"] == user.id]
    nom = f"comptes-par-annee-{annee}{'-cumul' if cumul else ''}.pdf"
    return Response(tableau_pdf(copro, service.tableau(d, annee, bool(cumul))).getvalue(),
                    media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{nom}"'})


# ---------- Charges récupérables sur le locataire (décret n° 87-713) ----------
def _charges_recuperables(db: Session, user: User, annee: int) -> tuple:
    from app.services import charges_recuperables
    copro = get_or_create_copro(db, user)
    d = charges_recuperables.calcul(db, copro.id, annee)
    if user.role != "syndic":
        d["lignes"] = [l for l in d["lignes"] if l["personne_id"] == user.id]
    return copro, d


@router.get("/charges-recuperables", response_model=ChargesRecuperablesOut)
def charges_recuperables_annee(annee: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Part récupérable et non récupérable des charges de l'exercice `annee`, par copropriétaire ; le syndic voit tout
    le monde, un copropriétaire seulement lui-même (services/charges_recuperables.py)."""
    return _charges_recuperables(db, user, annee)[1]


@router.get("/charges-recuperables/pdf")
def charges_recuperables_pdf(annee: int, personne_id: int, detail: int = 1, db: Session = Depends(get_db),
                             user: User = Depends(get_current_user)):
    """Décompte des charges récupérables d'un copropriétaire, à remettre à son locataire (PDF) ;
    `detail=0` n'imprime que le récapitulatif et les totaux (détail des dépenses omis)."""
    from app.services.charges_recuperables_pdf import decompte_pdf
    if user.role != "syndic" and personne_id != user.id:
        raise HTTPException(403, "Vous ne pouvez télécharger que votre propre décompte.")
    copro, d = _charges_recuperables(db, user, annee)
    ligne = next((l for l in d["lignes"] if l["personne_id"] == personne_id), None)
    if ligne is None:
        raise HTTPException(404, "Aucun lot de ce copropriétaire dans la copropriété.")
    nom = f"charges-recuperables-{annee}-lot-{'-'.join(ligne['lots'])}.pdf"
    return Response(decompte_pdf(copro, annee, ligne, detail=bool(detail)).getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{nom}"'})


# ---------- Récapitulatif (dashboard) ----------
@router.get("/recap", response_model=RecapOut)
def recap(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Tableau de bord. Le syndic voit toute la copropriété ; un copropriétaire seulement SES lots et
    ensembles (annexes comprises) et les agrégats collectifs (budget, dépenses, trésorerie, exercices
    à régulariser). Les totaux des paiements de tous les lots (encaissé de l'exercice, cotisations au
    fonds de travaux) lui sont masqués : avec peu de copropriétaires, ils permettraient de déduire ce
    que les autres ont payé."""
    copro = get_or_create_copro(db, user)
    syndic = user.role == "syndic"

    # Régime « petite copropriété » (art. 41-8, voir country_rules.regime_petite_copro) :
    # calculé avant le garde ci-dessous pour rester renseigné même sans exercice.
    tous_lots = db.query(Lot).filter(Lot.copropriete_id == copro.id).all()
    # Un copropriétaire ne voit que ses lots ; l'annexe porte le propriétaire de son lot principal.
    lots = tous_lots if syndic else [l for l in tous_lots if l.proprietaire_id == user.id]
    regime = regime_copro(db, copro.id)
    regime_out = dict(regime_petite_copro=regime["petite"], nb_lots_principaux=regime["nb_lots_principaux"],
                      budget_moyen_3_exercices=regime["budget_moyen"])

    ex = db.query(Exercice).filter(Exercice.copropriete_id == copro.id, Exercice.cloture == False).order_by(Exercice.annee.desc()).first()  # noqa: E712
    if not ex:
        ex = db.query(Exercice).filter(Exercice.copropriete_id == copro.id).order_by(Exercice.annee.desc()).first()
    if not ex:
        return RecapOut(exercice_id=0, annee=0, nb_lots=len(tous_lots), **regime_out)

    budget = somme(b.montant for b in ex.budget_lines)
    mouvements = db.query(Mouvement).filter(Mouvement.exercice_id == ex.id).all()
    encaisse = somme(m.montant for m in mouvements if m.type == "encaissement")
    depense = somme(m.montant for m in mouvements if m.type == "depense" and m.categorie != avances.CATEGORIE)
    ft_encaisse = somme(m.montant for m in mouvements if m.type == "encaissement" and m.categorie == "fonds_travaux")
    appels_en_cours = db.query(AppelFonds).filter(
        AppelFonds.exercice_id == ex.id,
        AppelFonds.date_echeance.isnot(None),
    ).count()

    lots_out = []
    par_lot = {}
    for lot in lots:
        t = totaux_lot(db, lot)
        par_lot[lot.id] = t
        lots_out.append(EtatDateLot(
            lot=lot, appels_charges=t["appels_charges"], appels_fonds=t["appels_fonds"],
            encaisse=t["encaisse"], solde=t["solde"],
        ))
    # Lots non séparables : une entrée par ensemble (lot principal + annexes).
    # Exercices pas encore régularisés : leurs écarts (par ensemble, sur le lot principal) donnent le solde estimé.
    attente = regularisation.en_attente(db, copro.id)
    ens_out = []
    for groupe in ensembles.ensembles(db, copro.id, lots):
        totaux = {k: arrondi(somme(par_lot[l.id][k] for l in groupe))
                  for k in ("appels_charges", "appels_fonds", "encaisse", "solde")}
        charges = arrondi(somme(a["ecarts"].get(groupe[0].id, 0) for a in attente))
        fonds = arrondi(somme(a["ft"].get(groupe[0].id, 0) for a in attente))
        ens_out.append(EnsembleSolde(lot=groupe[0], annexes=groupe[1:], estime_charges=charges,
                                     estime_fonds_travaux=fonds, solde_estime=arrondi(totaux["solde"] + charges + fonds),
                                     **totaux))

    return RecapOut(
        exercice_id=ex.id, annee=ex.annee,
        budget_previsionnel=arrondi(budget),
        encaisse=arrondi(encaisse) if syndic else None, depense=arrondi(depense),
        # Ce qui est réellement entré et sorti de la banque sur l'exercice : sans les avances payées par une
        # personne ni leurs déductions, avec les remboursements (services/avances.py).
        solde_caisse=arrondi(somme(m.montant for m in mouvements if m.type == "encaissement" and not m.hors_banque)
                             - somme(m.montant for m in mouvements
                                     if m.type == "depense" and not m.hors_banque and not m.a_payer)),
        fonds_travaux_encaisse=arrondi(ft_encaisse) if syndic else None,
        **{f"tresorerie_{k}": v for k, v in reprise.tresorerie(db, copro.id).items()},
        appels_en_cours=appels_en_cours,
        lots=lots_out,
        a_regulariser=[{k: v for k, v in a.items() if k not in ("ecarts", "ft")} for a in attente],
        ensembles=ens_out,
        nb_lots=len(tous_lots),
        **regime_out,
    )


# ---------- Avances (services/avances.py) ----------
@router.get("/avances", response_model=list[AvancePersonneOut])
def lister_avances(db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Par personne : ce qu'elle a payé pour la copropriété, ce qui lui a été remboursé ou déduit, le reste dû."""
    return avances.etat(db, get_or_create_copro(db, user).id)


@router.get("/avances/moi", response_model=list[AvancePersonneOut])
def mes_avances(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Les avances du compte connecté, dans la copropriété active (liste vide s'il n'en a pas)."""
    return avances.etat(db, get_or_create_copro(db, user).id, user.id)


# ---------- Factures à payer (services/factures.py) ----------
@router.get("/factures-a-payer", response_model=list[FactureAPayerOut])
def lister_factures_a_payer(db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    return factures.liste(db, get_or_create_copro(db, user).id)


@router.post("/mouvements/{mouvement_id}/payer", response_model=MouvementOut)
def payer_facture(mouvement_id: int, data: PayerIn, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(require_syndic)):
    """Marque payée une facture à payer : par la copropriété à la date donnée, ou par une personne (avance)."""
    copro = get_or_create_copro(db, user)
    m = get_owned(db, Mouvement, mouvement_id, copro, label="Mouvement")
    exiger_ouvert(db.get(Exercice, m.exercice_id))
    factures.payer(db, copro, m, data.date, data.avance_par_id, user, request)
    db.commit()
    db.refresh(m)
    return m
