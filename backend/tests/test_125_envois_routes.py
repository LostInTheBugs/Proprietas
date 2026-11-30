"""Envois après #125 : résultats et journal d'audit identiques (session courte d'écriture).

Vérifie les routes qui n'avaient aucun test d'envoi : relance d'un lot (service appelé par
la route et par le cron) et situation du fonds de travaux.
"""
from app.core.money import D
from app.models.audit import AuditLog
from app.models.exercice import Exercice
from app.models.lot import Lot
from app.models.relance import Relance
from app.routes import export as routes_export
from app.routes import relances as routes_relances
from app.routes.relances import envoyer_relance_lot
from tests.conftest import _make_membre, auth


def test_relance_d_un_lot_ecrit_historique_et_audit(db, copro_a, monkeypatch):
    membre = _make_membre(db, "rl@exemple.fr", copro_a)
    lot = Lot(copropriete_id=copro_a.id, numero="7", tantiemes=500, proprietaire_id=membre.id)
    db.add(lot)
    db.commit()
    e = {"lot": lot, "libelle": "Lot 7", "personne": membre, "solde": D("120"),
         "appels_charges": D("120"), "appels_fonds": D("0"), "encaisse": D("0")}
    envois = []
    monkeypatch.setattr(routes_relances, "envoyer_email",
                        lambda copro, dest, sujet, corps: envois.append((dest, sujet)))

    statut = envoyer_relance_lot(db, copro_a, e, "Syndic Test")

    assert statut == "envoye"
    assert envois == [("rl@exemple.fr", "Rappel de règlement — lot 7 — Résidence A")]
    db.expire_all()
    relance = db.query(Relance).one()
    assert (relance.lot_id, relance.personne_id, relance.statut) == (lot.id, membre.id, "envoye")
    assert relance.montant_du == D("120")
    trace = db.query(AuditLog).filter(AuditLog.action == "relance_envoyee").one()
    assert trace.detail == "Lot 7 → rl@exemple.fr (automatique, envoye)"


def test_situation_fonds_resultat_et_audit(client, db, copro_a, token_a, monkeypatch):
    membre = _make_membre(db, "sf@exemple.fr", copro_a)
    db.add(Lot(copropriete_id=copro_a.id, numero="3", tantiemes=1000, proprietaire_id=membre.id))
    db.add(Exercice(copropriete_id=copro_a.id, annee=2026, cloture=False))
    db.commit()
    envois = []
    monkeypatch.setattr(routes_export, "envoyer_email",
                        lambda copro, dest, sujet, corps: envois.append((dest, sujet, corps)))

    r = client.post("/api/export/situation-fonds", headers=auth(token_a))

    assert r.status_code == 200, r.text
    assert r.json() == {"envoyes": 1, "sans_email": 0, "erreurs": []}
    assert envois[0][0] == "sf@exemple.fr"
    assert "fonds de travaux" in envois[0][1] and "Lot 3" in envois[0][2]
    db.expire_all()
    trace = db.query(AuditLog).filter(AuditLog.action == "situation_fonds").one()
    assert trace.detail == "1 envoi(s), 0 sans email"
