"""Modifier ou supprimer une AG saisie par erreur ou d'essai (demande de Fred, 20/11/2026)."""
from datetime import date, datetime, timedelta

from app.models.ag import (AG, AgReponse, AgSondage, AgSondageDisponibilite, AgSondageProposition,
                           Resolution, Vote, VoteCorrespondance)
from app.models.audit import AuditLog
from app.models.exercice import Exercice
from tests.conftest import auth
from tests.test_ag_presences import _ag, _immeuble


def test_supprimer_une_ag_et_tout_ce_qui_en_depend(client, db, copro_a, syndic_a, token_a):
    marie, paul = _immeuble(db, copro_a, syndic_a, [450, 450])
    ag_id = _ag(client, token_a)
    rid = client.post(f"/api/ag/{ag_id}/resolutions", json={"libelle": "Ravalement"}, headers=auth(token_a)).json()["id"]
    client.put(f"/api/ag/{ag_id}/presences/{paul.id}", json={"reponse": "present"}, headers=auth(token_a))
    client.put(f"/api/ag/{ag_id}/correspondance/{marie.id}", json={"recu_le": str(date.today()), "votes": {rid: "pour"}},
               headers=auth(token_a))
    lot = next(l for l in db.get(AG, ag_id).copropriete.lots if l.proprietaire_id == paul.id)
    client.post(f"/api/resolutions/{rid}/votes", json={"lot_id": lot.id, "voix": "contre"}, headers=auth(token_a))
    # AG en sondage de dates, avec une réponse : tout doit partir avec elle.
    r = client.post("/api/ag", json={"mode_date": "sondage", "sondage": {
        "date_limite": (datetime.now() + timedelta(days=10)).isoformat(timespec="minutes"),
        "propositions": [{"date": str(date.today() + timedelta(days=40)),
                          "heure_debut": "18:00", "heure_fin": "19:00"}]}}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    ag_sondage_id = r.json()["id"]
    proposition_id = client.get(f"/api/ag/{ag_sondage_id}/sondage", headers=auth(token_a)) \
        .json()["propositions"][0]["id"]
    assert client.put(f"/api/ag/{ag_sondage_id}/sondage/mes-disponibilites",
                      json={"propositions": [{"proposition_id": proposition_id,
                                              "intervalles": [{"debut": "18:00", "fin": "19:00"}]}]},
                      headers=auth(token_a)).status_code == 200
    r = client.delete(f"/api/ag/{ag_id}", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert client.delete(f"/api/ag/{ag_sondage_id}", headers=auth(token_a)).status_code == 200
    db.expire_all()
    assert db.get(AG, ag_id) is None
    for modele in (AG, Resolution, Vote, AgReponse, VoteCorrespondance, AgSondage,
                   AgSondageProposition, AgSondageDisponibilite):
        assert db.query(modele).count() == 0, modele
    assert db.query(AuditLog).filter(AuditLog.action == "ag_supprimee").count() == 2   # les deux AG
    assert client.get("/api/ag", headers=auth(token_a)).json() == []


def test_approbation_des_comptes_suit_l_ag(client, db, copro_a, syndic_a, token_a):
    marie, = _immeuble(db, copro_a, syndic_a, [1000])
    annee = date.today().year - 1
    ex = client.post("/api/exercices", json={"annee": annee}, headers=auth(token_a)).json()["id"]
    client.put(f"/api/exercices/{ex}", json={"annee": annee, "cloture": True}, headers=auth(token_a))
    jour = date.today() - timedelta(days=2)
    ag_id = client.post("/api/ag", json={"date": str(jour), "statut": "terminee"}, headers=auth(token_a)).json()["id"]
    rid = client.post(f"/api/ag/{ag_id}/resolutions", json={"libelle": "Comptes", "nature": "approbation_comptes",
                                                             "exercice_id": ex}, headers=auth(token_a)).json()["id"]
    lot = next(l for l in db.get(AG, ag_id).copropriete.lots if l.proprietaire_id == marie.id)
    client.post(f"/api/resolutions/{rid}/votes", json={"lot_id": lot.id, "voix": "pour"}, headers=auth(token_a))
    assert client.post(f"/api/resolutions/{rid}/calculer", headers=auth(token_a)).json()["statut"] == "adoptee"
    db.expire_all()
    assert db.get(Exercice, ex).comptes_approuves_le == jour
    # Date corrigée : l'approbation suit.
    nouveau = jour - timedelta(days=1)
    r = client.put(f"/api/ag/{ag_id}", json={"date": str(nouveau), "statut": "terminee", "lieu": "Salle"},
                   headers=auth(token_a))
    assert r.status_code == 200 and r.json()["lieu"] == "Salle"
    db.expire_all()
    assert db.get(Exercice, ex).comptes_approuves_le == nouveau
    # AG supprimée : l'approbation est retirée.
    r = client.delete(f"/api/ag/{ag_id}", headers=auth(token_a))
    assert r.json()["approbations_retirees"] == [annee]
    db.expire_all()
    assert db.get(Exercice, ex).comptes_approuves_le is None


def test_droits(client, db, copro_a, syndic_a, token_a, token_b):
    marie, = _immeuble(db, copro_a, syndic_a, [500])
    ag_id = _ag(client, token_a)
    from app.core.security import create_access_token
    t = create_access_token(marie.id, copro_a.id)
    assert client.delete(f"/api/ag/{ag_id}", headers=auth(t)).status_code == 403
    assert client.delete(f"/api/ag/{ag_id}", headers=auth(token_b)).status_code == 404
    assert client.put(f"/api/ag/{ag_id}", json={"date": "2030-01-01"}, headers=auth(token_b)).status_code == 404


def test_resolution_adoptee_modifiee(client, db, copro_a, syndic_a, token_a):
    """Revue de ChatGPT/Codex sur la 2026.11.055 : une approbation adoptée puis transformée en décision ordinaire
    laissait l'exercice approuvé."""
    marie, = _immeuble(db, copro_a, syndic_a, [1000])
    annee = date.today().year - 1
    ex = client.post("/api/exercices", json={"annee": annee}, headers=auth(token_a)).json()["id"]
    client.put(f"/api/exercices/{ex}", json={"annee": annee, "cloture": True}, headers=auth(token_a))
    ag_id = client.post("/api/ag", json={"date": str(date.today() - timedelta(days=1)), "statut": "terminee"},
                        headers=auth(token_a)).json()["id"]
    corps = {"libelle": "Comptes", "nature": "approbation_comptes", "exercice_id": ex}
    rid = client.post(f"/api/ag/{ag_id}/resolutions", json=corps, headers=auth(token_a)).json()["id"]
    lot = next(l for l in db.get(AG, ag_id).copropriete.lots if l.proprietaire_id == marie.id)
    client.post(f"/api/resolutions/{rid}/votes", json={"lot_id": lot.id, "voix": "pour"}, headers=auth(token_a))
    assert client.post(f"/api/resolutions/{rid}/calculer", headers=auth(token_a)).json()["statut"] == "adoptee"
    # Correction du libellé : le résultat et l'approbation restent.
    r = client.put(f"/api/resolutions/{rid}", json={**corps, "libelle": "Approbation des comptes"}, headers=auth(token_a))
    assert r.json()["statut"] == "adoptee"
    db.expire_all()
    assert db.get(Exercice, ex).comptes_approuves_le is not None
    # Transformée en décision ordinaire : résultat effacé, approbation retirée.
    r = client.put(f"/api/resolutions/{rid}", json={"libelle": "Autre chose", "nature": "autre"}, headers=auth(token_a))
    assert r.status_code == 200 and r.json()["statut"] == "a_voter"
    db.expire_all()
    assert db.get(Exercice, ex).comptes_approuves_le is None
    assert db.query(AuditLog).filter(AuditLog.action == "resolution_modifiee").count() == 1
    # Redevenue approbation et recalculée : l'approbation revient.
    client.put(f"/api/resolutions/{rid}", json=corps, headers=auth(token_a))
    assert client.post(f"/api/resolutions/{rid}/calculer", headers=auth(token_a)).json()["statut"] == "adoptee"
    db.expire_all()
    assert db.get(Exercice, ex).comptes_approuves_le == date.today() - timedelta(days=1)


def test_votes_gardes_ou_effaces(client, db, copro_a, syndic_a, token_a):
    """Revue de ChatGPT/Codex sur la 2026.11.056 : une modification décisive garde les votes saisis (correction d'une
    erreur de saisie, puis recalcul) ; le syndic peut demander de les effacer (choix de Fred, 21/11/2026)."""
    marie, paul = _immeuble(db, copro_a, syndic_a, [450, 450])
    ag_id = _ag(client, token_a, jours=30)
    corps = {"numero": 1, "libelle": "Ravalement", "majorite": "art24"}
    rid = client.post(f"/api/ag/{ag_id}/resolutions", json=corps, headers=auth(token_a)).json()["id"]
    client.put(f"/api/ag/{ag_id}/correspondance/{marie.id}", json={"recu_le": str(date.today()), "votes": {rid: "pour"}},
               headers=auth(token_a))
    lot = next(l for l in db.get(AG, ag_id).copropriete.lots if l.proprietaire_id == paul.id)
    client.post(f"/api/resolutions/{rid}/votes", json={"lot_id": lot.id, "voix": "pour"}, headers=auth(token_a))
    assert client.post(f"/api/resolutions/{rid}/calculer", headers=auth(token_a)).json()["statut"] == "adoptee"
    # Majorité corrigée sans effacer : résultat à recalculer, votes gardés ; le recalcul les utilise.
    r = client.put(f"/api/resolutions/{rid}", json={**corps, "majorite": "art25"}, headers=auth(token_a))
    assert r.status_code == 200 and r.json()["statut"] == "a_voter"
    db.expire_all()
    assert db.query(VoteCorrespondance).filter(VoteCorrespondance.resolution_id == rid).count() == 1
    res = client.post(f"/api/resolutions/{rid}/calculer", headers=auth(token_a)).json()
    assert res["statut"] == "adoptee" and res["resultat"]["pour"] == 900
    # Effacer les votes (même sans autre changement) : séance et correspondance, résultat remis à voter, audit.
    r = client.put(f"/api/resolutions/{rid}?effacer_votes=true", json={**corps, "majorite": "art25"},
                   headers=auth(token_a))
    assert r.status_code == 200 and r.json()["statut"] == "a_voter"
    db.expire_all()
    assert db.query(Vote).filter(Vote.resolution_id == rid, Vote.voix != "null").count() == 0
    assert db.query(VoteCorrespondance).filter(VoteCorrespondance.resolution_id == rid).count() == 0
    log = db.query(AuditLog).filter(AuditLog.action == "resolution_modifiee").order_by(AuditLog.id.desc()).first()
    assert "votes effacés" in log.detail
    assert client.post(f"/api/resolutions/{rid}/calculer", headers=auth(token_a)).json()["resultat"]["pour"] == 0
