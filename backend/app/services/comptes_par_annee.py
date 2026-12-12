"""Compte de chaque copropriétaire, année par année (demande de Fred, 08/12/2026).

Pour chaque copropriétaire actuel (ses lots, annexes comprises) et chaque exercice :
- appelé (débit) : parts « charges » + « fonds de travaux » des appels rattachés à l'exercice ; l'appel
  « Reprise de solde » compte dans son exercice d'origine ;
- payé (crédit) : encaissements du lot rattachés à l'exercice ;
- solde = appelé − payé (> 0 : dette, < 0 : crédit) ;
- non appelé (estimé) : charges, travaux et fonds de travaux de l'exercice pas encore appelés
  (`regularisation.en_attente`) ; estimé = solde + non appelé.

Mêmes sources que les soldes du tableau de bord (`soldes.parts_lot`, `soldes.encaissements_lot` : base de la
reprise et coupure des ventes appliquées), donc la somme des années retombe sur le solde et le cumul estimé du
récapitulatif. L'écran choisit « l'année seule » ou « cumul jusqu'à l'année ». Les anciens propriétaires (vendeurs)
n'apparaissent pas : leur compte est dans Recouvrement.
"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import Session

from app.core.money import D, arrondi
from app.models.exercice import Exercice
from app.models.lot import Lot
from app.models.user import User
from app.services import ensembles, presences, regularisation, soldes

CHAMPS = ("appele", "paye", "non_appele")


def calcul(db: Session, copro_id: int) -> dict:
    exercices = db.query(Exercice).filter(Exercice.copropriete_id == copro_id).order_by(Exercice.annee).all()
    annee_de = {e.id: e.annee for e in exercices}
    lots = db.query(Lot).filter(Lot.copropriete_id == copro_id).order_by(Lot.id).all()
    attente = regularisation.en_attente(db, copro_id)

    lignes: dict[int | None, dict] = {}
    for groupe in ensembles.ensembles(db, copro_id, lots):
        principal = groupe[0]
        ligne = lignes.setdefault(principal.proprietaire_id, {
            "personne_id": principal.proprietaire_id, "lots": [],
            "valeurs": defaultdict(lambda: {k: D(0) for k in CHAMPS})})
        ligne["lots"] += [l.numero for l in groupe]
        v = ligne["valeurs"]
        for lot in groupe:
            for p, appel in soldes.parts_lot(db, lot):
                v[annee_de[appel.exercice_id]]["appele"] += D(p.montant_charges or 0) + D(p.montant_fonds_travaux or 0)
            for m in soldes.encaissements_lot(db, lot):
                v[annee_de.get(m.exercice_id, m.date.year)]["paye"] += D(m.montant or 0)
        for a in attente:
            v[a["annee"]]["non_appele"] += D(a["ecarts"].get(principal.id, 0)) + D(a["ft"].get(principal.id, 0))

    annees = sorted(set(annee_de.values()) | {y for l in lignes.values() for y in l["valeurs"]})
    out = []
    for pid, ligne in lignes.items():
        personne = db.get(User, pid) if pid is not None else None
        valeurs = []
        for y in annees:
            x = ligne["valeurs"].get(y) or {k: D(0) for k in CHAMPS}
            appele, paye, non_appele = (arrondi(x[k]) for k in CHAMPS)
            solde = arrondi(appele - paye)
            valeurs.append({"annee": y, "appele": appele, "paye": paye, "solde": solde,
                            "non_appele": non_appele, "estime": arrondi(solde + non_appele)})
        out.append({"personne_id": pid,
                    "nom": presences.nom(personne) if pid is not None else "Sans propriétaire",
                    "lots": ligne["lots"], "annees": valeurs})
    out.sort(key=lambda l: (l["nom"].lower(), l["lots"]))
    return {"annees": annees, "lignes": out}


def tableau(d: dict, annee: int, cumul: bool) -> dict:
    """Valeurs d'un copropriétaire pour l'année seule ou en cumul jusqu'à `annee`, comme l'écran
    (components/ComptesParAnnee.tsx) : « aurait dû verser » = appelé + pas encore appelé,
    « reste » = aurait dû verser − a versé (= solde + pas encore appelé)."""
    lignes = []
    champs = (*CHAMPS, "solde", "estime")
    total = {k: D(0) for k in champs}
    for ligne in d["lignes"]:
        v = {k: D(0) for k in champs}
        for a in ligne["annees"]:
            if (a["annee"] <= annee) if cumul else (a["annee"] == annee):
                for k in champs:
                    v[k] += D(a[k])
        v = {k: arrondi(x) for k, x in v.items()}
        v["du"] = arrondi(v["appele"] + v["non_appele"])
        for k in champs:
            total[k] += v[k]
        lignes.append({"nom": ligne["nom"], "lots": ligne["lots"], **v})
    total = {k: arrondi(x) for k, x in total.items()}
    total["du"] = arrondi(total["appele"] + total["non_appele"])
    return {"annee": annee, "cumul": cumul, "lignes": lignes, "total": total,
            "avec_ajustement": any(abs(l["non_appele"]) >= D("0.005") for l in lignes)}

