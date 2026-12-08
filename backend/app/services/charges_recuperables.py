"""Charges récupérables sur le locataire (décret n° 87-713 du 26 août 1987 ; demande de Fred, 08/12/2026).

Le bailleur ne refacture à son locataire que les charges de la liste limitative du décret : eau, électricité et
chauffage des parties communes, nettoyage et entretien courant, contrat d'entretien de l'ascenseur (en partie)…
Jamais l'assurance de l'immeuble, les honoraires du syndic ni les travaux.

- Taux récupérable d'une dépense : `mouvements.recuperable_pct` s'il est saisi (0 à 100), sinon celui de sa
  catégorie (`TAUX_DEFAUT` : énergie et entretien 100 %, le reste 0 %).
- Quote-part du copropriétaire : la répartition de la dépense (lot imputé, ou clé de répartition, ou tantièmes
  généraux, comme la régularisation), puis récupérable = quote-part × taux.
- Pas des charges, donc absents : versements au fonds de travaux et remboursements d'avances.
- Par copropriétaire actuel et par exercice : détail par catégorie et par dépense, et totaux.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.money import D, arrondi
from app.models.exercice import Exercice
from app.models.lot import Lot
from app.models.mouvement import Mouvement
from app.models.user import User
from app.services import ensembles, presences

TAUX_DEFAUT = {"energie": D(100), "entretien": D(100)}
EXCLUES = ("fonds_travaux", "avance")
LIBELLES = {
    "energie": "Eau, électricité, chauffage", "entretien": "Nettoyage, maintenance, entretien",
    "assurance": "Assurances", "charges": "Administration, honoraires et charges courantes",
    "autre": "Autres charges", "travaux": "Travaux",
}


def taux(m: Mouvement) -> Decimal:
    if m.recuperable_pct is not None:
        return D(m.recuperable_pct)
    return TAUX_DEFAUT.get(m.categorie or "autre", D(0))


def _quotes_parts(db: Session, copro_id: int, m: Mouvement) -> dict[int, Decimal]:
    if m.lot_id is not None:
        return {m.lot_id: D(m.montant or 0)}
    from app.services.cles import repartir
    return repartir(db, copro_id, arrondi(D(m.montant or 0)), m.cle_id)


def calcul(db: Session, copro_id: int, annee: int) -> dict:
    exercices = db.query(Exercice).filter(Exercice.copropriete_id == copro_id).order_by(Exercice.annee).all()
    ex = next((e for e in exercices if e.annee == annee), None)
    depenses = [] if ex is None else [
        m for m in db.query(Mouvement).filter(Mouvement.exercice_id == ex.id, Mouvement.type == "depense")
        .order_by(Mouvement.date, Mouvement.id) if (m.categorie or "autre") not in EXCLUES]
    lots = db.query(Lot).filter(Lot.copropriete_id == copro_id).order_by(Lot.id).all()
    proprietaire = {l.id: groupe[0].proprietaire_id
                    for groupe in ensembles.ensembles(db, copro_id, lots) for l in groupe}

    lignes: dict[int | None, dict] = {}
    for l in lots:
        pid = proprietaire.get(l.id, l.proprietaire_id)
        ligne = lignes.setdefault(pid, {"personne_id": pid, "lots": [], "categories": {}, "depenses": []})
        ligne["lots"].append(l.numero)
    for m in depenses:
        t = taux(m)
        par_personne: dict[int | None, Decimal] = {}
        for lot_id, part in _quotes_parts(db, copro_id, m).items():
            pid = proprietaire.get(lot_id)
            if pid in lignes:
                par_personne[pid] = par_personne.get(pid, D(0)) + D(part)
        for pid, part in par_personne.items():
            part = arrondi(part)
            if part == 0:
                continue
            rec = arrondi(part * t / D(100))
            ligne = lignes[pid]
            cat = m.categorie or "autre"
            c = ligne["categories"].setdefault(cat, {"categorie": cat, "libelle": LIBELLES.get(cat, cat),
                                                     "total": D(0), "recuperable": D(0)})
            c["total"] += part
            c["recuperable"] += rec
            ligne["depenses"].append({"date": m.date, "libelle": m.libelle, "categorie": cat, "taux": t,
                                      "total_depense": arrondi(D(m.montant or 0)), "quote_part": part,
                                      "recuperable": rec})
    out = []
    for pid, ligne in lignes.items():
        personne = db.get(User, pid) if pid is not None else None
        cats = sorted(ligne["categories"].values(), key=lambda c: list(LIBELLES).index(c["categorie"])
                      if c["categorie"] in LIBELLES else 99)
        for c in cats:
            c["non_recuperable"] = arrondi(c["total"] - c["recuperable"])
        total = arrondi(sum((c["total"] for c in cats), D(0)))
        rec = arrondi(sum((c["recuperable"] for c in cats), D(0)))
        out.append({"personne_id": pid, "nom": presences.nom(personne) if pid is not None else "Sans propriétaire",
                    "lots": ligne["lots"], "categories": cats, "depenses": ligne["depenses"],
                    "total": total, "recuperable": rec, "non_recuperable": arrondi(total - rec)})
    out.sort(key=lambda l: (l["nom"].lower(), l["lots"]))
    return {"annee": annee, "annees": [e.annee for e in exercices], "lignes": out}
