"""Génération des appels de provisions d'un exercice depuis le budget voté.

Chaque appel porte sa part du budget (répartie clé par clé comme le budget) et sa part de la cotisation au
fonds de travaux de l'exercice (montant voté, sinon taux × budget), répartie aux tantièmes généraux. La
cotisation annuelle est divisée en parts égales au centime, le dernier appel recevant le reste : la somme des
parts « fonds de travaux » vaut exactement la cotisation de l'exercice, arrondis compris.

Dates des appels (tâche 151) : une mensualité paie les charges DU mois. Pour l'appel i sur nb, le début de
période est le 1er du mois (1 + 12·i/nb) de N ; l'échéance tombe le « jour d'échéance » réglé
(`coproprietes.appel_jour_echeance`, 1 à 28, défaut 5) de ce mois, et l'émission a lieu le 1er du mois
`coproprietes.appel_mois_avance` mois avant ce début (0 à 3, défaut 1 : l'appel de janvier N est émis
le 01/12/N−1 et reste rattaché à l'exercice N).
"""
from datetime import date

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.money import D, arrondi, somme
from app.models.appel import AppelFonds, AppelLot
from app.models.lot import Lot
from app.services import cles
from app.services.country_rules import repartir_par_tantiemes
from app.services.exercices import exiger_date_dans_exercice, exiger_ouvert
from app.services.fonds_travaux import cotisation_fonds_travaux, parts_par_appel

MAX_APPELS = 12
JOUR_ECHEANCE_DEFAUT = 5
MOIS_AVANCE_DEFAUT = 1
NB_APPELS_DEFAUT = 4
MOIS_FR = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
           "septembre", "octobre", "novembre", "décembre")


def debut_periode(annee: int, i: int, nb: int) -> date:
    """1er du mois de début de la période du i-ème appel sur nb (0 ≤ i < nb)."""
    return date(annee, 1 + (12 * i) // nb, 1)


def premier_du_mois_decale(d: date, mois: int) -> date:
    """1er du mois, `mois` mois avant le mois de `d`."""
    total = d.year * 12 + (d.month - 1) - int(mois)
    return date(total // 12, total % 12 + 1, 1)


def dates_appel(annee: int, i: int, nb: int, jour_echeance: int = JOUR_ECHEANCE_DEFAUT,
                mois_avance: int = MOIS_AVANCE_DEFAUT) -> tuple[date, date]:
    """Dates (émission, échéance) du i-ème appel sur nb.

    Échéance = jour réglé (1 à 28) du mois de début de période ; émission = 1er du mois,
    `mois_avance` mois avant ce début (0 à 3) — l'appel de janvier N part donc le 01/12/N−1 par défaut.
    """
    debut = debut_periode(annee, i, nb)
    jour = min(max(int(jour_echeance), 1), 28)
    echeance = date(debut.year, debut.month, jour)
    emission = premier_du_mois_decale(debut, min(max(int(mois_avance), 0), 3))
    return emission, echeance


def libelle_appel(annee: int, i: int, nb: int) -> str:
    """Libellé portant la période : « Provisions 2027 — janvier (1/12) », « … — T1 (1/4) »."""
    if nb == 12:
        periode = MOIS_FR[i]
    elif nb == 4:
        periode = f"T{i + 1}"
    elif nb == 2:
        periode = f"S{i + 1}"
    elif nb == 1:
        periode = "année"
    else:
        periode = f"période {i + 1}"
    return f"Provisions {annee} — {periode} ({i + 1}/{nb})"


def preparer(db: Session, copro, ex, nb_appels: int | None = None,
             verifier_existants: bool = True) -> list[dict]:
    """Prépare les appels de provisions de l'exercice (sans les écrire) : libellés, dates, parts."""
    exiger_ouvert(ex)
    nb = int(nb_appels) if nb_appels is not None else int(copro.appel_nb_defaut or NB_APPELS_DEFAUT)
    if not 1 <= nb <= MAX_APPELS:
        raise HTTPException(422, f"Nombre d'appels par exercice : entre 1 et {MAX_APPELS}.")
    lots = db.query(Lot).filter(Lot.copropriete_id == copro.id).order_by(Lot.id).all()
    if not lots:
        raise HTTPException(400, "Créez d'abord des lots avec des tantièmes")
    if verifier_existants:
        existants = db.query(AppelFonds).filter(AppelFonds.exercice_id == ex.id,
                                                AppelFonds.reprise_etat_id.is_(None)).count()
        if existants:
            raise HTTPException(409, f"L'exercice {ex.annee} a déjà {existants} appel(s) de fonds : la génération "
                                     "n'ajoute pas d'appels à un exercice déjà appelé.")
    budget = arrondi(somme(D(b.montant or 0) for b in ex.budget_lines))
    if budget <= 0:
        raise HTTPException(422, f"Aucune ligne de budget pour {ex.annee} : ajoutez le budget avec "
                                 "\"+ Ligne budget\". Un appel de fonds saisi à la main ne compte pas comme budget.")
    jour = int(copro.appel_jour_echeance or JOUR_ECHEANCE_DEFAUT)
    mois_avance = (copro.appel_mois_avance if copro.appel_mois_avance is not None
                   else MOIS_AVANCE_DEFAUT)
    cotisation = cotisation_fonds_travaux(copro, ex, base=budget)
    parts_budget = parts_par_appel(budget, nb)
    parts_fonds = parts_par_appel(cotisation, nb)
    specs: list[dict] = []
    for i in range(nb):
        emission, echeance = dates_appel(ex.annee, i, nb, jour, mois_avance)
        exiger_date_dans_exercice(ex, emission, provisions=True)
        charges = cles.repartir_selon_budget(db, copro.id, ex.id, parts_budget[i])
        fonds = ({p["lot"].id: p["montant_charges"] for p in repartir_par_tantiemes(parts_fonds[i], lots)}
                 if parts_fonds[i] > 0 else {})
        parts = []
        for lot in lots:
            mc, mf = charges.get(lot.id, D(0)), fonds.get(lot.id, D(0))
            if mc or mf:
                parts.append({"lot_id": lot.id, "montant_charges": mc, "montant_fonds_travaux": mf})
        specs.append({
            "exercice_id": ex.id,
            "libelle": libelle_appel(ex.annee, i, nb),
            "date_emission": emission,
            "date_echeance": echeance,
            "montant_total": parts_budget[i],
            "inclut_fonds_travaux": parts_fonds[i] > 0,
            "fonds_travaux_montant": arrondi(somme(fonds.values())) if fonds else D(0),
            "cle_id": None,
            "nature": "provisions",
            "parts": parts,
        })
    return specs


def ecrire(db: Session, specs: list[dict]) -> list[AppelFonds]:
    """Crée en base les appels décrits par `preparer` (l'appelant commite)."""
    out: list[AppelFonds] = []
    for s in specs:
        appel = AppelFonds(
            exercice_id=s["exercice_id"], libelle=s["libelle"],
            date_emission=s["date_emission"], date_echeance=s["date_echeance"],
            montant_total=s["montant_total"], inclut_fonds_travaux=s["inclut_fonds_travaux"],
            fonds_travaux_montant=s["fonds_travaux_montant"], cle_id=s["cle_id"], nature=s["nature"],
        )
        db.add(appel)
        db.flush()
        for p in s["parts"]:
            db.add(AppelLot(appel_id=appel.id, **p))
        out.append(appel)
    return out


def generer(db: Session, copro, ex, nb_appels: int | None = None) -> list[AppelFonds]:
    """Crée les `nb_appels` appels de provisions de l'exercice ; refuse d'ajouter à un exercice déjà appelé."""
    return ecrire(db, preparer(db, copro, ex, nb_appels))


def previsualiser(db: Session, copro, ex, nb_appels: int | None = None) -> list[dict]:
    """Aperçu des appels que la régénération créerait, sans rien modifier."""
    specs = preparer(db, copro, ex, nb_appels, verifier_existants=False)
    return [{"libelle": s["libelle"], "date_emission": s["date_emission"], "date_echeance": s["date_echeance"],
             "montant_total": s["montant_total"], "inclut_fonds_travaux": s["inclut_fonds_travaux"],
             "fonds_travaux_montant": s["fonds_travaux_montant"], "parts": s["parts"]} for s in specs]
