"""Régularisation des charges après approbation des comptes.

Loi n° 65-557, art. 14-1 : les copropriétaires versent des provisions sur le budget prévisionnel.
Décret n° 67-223, art. 6-2, 3° : « le trop ou moins perçu sur provisions, révélé par
l'approbation des comptes, est porté au crédit ou au débit du compte de celui qui est
copropriétaire lors de l'approbation des comptes » (Cass. 3e civ., 14 avr. 2016, n° 15-14.356).

- Charges réelles : dépenses de l'exercice hors fonds de travaux et hors travaux (financés par
  des appels distincts). Une dépense rattachée à un lot est imputée à ce seul lot ; les autres
  sont réparties aux tantièmes (plus fort reste).
- Provisions : parts « charges » des appels de l'exercice, hors appel de régularisation, hors
  appel « Reprise de solde » (reprise de l'historique : ce n'est pas une provision), hors appel
  de travaux (nature « travaux » : il finance les travaux, exclus des charges réelles) et hors
  appel d'arriérés constatés en AG (nature « arrieres » : ce sont des charges d'exercices passés,
  déjà appelées par le plan de règlement — les compter comme provisions les rembourserait).
  Les cotisations au fonds de travaux ne sont jamais régularisées (art. 14-2-1 : acquises au syndicat).
- Écart = réel − provisions : complément (> 0) ou crédit (< 0), dans un appel « Régularisation
  des charges » rattaché à l'exercice approuvé. Le lot est celui du propriétaire ACTUEL.
- Lots non séparables (lot principal + annexes) : une ligne et une part d'appel par ensemble, sur
  le lot principal, pour l'écart cumulé de l'ensemble (le calcul par lot ne change pas).
"""
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.money import D, arrondi, somme
from app.models.appel import AppelFonds, AppelLot
from app.models.lot import Lot
from app.models.mouvement import Mouvement
from app.services import ensembles
from app.services.country_rules import repartir_par_tantiemes
from app.services.fonds_travaux import cotisation_fonds_travaux

CATEGORIES_HORS_CHARGES = ("fonds_travaux", "travaux", "avance", "avoir")   # avance/avoir : remboursement, crédit interne


def appel_existant(db: Session, ex) -> AppelFonds | None:
    return db.query(AppelFonds).filter(AppelFonds.regularisation_de_id == ex.id).first()


def calcul(db: Session, ex) -> dict:
    lots = (db.query(Lot).filter(Lot.copropriete_id == ex.copropriete_id)
            .order_by(Lot.id).all())
    depenses = (db.query(Mouvement).filter(Mouvement.exercice_id == ex.id, Mouvement.type == "depense")
                .all())
    courantes = [m for m in depenses if (m.categorie or "autre") not in CATEGORIES_HORS_CHARGES]
    reel = {lot.id: D(0) for lot in lots}
    # Dépenses communes : chacune par sa clé de répartition (charges générales : tantièmes du lot).
    from app.services.cles import depenses_reparties
    for lot_id, montant in depenses_reparties(db, ex.copropriete_id, courantes).items():
        if lot_id in reel:
            reel[lot_id] += montant
    for m in courantes:
        if m.lot_id in reel:
            reel[m.lot_id] += D(m.montant or 0)

    provisions = {lot.id: D(0) for lot in lots}
    parts = (db.query(AppelLot).join(AppelFonds, AppelLot.appel_id == AppelFonds.id)
             .filter(AppelFonds.exercice_id == ex.id, AppelFonds.regularisation_de_id.is_(None),
                     AppelFonds.reprise_etat_id.is_(None), AppelFonds.nature.notin_(("travaux", "arrieres"))).all())
    for p in parts:
        if p.lot_id in provisions:
            provisions[p.lot_id] += D(p.montant_charges or 0)

    # Lots non séparables : une ligne (et une part d'appel) par ensemble, au nom du lot principal.
    lignes = []
    for groupe in ensembles.ensembles(db, ex.copropriete_id, lots):
        r = arrondi(somme(reel[l.id] for l in groupe))
        pr = arrondi(somme(provisions[l.id] for l in groupe))
        lignes.append({"lot_id": groupe[0].id, "lot_numero": groupe[0].numero,
                       "libelle": ensembles.libelle(groupe), "annexes": [l.numero for l in groupe[1:]],
                       "provisions": pr, "charges_reelles": r, "ecart": arrondi(r - pr)})
    existant = appel_existant(db, ex)
    return {
        "exercice_id": ex.id, "annee": ex.annee,
        "approuve": ex.comptes_approuves_le is not None,
        "comptes_approuves_le": ex.comptes_approuves_le,
        "appel_id": existant.id if existant else None,
        "lignes": lignes,
        "total_provisions": arrondi(somme(l["provisions"] for l in lignes)),
        "total_charges_reelles": arrondi(somme(l["charges_reelles"] for l in lignes)),
        "total_ecart": arrondi(somme(l["ecart"] for l in lignes)),
    }


def creer(db: Session, ex, date_echeance: date) -> AppelFonds:
    if ex.comptes_approuves_le is None:
        raise HTTPException(422, "Régularisation impossible avant l'approbation des comptes de "
                                 "l'exercice par l'assemblée générale (décret n° 67-223, art. 6-2).")
    if appel_existant(db, ex) is not None:
        raise HTTPException(409, f"Les charges de l'exercice {ex.annee} sont déjà régularisées.")
    # Saisie de rattrapage : l'échéance peut être passée (le complément est porté au compte du
    # copropriétaire à la date de l'approbation, décret n° 67-223, art. 6-2, 3°), mais jamais
    # antérieure à cette approbation.
    if date_echeance < ex.comptes_approuves_le:
        raise HTTPException(422, "L'échéance de la régularisation ne peut pas être antérieure à "
                                 "l'approbation des comptes de l'exercice "
                                 f"({ex.comptes_approuves_le:%d/%m/%Y}).")
    c = calcul(db, ex)
    lignes = [l for l in c["lignes"] if l["ecart"] != Decimal("0")]
    if not lignes:
        raise HTTPException(422, "Aucun écart entre provisions et charges réelles : rien à régulariser.")
    appel = AppelFonds(
        exercice_id=ex.id, regularisation_de_id=ex.id,
        libelle=f"Régularisation des charges {ex.annee}",
        date_emission=date.today(), date_echeance=date_echeance,
        montant_total=c["total_ecart"], inclut_fonds_travaux=False, fonds_travaux_montant=D(0),
    )
    db.add(appel)
    db.flush()
    for l in lignes:
        db.add(AppelLot(appel_id=appel.id, lot_id=l["lot_id"], montant_charges=l["ecart"],
                        montant_fonds_travaux=D(0)))
    return appel


def _par_ensemble(groupes, par_lot: dict) -> dict[int, Decimal]:
    """{lot principal : somme des montants des lots de l'ensemble}."""
    return {g[0].id: arrondi(somme(D(par_lot.get(l.id, 0)) for l in g)) for g in groupes}


def _arrieres_appeles(db: Session, copro_id: int, groupes) -> dict[int, Decimal]:
    """Montants des appels « arrieres » rattachés à une ligne de plan de règlement, par ensemble.

    Seule la part « charges » compte (un appel d'arriérés n'a jamais de fonds de travaux) ; la part
    du lot principal est ramenée à son ensemble par `_par_ensemble`.
    """
    from app.models.plan_reglement import PlanReglement, PlanReglementLigne
    parts = (db.query(AppelLot)
             .join(AppelFonds, AppelLot.appel_id == AppelFonds.id)
             .join(PlanReglementLigne, PlanReglementLigne.appel_id == AppelFonds.id)
             .join(PlanReglement, PlanReglementLigne.plan_id == PlanReglement.id)
             .filter(PlanReglement.copropriete_id == copro_id, AppelFonds.nature == "arrieres").all())
    par_lot: dict[int, Decimal] = {}
    for p in parts:
        par_lot[p.lot_id] = par_lot.get(p.lot_id, D(0)) + D(p.montant_charges or 0)
    return {k: v for k, v in _par_ensemble(groupes, par_lot).items() if v > 0}


def _deduire_arrieres(out: list[dict], arrieres: dict[int, Decimal]) -> list[dict]:
    """Déduit du « non appelé » les arriérés déjà appelés, par ensemble.

    Les exercices les plus anciens sont servis d'abord (FIFO, comme le recouvrement) : l'écart de
    l'ensemble (`ecarts`) puis le fonds de travaux manquant (`ft`) de chaque exercice sont diminués
    jusqu'à épuisement de l'arriéré. Une entrée qui n'a plus rien de non appelé disparaît. Un
    arriéré supérieur au non appelé connu n'est déduit que de ce qui existe (jamais de négatif).
    """
    if not arrieres:
        return out
    restant = dict(arrieres)
    for entree in sorted(out, key=lambda e: e["annee"]):
        for champ in ("ecarts", "ft"):
            for cle in list(entree[champ]):
                r = restant.get(cle, D(0))
                dispo = entree[champ][cle]
                if r <= 0 or dispo <= 0:
                    continue
                x = min(dispo, r)
                entree[champ][cle] = arrondi(dispo - x)
                restant[cle] = arrondi(r - x)
                if champ == "ecarts":
                    entree["ecart"] = arrondi(entree["ecart"] - x)
                else:
                    entree["fonds_travaux_manquant"] = arrondi(max(entree["fonds_travaux_manquant"] - x, D(0)))
                if entree[champ][cle] == 0:
                    del entree[champ][cle]
    return [e for e in out if e["ecarts"] or e["ft"]]


def en_attente(db: Session, copro_id: int) -> list[dict]:
    """Sommes pas encore appelées aux lots, par exercice (demandes de Fred, 07/12/2026). Les exercices couverts par
    la base de la reprise de l'historique sont exclus (leurs soldes sont dans la reprise).

    - Charges et travaux : dû = charges courantes réelles (comme `calcul`) + travaux (par leur clé, ou imputés à un
      lot) ; appelé = toutes les parts « charges » des appels de l'exercice, appel de régularisation compris, hors
      appels d'arriérés (nature « arrieres » : ce sont des charges d'exercices passés appelées par un plan de
      règlement, comptées une seule fois). Les travaux ne passent pas par la régularisation : sans appel de
      travaux, ils restent dus après elle.
    - Fonds de travaux, s'il est actif : cotisation = taux × budget voté ; sans budget, taux × charges courantes
      réelles (choix de Fred). Manquant = cotisation − parts « fonds de travaux » appelées, aux tantièmes généraux.
    - Arriérés déjà appelés (appels « arrieres » rattachés à une ligne de plan) : déduits du non appelé par
      ensemble, exercices les plus anciens d'abord (écarts puis fonds de travaux), pour que l'estimé ne les
      compte pas deux fois (tâche 146).

    Chaque entrée garde, par ensemble (clé : lot principal), l'écart (`ecarts`) et le fonds de travaux manquant
    (`ft`) pour le solde estimé du récapitulatif. Estimation : ces sommes ne sont dues qu'une fois appelées
    (régularisation après approbation des comptes, décret n° 67-223, art. 6-2 ; appel de travaux ; cotisation).
    """
    from app.models.copropriete import Copropriete
    from app.models.exercice import Exercice
    from app.services import reprise
    from app.services.cles import depenses_reparties
    copro = db.get(Copropriete, copro_id)
    lots = db.query(Lot).filter(Lot.copropriete_id == copro_id).order_by(Lot.id).all()
    groupes = ensembles.ensembles(db, copro_id, lots)
    b = reprise.base(db, copro_id)
    out = []
    for ex in db.query(Exercice).filter(Exercice.copropriete_id == copro_id).order_by(Exercice.annee).all():
        if b is not None and ex.annee <= b.date.year:
            continue
        c = calcul(db, ex)
        courantes = {l["lot_id"]: l["charges_reelles"] for l in c["lignes"]}          # déjà par ensemble
        travaux = [m for m in db.query(Mouvement).filter(Mouvement.exercice_id == ex.id, Mouvement.type == "depense",
                                                          Mouvement.categorie == "travaux")]
        travaux_lot: dict[int, Decimal] = dict(depenses_reparties(db, copro_id, travaux))
        for m in travaux:
            if m.lot_id is not None:
                travaux_lot[m.lot_id] = travaux_lot.get(m.lot_id, D(0)) + D(m.montant or 0)
        travaux_ens = _par_ensemble(groupes, travaux_lot)
        parts = (db.query(AppelLot).join(AppelFonds, AppelLot.appel_id == AppelFonds.id)
                 .filter(AppelFonds.exercice_id == ex.id, AppelFonds.reprise_etat_id.is_(None),
                         AppelFonds.nature != "arrieres").all())
        appele_lot: dict[int, Decimal] = {}
        ft_appele_lot: dict[int, Decimal] = {}
        for p in parts:
            appele_lot[p.lot_id] = appele_lot.get(p.lot_id, D(0)) + D(p.montant_charges or 0)
            ft_appele_lot[p.lot_id] = ft_appele_lot.get(p.lot_id, D(0)) + D(p.montant_fonds_travaux or 0)
        appele_ens = _par_ensemble(groupes, appele_lot)
        ecarts = {k: arrondi(courantes.get(k, D(0)) + travaux_ens[k] - appele_ens[k]) for k in appele_ens}
        ecarts = {k: v for k, v in ecarts.items() if v != Decimal("0")}

        budget = arrondi(somme(D(l.montant or 0) for l in ex.budget_lines))
        # Cotisation de l'exercice : montant voté (Comptes) s'il est saisi, sinon taux × budget ou charges réelles.
        ft_du = cotisation_fonds_travaux(copro, ex, base=budget if budget > 0 else c["total_charges_reelles"])
        ft_appele = arrondi(somme(ft_appele_lot.values()))
        ft: dict[int, Decimal] = {}
        if ft_du > ft_appele:
            du_lot = {p["lot"].id: p["montant_charges"] for p in repartir_par_tantiemes(ft_du, lots)} if lots else {}
            ft = {k: v for k, v in _par_ensemble(groupes, {i: du_lot.get(i, D(0)) - ft_appele_lot.get(i, D(0))
                                                           for i in du_lot}).items() if v != Decimal("0")}
        if not ecarts and not ft:
            continue
        out.append({"exercice_id": ex.id, "annee": ex.annee, "cloture": bool(ex.cloture), "approuve": c["approuve"],
                    "regularise": appel_existant(db, ex) is not None,
                    "charges_reelles": c["total_charges_reelles"], "travaux": arrondi(somme(travaux_ens.values())),
                    "provisions": arrondi(somme(appele_ens.values())),
                    "ecart": arrondi(somme(courantes.values()) + somme(travaux_ens.values()) - somme(appele_ens.values())),
                    "fonds_travaux_du": ft_du, "fonds_travaux_appele": ft_appele,
                    "fonds_travaux_manquant": max(arrondi(ft_du - ft_appele), D(0)),
                    "ecarts": ecarts, "ft": ft})
    return _deduire_arrieres(out, _arrieres_appeles(db, copro_id, groupes))
