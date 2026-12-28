"""Contrôle de cohérence comptable (tâche 163, lot G) — LECTURE SEULE, aucun commit.

Quatre contrôles, tous calculés depuis les tables existantes, sans écriture :

1. « somme des mouvements par exercice et clôture » : pour chaque exercice, encaissements −
   dépenses des comptes bancaires (`reprise._flux` : hors banque et factures à payer exclus,
   virements internes comptés), puis solde cumulé à la clôture (31/12) comparé au relevé bancaire
   saisi à cette date quand il existe (`reprise.soldes_banque`) — un écart signale un mouvement
   manquant ou mal daté. Un mouvement daté après l'approbation des comptes
   (`exercices.comptes_approuves_le`) d'un exercice clôturé est aussi signalé.
2. « appels lettrés dont le paiement n'existe plus » : un mouvement porte un `appel_id` qui ne
   désigne plus d'appel de la copropriété (appel supprimé — SQLite ne pose pas ON DELETE SET NULL)
   ou un appel d'une autre copropriété : le lettrage est orphelin.
3. « mouvements hors de l'année de leur exercice » : `mouvement.date.year != exercice.annee`.
4. « soldes négatifs du fonds de travaux » : solde cumulé du compte du fonds de travaux
   (encaissements `fonds_travaux` + virements internes reçus − dépenses de ce compte) négatif à
   la clôture d'un exercice.

Le résultat est un dict prêt pour l'API (`controler(db, copro_id)`) : montants en float, comme
les autres réponses de l'application.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.money import D, arrondi
from app.models.appel import AppelFonds
from app.models.exercice import Exercice
from app.models.mouvement import Mouvement
from app.services import reprise

COMPTES = ("syndicat", "fonds_travaux")


def _soldes_au(db: Session, copro_id: int, jour: date) -> dict[str, "D"]:
    """Solde des deux comptes à la date `jour` : base de l'historique + mouvements de la période.

    Même règle que `reprise.tresorerie` (base de l'historique, relevé saisi à cette date, sinon
    somme de tous les mouvements depuis l'origine), arrêtée au `jour` demandé.
    """
    b = reprise.base(db, copro_id)
    sb = (reprise.soldes_banque(db, copro_id, b.date) if b is not None
          else {"syndicat": None, "fonds_travaux": None})
    out = {}
    for compte in COMPTES:
        depart = sb[compte]
        debut = b.date if depart is not None else None
        f = reprise._flux(db, copro_id, debut, jour)[compte]
        out[compte] = arrondi(D(depart or 0) + f["encaissement"] - f["depense"])
    return out


def _exercices(db: Session, copro_id: int) -> list[Exercice]:
    return (db.query(Exercice).filter(Exercice.copropriete_id == copro_id)
            .order_by(Exercice.annee, Exercice.id).all())


def _controle_exercices(db: Session, copro_id: int, exercices: list[Exercice]):
    """Contrôle 1 : somme des mouvements par exercice et solde de clôture."""
    lignes, anomalies = [], []
    for ex in exercices:
        flux = reprise._flux(db, copro_id, date(ex.annee - 1, 12, 31), date(ex.annee, 12, 31))
        fin = date(ex.annee, 12, 31)
        soldes = _soldes_au(db, copro_id, fin)
        releves = reprise.soldes_banque(db, copro_id, fin)
        ligne = {"exercice_id": ex.id, "annee": ex.annee, "cloture": bool(ex.cloture),
                 "comptes_approuves_le": (ex.comptes_approuves_le.isoformat()
                                          if ex.comptes_approuves_le else None)}
        for compte in COMPTES:
            enc, dep = flux[compte]["encaissement"], flux[compte]["depense"]
            releve = releves[compte]
            ecart = arrondi(D(releve) - soldes[compte]) if releve is not None else None
            ligne.update({
                f"encaissements_{compte}": float(arrondi(enc)),
                f"depenses_{compte}": float(arrondi(dep)),
                f"net_{compte}": float(arrondi(enc - dep)),
                f"solde_cloture_{compte}": float(soldes[compte]),
                f"releve_{compte}": (float(arrondi(releve)) if releve is not None else None),
                f"ecart_{compte}": (float(ecart) if ecart is not None else None),
            })
            if ecart is not None and ecart != 0:
                anomalies.append({
                    "type": "ecart_cloture", "exercice_id": ex.id, "annee": ex.annee,
                    "compte": compte, "solde_cloture": float(soldes[compte]),
                    "releve": float(arrondi(releve)), "ecart": float(ecart),
                    "detail": (f"Exercice {ex.annee}, compte {compte} : solde de clôture calculé "
                               f"{soldes[compte]} € ≠ relevé bancaire du 31/12 ({arrondi(releve)} €).")})
        # Un exercice clôturé dont les comptes sont approuvés ne doit plus recevoir de mouvement
        # daté après l'approbation (les routes le refusent ; une saisie directe en base passerait).
        if ex.cloture and ex.comptes_approuves_le:
            tardifs = [m for m in db.query(Mouvement).filter(
                Mouvement.copropriete_id == copro_id, Mouvement.exercice_id == ex.id).all()
                if m.date is not None and m.date > ex.comptes_approuves_le]
            for m in tardifs:
                anomalies.append({
                    "type": "mouvement_apres_cloture", "exercice_id": ex.id, "annee": ex.annee,
                    "mouvement_id": m.id, "date": m.date.isoformat(),
                    "detail": (f"Mouvement #{m.id} du {m.date} rattaché à l'exercice {ex.annee}, "
                               f"clôturé et approuvé le {ex.comptes_approuves_le}.")})
        lignes.append(ligne)
    return lignes, anomalies


def _lettrages_orphelins(db: Session, copro_id: int) -> list[dict]:
    """Contrôle 2 : mouvement lettré (`appel_id`) dont l'appel n'existe plus dans la copropriété."""
    rows = (db.query(Mouvement)
            .outerjoin(AppelFonds, Mouvement.appel_id == AppelFonds.id)
            .outerjoin(Exercice, AppelFonds.exercice_id == Exercice.id)
            .filter(Mouvement.copropriete_id == copro_id, Mouvement.appel_id.isnot(None),
                    or_(AppelFonds.id.is_(None), Exercice.copropriete_id != copro_id,
                        Exercice.id.is_(None)))
            .order_by(Mouvement.id).all())
    return [{"mouvement_id": m.id, "appel_id": m.appel_id, "date": m.date.isoformat() if m.date else None,
             "montant": float(arrondi(D(m.montant or 0))), "libelle": m.libelle or "",
             "detail": (f"Mouvement #{m.id} « {m.libelle or ''} » lettré sur l'appel "
                        f"#{m.appel_id}, qui n'existe pas (ou plus) dans la copropriété.")}
            for m in rows]


def _mouvements_hors_exercice(db: Session, copro_id: int) -> list[dict]:
    """Contrôle 3 : mouvement dont l'année de la date diffère de l'année de son exercice."""
    rows = (db.query(Mouvement, Exercice)
            .join(Exercice, Mouvement.exercice_id == Exercice.id)
            .filter(Mouvement.copropriete_id == copro_id)
            .order_by(Mouvement.id).all())
    out = []
    for m, ex in rows:
        if m.date is not None and m.date.year != ex.annee:
            out.append({"mouvement_id": m.id, "exercice_id": ex.id, "exercice_annee": ex.annee,
                        "date": m.date.isoformat(),
                        "montant": float(arrondi(D(m.montant or 0))), "libelle": m.libelle or "",
                        "detail": (f"Mouvement #{m.id} du {m.date} (année {m.date.year}) rattaché à "
                                   f"l'exercice {ex.annee}.")})
    return out


def _soldes_fonds_negatifs(db: Session, copro_id: int, exercices: list[Exercice]) -> list[dict]:
    """Contrôle 4 : solde cumulé du compte du fonds de travaux négatif à la clôture d'un exercice."""
    out = []
    for ex in exercices:
        solde = _soldes_au(db, copro_id, date(ex.annee, 12, 31))["fonds_travaux"]
        if solde < 0:
            out.append({"exercice_id": ex.id, "annee": ex.annee, "solde": float(solde),
                        "detail": (f"Compte du fonds de travaux négatif au 31/12/{ex.annee} : "
                                   f"{solde} €.")})
    return out


def controler(db: Session, copro_id: int) -> dict:
    """Contrôle de cohérence complet d'une copropriété (lecture seule)."""
    exercices = _exercices(db, copro_id)
    lignes, anomalies_ex = _controle_exercices(db, copro_id, exercices)
    orphelins = _lettrages_orphelins(db, copro_id)
    hors = _mouvements_hors_exercice(db, copro_id)
    negatifs = _soldes_fonds_negatifs(db, copro_id, exercices)
    controles = [
        {"code": "mouvements_cloture", "libelle": "Somme des mouvements par exercice et clôture",
         "ok": not anomalies_ex, "nombre": len(anomalies_ex)},
        {"code": "lettrages_orphelins", "libelle": "Appels lettrés dont le paiement n'existe plus",
         "ok": not orphelins, "nombre": len(orphelins)},
        {"code": "mouvements_hors_exercice", "libelle": "Mouvements hors de l'année de leur exercice",
         "ok": not hors, "nombre": len(hors)},
        {"code": "fonds_travaux_negatif", "libelle": "Soldes négatifs du fonds de travaux",
         "ok": not negatifs, "nombre": len(negatifs)},
    ]
    return {
        "copropriete_id": copro_id,
        "ok": all(c["ok"] for c in controles),
        "anomalies": sum(c["nombre"] for c in controles),
        "controles": controles,
        "exercices": lignes,
        "anomalies_exercices": anomalies_ex,
        "lettrages_orphelins": orphelins,
        "mouvements_hors_exercice": hors,
        "soldes_fonds_travaux_negatifs": negatifs,
    }
