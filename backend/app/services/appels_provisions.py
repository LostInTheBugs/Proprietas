"""Génération des appels de provisions d'un exercice depuis le budget voté.

Chaque appel porte sa part du budget (répartie clé par clé comme le budget) et sa part de la cotisation au
fonds de travaux de l'exercice (montant voté, sinon taux × budget), répartie aux tantièmes généraux. La
cotisation annuelle est divisée en parts égales au centime, le dernier appel recevant le reste : la somme des
parts « fonds de travaux » vaut exactement la cotisation de l'exercice, arrondis compris.
"""
from datetime import date

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.money import D, arrondi, somme
from app.models.appel import AppelFonds, AppelLot
from app.models.lot import Lot
from app.services import cles
from app.services.country_rules import repartir_par_tantiemes
from app.services.fonds_travaux import cotisation_fonds_travaux, parts_par_appel

MAX_APPELS = 12


def preparer(db: Session, copro, ex, nb_appels: int = 4, verifier_existants: bool = True) -> list[dict]:
    """Prépare les appels de provisions de l'exercice (sans les écrire) : libellés, dates, parts."""
    nb = int(nb_appels or 4)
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
    cotisation = cotisation_fonds_travaux(copro, ex, base=budget)
    parts_budget = parts_par_appel(budget, nb)
    parts_fonds = parts_par_appel(cotisation, nb)
    specs: list[dict] = []
    for i in range(nb):
        emission = date(ex.annee, 1 + (12 * i) // nb, 1)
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
            "libelle": f"Provisions {ex.annee} — appel {i + 1}/{nb}",
            "date_emission": emission,
            "date_echeance": emission,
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


def generer(db: Session, copro, ex, nb_appels: int = 4) -> list[AppelFonds]:
    """Crée les `nb_appels` appels de provisions de l'exercice ; refuse d'ajouter à un exercice déjà appelé."""
    return ecrire(db, preparer(db, copro, ex, nb_appels))


def previsualiser(db: Session, copro, ex, nb_appels: int = 4) -> list[dict]:
    """Aperçu des appels que la régénération créerait, sans rien modifier."""
    specs = preparer(db, copro, ex, nb_appels, verifier_existants=False)
    return [{"libelle": s["libelle"], "date_emission": s["date_emission"], "date_echeance": s["date_echeance"],
             "montant_total": s["montant_total"], "inclut_fonds_travaux": s["inclut_fonds_travaux"],
             "fonds_travaux_montant": s["fonds_travaux_montant"], "parts": s["parts"]} for s in specs]
