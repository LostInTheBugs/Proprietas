"""Plans de règlement : sommes constatées en AG, avancement, rappels (tâche 143).

Un plan porte une ligne par ENSEMBLE de lots (lot principal + annexes, services/ensembles.py) :
montant positif = le copropriétaire doit au syndicat, négatif = crédit du copropriétaire.

Avancement — calculé à la lecture, jamais stocké :
- `verse` = encaissements des lots de l'ensemble datés APRÈS la date du constat. Imputation FIFO :
  un versement solde d'abord le plan le plus ancien (date du constat, puis id) dont la ligne n'est
  pas encore soldée, plafonné au montant dû ; le reliquat passe au plan suivant. Les appels
  courants restent suivis par le recouvrement (même doctrine FIFO : les sommes les plus anciennes
  d'abord) : le plan ne modifie pas le solde des lots.
- `reste` = montant dû − versé pour un débit ; = montant dû (négatif) pour un crédit.
- statut : « à jour » (reste <= 0), « en retard » (échéance dépassée, reste > 0), « en cours »
  sinon ; « crédit » pour une ligne négative (aucun rappel).

Rappels (même planificateur que les relances, core/scheduler.py → run_rappels_plans) :
- périodique : tous les 1, 2, 3 ou 6 mois depuis le dernier rappel périodique, à défaut depuis la
  date du constat ;
- J-30 : une fois, dès que l'échéance est à 30 jours ou moins (jusqu'à l'échéance incluse) ;
- lendemain de l'échéance : une fois, le jour suivant l'échéance ;
- jamais pour un crédit, une ligne soldée, un plan clos, ni sans adresse e-mail ;
- un seul envoi par ligne, par type et par jour : le journal `plans_reglement_rappels` porte le
  jour de l'envoi, le destinataire et le résultat ; le planificateur peut tourner plusieurs fois
  le même jour sans doubler.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.money import D, arrondi, somme
from app.models.copropriete import Copropriete
from app.models.lot import Lot
from app.models.plan_reglement import PlanReglement, PlanReglementLigne, PlanReglementRappel
from app.models.user import User
from app.services import emailer, ensembles, envoi_serie, soldes

PERIODICITES = (0, 1, 2, 3, 6)
DESTINATAIRES = ("tous", "selection")
TYPES_RAPPEL = ("periodique", "j30", "lendemain", "manuel")

LIBELLES_STATUT = {
    "a_jour": "À jour",
    "en_cours": "En cours",
    "en_retard": "En retard",
    "credit": "Crédit à imputer / à rembourser",
}


def eur(v) -> str:
    """Montant en euros, format français (1 234,56 €)."""
    return f"{D(v):,.2f} €".replace(",", " ").replace(".", ",")


def _date_fr(d: date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else "—"


def ajouter_mois(d: date, mois: int) -> date:
    """Même jour, `mois` mois plus tard (dernier jour du mois si le jour n'existe pas)."""
    total = d.month - 1 + mois
    annee = d.year + total // 12
    m = total % 12 + 1
    return date(annee, m, min(d.day, calendar.monthrange(annee, m)[1]))


def proprietaire(db: Session, ligne: PlanReglementLigne) -> User | None:
    """Propriétaire actuel du lot principal (à défaut, celui enregistré sur la ligne)."""
    lot = ligne.lot if ligne.lot is not None else db.get(Lot, ligne.lot_id)
    if lot is not None and lot.proprietaire_id:
        p = db.get(User, lot.proprietaire_id)
        if p is not None:
            return p
    return db.get(User, ligne.personne_id) if ligne.personne_id else None


def _membres(db: Session, ligne: PlanReglementLigne) -> list[Lot]:
    lot = ligne.lot if ligne.lot is not None else db.get(Lot, ligne.lot_id)
    return ensembles.membres(db, lot) if lot is not None else []


def calcul_avancement(db: Session, copro: Copropriete, plans: list[PlanReglement],
                      aujourd_hui: date | None = None) -> dict[tuple[int, int], dict]:
    """Avancement de chaque ligne : { (plan_id, ligne_id): {montant_du, verse, reste, statut, echeance} }.

    Les plans reçus servent au calcul FIFO : passer TOUS les plans de la copropriété pour qu'un
    versement fait après deux constats s'impute d'abord sur le plus ancien.
    """
    today = aujourd_hui or date.today()
    result: dict[tuple[int, int], dict] = {}
    par_ensemble: dict[int, list[tuple[PlanReglement, PlanReglementLigne]]] = {}
    for plan in sorted(plans, key=lambda p: (p.date_constat, p.id)):
        for ligne in plan.lignes:
            par_ensemble.setdefault(ligne.lot_id, []).append((plan, ligne))

    for lot_id, items in par_ensemble.items():
        lot = db.get(Lot, lot_id)
        paiements = []
        for membre in (ensembles.membres(db, lot) if lot is not None else []):
            paiements.extend(soldes.encaissements_lot(db, membre))
        paiements = [m for m in paiements if D(m.montant or 0) > 0]
        paiements.sort(key=lambda m: (m.date, m.id))

        items.sort(key=lambda x: (x[0].date_constat, x[0].id, x[1].id))
        restes = {}
        verses = {}
        for plan, ligne in items:
            md = arrondi(D(ligne.montant_du or 0))
            restes[(plan.id, ligne.id)] = md if md > 0 else D(0)
            verses[(plan.id, ligne.id)] = D(0)

        for mouvement in paiements:
            montant = arrondi(D(mouvement.montant or 0))
            for plan, ligne in items:
                cle = (plan.id, ligne.id)
                if restes[cle] <= 0 or mouvement.date <= plan.date_constat:
                    continue
                x = min(montant, restes[cle])
                restes[cle] = arrondi(restes[cle] - x)
                verses[cle] = arrondi(verses[cle] + x)
                montant = arrondi(montant - x)
                if montant <= 0:
                    break

        for plan, ligne in items:
            cle = (plan.id, ligne.id)
            md = arrondi(D(ligne.montant_du or 0))
            echeance = ligne.echeance or plan.echeance
            if md < 0:
                result[cle] = {"montant_du": md, "verse": D(0), "reste": md, "statut": "credit",
                               "echeance": echeance}
                continue
            verse = verses[cle]
            reste = arrondi(md - verse)
            if reste <= D("0.005"):
                statut = "a_jour"
            elif echeance is not None and today > echeance:
                statut = "en_retard"
            else:
                statut = "en_cours"
            result[cle] = {"montant_du": md, "verse": verse, "reste": reste, "statut": statut,
                           "echeance": echeance}
    return result


def plans_de_la_copro(db: Session, copro: Copropriete) -> list[PlanReglement]:
    return (db.query(PlanReglement).filter(PlanReglement.copropriete_id == copro.id)
            .order_by(PlanReglement.date_constat, PlanReglement.id).all())


def date_ag(db: Session, plan: PlanReglement) -> date | None:
    """Date de l'AG qui porte la résolution du plan, si elle est connue."""
    if plan.resolution_id is None or plan.resolution is None:
        return None
    ag = plan.resolution.ag
    return ag.date if ag is not None else None


def _rib_phrase(copro: Copropriete) -> str:
    compte = (copro.compte_bancaire_separe or "").strip()
    if compte:
        return (f"Vous pouvez régler par virement sur le compte du syndicat : {compte}.")
    return ("Le compte bancaire du syndicat n'est pas renseigné dans l'application : "
            "demandez le RIB au syndic pour effectuer votre virement.")


def preparer_rappel(copro: Copropriete, plan: PlanReglement, info: dict,
                    personne: User | None, ag_date: date | None, syndic_nom: str) -> tuple[str, str]:
    """Sujet et corps du rappel (e-mail et courrier : même contenu)."""
    sujet = f"Rappel — {plan.libelle} — {copro.nom}"
    prenom = (personne.prenom or personne.nom or "") if personne is not None else ""
    resolution = plan.resolution if plan.resolution_id is not None else None
    libelle_res = (resolution.libelle or "").strip() if resolution is not None else ""
    decision = f" (« {libelle_res} »)" if libelle_res else ""
    if ag_date:
        intro = (f"L'assemblée générale du {_date_fr(ag_date)} a constaté{decision} les sommes restant dues "
                 f"au {_date_fr(plan.date_constat)} et les copropriétaires concernés se sont engagés à "
                 f"les régler par virement sur le compte du syndicat au plus tard le {_date_fr(info['echeance'])}.")
    else:
        intro = (f"Le constat du {_date_fr(plan.date_constat)}{decision} porte sur les sommes restant dues par "
                 f"les copropriétaires, à régler par virement sur le compte du syndicat au plus tard le "
                 f"{_date_fr(info['echeance'])}.")
    corps = "\n".join([
        f"Bonjour {prenom}," if prenom else "Bonjour,",
        "",
        intro,
        "",
        f"Plan de règlement : {plan.libelle}",
        f"Montant dû : {eur(info['montant_du'])}",
        f"Déjà versé : {eur(info['verse'])}",
        f"Reste à payer : {eur(info['reste'])}",
        f"Échéance : {_date_fr(info['echeance'])}",
        "",
        _rib_phrase(copro),
        "",
        (f"Merci de régulariser dans les meilleurs délais." if info["statut"] == "en_retard"
         else "Merci de tenir compte de cette échéance."),
        "",
        syndic_nom,
        f"Syndic de la copropriété {copro.nom}",
    ])
    return sujet, corps


def lignes_a_rappeler(plan: PlanReglement, av: dict, ligne_id: int | None = None) -> list[PlanReglementLigne]:
    """Lignes à rappeler : débit, reste > 0, destinataire retenu. Un crédit n'est jamais rappelé."""
    out = []
    for ligne in plan.lignes:
        if ligne_id is not None and ligne.id != ligne_id:
            continue
        if ligne_id is None and plan.rappel_destinataires == "selection" and not ligne.rappel_actif:
            continue
        info = av.get((plan.id, ligne.id))
        if info is None or info["montant_du"] <= 0 or info["reste"] <= D("0.005"):
            continue
        out.append(ligne)
    return out


def _derniers_rappels(db: Session, ligne_id: int) -> dict[str, date]:
    """Dernier jour d'envoi par type pour cette ligne (journal, statut confondu)."""
    out: dict[str, date] = {}
    rows = db.query(PlanReglementRappel).filter(PlanReglementRappel.ligne_id == ligne_id).all()
    for r in rows:
        if r.jour is not None and (r.type not in out or r.jour > out[r.type]):
            out[r.type] = r.jour
    return out


def types_dus(plan: PlanReglement, info: dict, today: date, deja: dict[str, date]) -> list[str]:
    """Types de rappel automatique à envoyer aujourd'hui pour cette ligne."""
    if plan.statut != "actif" or info["statut"] in ("credit", "a_jour") or info["reste"] <= D("0.005"):
        return []
    echeance = info.get("echeance")
    types = []
    n = plan.rappel_periodicite_mois or 0
    if n in (1, 2, 3, 6):
        base = deja.get("periodique") or plan.date_constat
        if today >= ajouter_mois(base, n):
            types.append("periodique")
    if plan.rappel_j30 and echeance and "j30" not in deja and \
            (echeance - timedelta(days=30)) <= today <= echeance:
        types.append("j30")
    if plan.rappel_lendemain and echeance and "lendemain" not in deja and today > echeance:
        types.append("lendemain")
    return types


def _enregistrer_envoi(db: Session, plan: PlanReglement, ligne: PlanReglementLigne, info: dict,
                       personne: User | None, type_: str, maintenant: datetime,
                       sujet: str, corps: str) -> str:
    statut, message = "envoye", ""
    if personne is None or not (personne.email or "").strip():
        statut, message = "erreur", "aucune adresse e-mail"
    else:
        try:
            emailer.envoyer_email(plan_copro(db, plan), personne.email, sujet, corps)
        except emailer.EmailError as e:
            statut, message = "erreur", str(e)
    db.add(PlanReglementRappel(
        plan_id=plan.id, ligne_id=ligne.id, personne_id=personne.id if personne else ligne.personne_id,
        email=(personne.email if personne else "") or "", type=type_, jour=maintenant.date(),
        date_envoi=maintenant, statut=statut, reste=info["reste"], message=message,
    ))
    return statut


def plan_copro(db: Session, plan: PlanReglement) -> Copropriete:
    return db.get(Copropriete, plan.copropriete_id)


def _syndic_nom(db: Session, copro: Copropriete) -> str:
    syndic = db.query(User).filter(User.copropriete_id == copro.id, User.role == "syndic").first()
    return (syndic.nom if syndic is not None and syndic.nom else "") or "Le syndic"


def envoyer_rappels(db: Session, copro: Copropriete, plan: PlanReglement, av: dict, type_: str,
                    ligne_id: int | None = None, maintenant: datetime | None = None,
                    syndic_nom: str | None = None) -> dict:
    """Envoie le rappel aux débiteurs retenus et journalise chaque envoi.

    Retour : {"envoyes": n, "sans_email": n, "deja_envoyes": n, "erreurs": [...], "details": [...]}
    """
    maintenant = maintenant or datetime.now()
    syndic_nom = syndic_nom or _syndic_nom(db, copro)
    ag_date = date_ag(db, plan)
    stats = {"envoyes": 0, "sans_email": 0, "deja_envoyes": 0, "erreurs": [], "details": []}
    for ligne in lignes_a_rappeler(plan, av, ligne_id):
        info = av[(plan.id, ligne.id)]
        personne = proprietaire(db, ligne)
        if personne is None or not (personne.email or "").strip():
            stats["sans_email"] += 1
            continue
        deja = _derniers_rappels(db, ligne.id)
        if type_ == "manuel" and deja.get("manuel") == maintenant.date() and \
                db.query(PlanReglementRappel).filter(
                    PlanReglementRappel.ligne_id == ligne.id, PlanReglementRappel.type == "manuel",
                    PlanReglementRappel.jour == maintenant.date(), PlanReglementRappel.statut == "envoye").first():
            stats["deja_envoyes"] += 1
            continue
        sujet, corps = preparer_rappel(copro, plan, info, personne, ag_date, syndic_nom)
        statut = _enregistrer_envoi(db, plan, ligne, info, personne, type_, maintenant, sujet, corps)
        if statut == "envoye":
            stats["envoyes"] += 1
        else:
            stats["erreurs"].append(f"{personne.prenom} {personne.nom}".strip())
        stats["details"].append({"ligne_id": ligne.id, "email": personne.email, "statut": statut})
    return stats


def run_rappels_plans(db: Session, maintenant: datetime | None = None, fabrique=None) -> dict:
    """Rappels automatiques des plans de règlement (appelé par le planificateur des relances).

    Retour : {"plans": n, "envoyes": n, "sans_email": n, "erreurs": [...]}
    """
    maintenant = maintenant or datetime.now()
    today = maintenant.date()
    fabrique = fabrique or (lambda: envoi_serie.session_courte(db))
    stats = {"plans": 0, "envoyes": 0, "sans_email": 0, "erreurs": []}
    lecture = fabrique()
    try:
        ids = [p.id for p in lecture.query(PlanReglement).filter(PlanReglement.statut == "actif").all()]
    finally:
        lecture.close()
    for plan_id in ids:
        court = fabrique()
        try:
            plan = court.get(PlanReglement, plan_id)
            if plan is None or plan.statut != "actif":
                continue
            copro = court.get(Copropriete, plan.copropriete_id)
            if copro is None:
                continue
            tous_plans = (court.query(PlanReglement)
                          .filter(PlanReglement.copropriete_id == copro.id).all())
            av = calcul_avancement(court, copro, tous_plans, today)
            syndic_nom = _syndic_nom(court, copro)
            ag_date = date_ag(court, plan)
            envoye_pour_ce_plan = False
            for ligne in plan.lignes:
                info = av.get((plan.id, ligne.id))
                if info is None or info["montant_du"] <= 0 or info["reste"] <= D("0.005"):
                    continue
                if plan.rappel_destinataires == "selection" and not ligne.rappel_actif:
                    continue
                deja = _derniers_rappels(court, ligne.id)
                if any(j == today for j in deja.values()):
                    continue   # un seul rappel par ligne et par jour, quel que soit le type
                for type_ in types_dus(plan, info, today, deja):
                    personne = proprietaire(court, ligne)
                    if personne is None or not (personne.email or "").strip():
                        stats["sans_email"] += 1
                        continue
                    sujet, corps = preparer_rappel(copro, plan, info, personne, ag_date, syndic_nom)
                    statut = _enregistrer_envoi(court, plan, ligne, info, personne, type_,
                                                maintenant, sujet, corps)
                    if statut == "envoye":
                        stats["envoyes"] += 1
                        envoye_pour_ce_plan = True
                    else:
                        stats["erreurs"].append(f"Plan {plan.id} / lot {ligne.lot_id} : {personne.email}")
                    break
            if envoye_pour_ce_plan:
                stats["plans"] += 1
            court.commit()
        except Exception:
            court.rollback()
            raise
        finally:
            court.close()
    return stats


def tableau_bord(db: Session, copro: Copropriete, user: User,
                 aujourd_hui: date | None = None) -> dict:
    """Données de la tuile « Sommes dues » : synthèse syndic ou lignes du copropriétaire seulement."""
    today = aujourd_hui or date.today()
    tous = plans_de_la_copro(db, copro)
    av = calcul_avancement(db, copro, tous, today)
    if user.role == "syndic":
        actifs = [p for p in tous if p.statut == "actif"]
        restant = D(0)
        en_retard: set[int] = set()
        echeances = []
        for plan in actifs:
            for ligne in plan.lignes:
                info = av[(plan.id, ligne.id)]
                if info["montant_du"] <= 0:
                    continue
                if info["reste"] > D("0.005"):
                    restant = arrondi(restant + info["reste"])
                    if info["echeance"]:
                        echeances.append(info["echeance"])
                if info["statut"] == "en_retard":
                    p = proprietaire(db, ligne)
                    en_retard.add(p.id if p is not None else -ligne.id)
        prochaine = min([e for e in echeances if e >= today], default=None) or \
            min(echeances, default=None)
        return {"role": "syndic", "total_restant_du": arrondi(restant),
                "nb_en_retard": len(en_retard), "prochaine_echeance": prochaine,
                "nb_plans_actifs": len(actifs), "mes_lignes": []}
    lignes = []
    for plan in tous:
        for ligne in plan.lignes:
            personne = proprietaire(db, ligne)
            if personne is None or personne.id != user.id:
                continue
            info = av[(plan.id, ligne.id)]
            lignes.append({"plan_id": plan.id, "plan_libelle": plan.libelle, "plan_statut": plan.statut,
                           "ligne_id": ligne.id, "montant_du": info["montant_du"], "verse": info["verse"],
                           "reste": info["reste"], "echeance": info["echeance"],
                           "statut": info["statut"], "statut_label": LIBELLES_STATUT[info["statut"]],
                           "date_constat": plan.date_constat})
    return {"role": "coproprietaire", "total_restant_du": None, "nb_en_retard": None,
            "prochaine_echeance": None, "nb_plans_actifs": None, "mes_lignes": lignes}


def apercu_rappels(db: Session, copro: Copropriete, plan: PlanReglement, av: dict,
                   ligne_id: int | None = None) -> dict:
    """Aperçu avant envoi : un message par destinataire retenu (même contenu que l'e-mail)."""
    syndic_nom = _syndic_nom(db, copro)
    ag_date = date_ag(db, plan)
    destinataires, sans_email = [], []
    for ligne in lignes_a_rappeler(plan, av, ligne_id):
        info = av[(plan.id, ligne.id)]
        personne = proprietaire(db, ligne)
        nom = f"{personne.prenom} {personne.nom}".strip() if personne is not None else "—"
        if personne is None or not (personne.email or "").strip():
            sans_email.append({"ligne_id": ligne.id, "nom": nom})
            continue
        sujet, corps = preparer_rappel(copro, plan, info, personne, ag_date, syndic_nom)
        destinataires.append({
            "ligne_id": ligne.id, "nom": nom, "email": personne.email, "sujet": sujet, "corps": corps,
            "reste": float(info["reste"]),
            "notification_postale": bool(personne.notification_postale),
        })
    return {"destinataires": destinataires, "sans_email": sans_email}


def courriers_a_envoyer(db: Session, plan: PlanReglement, av: dict) -> list[dict]:
    """Lignes du plan avec les informations du courrier (adresse, voie postale)."""
    out = []
    for ligne in plan.lignes:
        info = av.get((plan.id, ligne.id))
        if info is None:
            continue
        personne = proprietaire(db, ligne)
        if personne is None:
            continue
        out.append({"ligne": ligne, "info": info, "personne": personne,
                    "ligne_id": ligne.id,
                    "nom": f"{personne.prenom} {personne.nom}".strip(),
                    "email": personne.email or "",
                    "adresse": (personne.adresse or "").strip(),
                    "notification_postale": bool(personne.notification_postale),
                    "debiteur": info["montant_du"] > 0 and info["reste"] > D("0.005")})
    return out


def creer_plan(db: Session, copro: Copropriete, data, user: User) -> PlanReglement:
    """Crée un plan et ses lignes (une par ensemble). Les lots doivent appartenir à la copropriété."""
    from fastapi import HTTPException
    plan = PlanReglement(
        copropriete_id=copro.id, libelle=data.libelle.strip(), resolution_id=data.resolution_id,
        date_constat=data.date_constat, echeance=data.echeance,
        rappel_periodicite_mois=data.rappel_periodicite_mois,
        rappel_destinataires=data.rappel_destinataires,
        rappel_j30=data.rappel_j30, rappel_lendemain=data.rappel_lendemain,
    )
    if not plan.libelle:
        raise HTTPException(422, "Le libellé du plan est obligatoire.")
    if plan.rappel_periodicite_mois not in PERIODICITES:
        raise HTTPException(422, "Périodicité de rappel invalide (0, 1, 2, 3 ou 6 mois).")
    if plan.rappel_destinataires not in DESTINATAIRES:
        raise HTTPException(422, "Destinataires invalides.")
    if plan.echeance < plan.date_constat:
        raise HTTPException(422, "L'échéance ne peut pas précéder la date du constat.")
    if not data.lignes:
        raise HTTPException(422, "Ajoutez au moins une ligne au plan.")
    if plan.resolution_id is not None:
        from app.models.ag import Resolution, AG
        res = db.get(Resolution, plan.resolution_id)
        ag = db.get(AG, res.ag_id) if res is not None else None
        if res is None or ag is None or ag.copropriete_id != copro.id:
            raise HTTPException(422, "Résolution introuvable dans cette copropriété.")
    plan.lignes = []
    vus = set()
    for l in data.lignes:
        lot = db.query(Lot).filter(Lot.id == l.lot_id, Lot.copropriete_id == copro.id).first()
        if lot is None:
            raise HTTPException(422, f"Lot {l.lot_id} introuvable dans cette copropriété.")
        principal = ensembles.principal(db, lot)
        if principal.id in vus:
            raise HTTPException(422, f"Le lot {principal.numero} figure deux fois dans le plan.")
        vus.add(principal.id)
        plan.lignes.append(PlanReglementLigne(
            lot_id=principal.id, personne_id=principal.proprietaire_id,
            montant_du=arrondi(D(l.montant_du)), echeance=l.echeance, rappel_actif=l.rappel_actif,
        ))
    db.add(plan)
    db.flush()
    return plan
