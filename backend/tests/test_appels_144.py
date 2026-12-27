"""Appels de fonds : suppression, modification et régénération (tâche 144).

- suppression autorisée et refusée (paiement, mouvement, reprise, régularisation, exercice clos ou
  approuvé), audit `appel_supprime` ;
- modification tant qu'aucun paiement n'est imputé et que l'exercice n'est ni clôturé ni approuvé :
  nouvelle répartition par la même règle que la création, fonds de travaux proportionnel au centime,
  ajustement manuel validé seulement si la somme des parts égale le total (422 sinon), audit
  `appel_modifie` avec l'avant et l'après ;
- régénération des appels de provisions depuis le budget, aperçu sans écriture, refus dès qu'un
  paiement existe ;
- isolation entre copropriétés (404) et syndic seul (403).
"""
from datetime import date
from decimal import Decimal as D

from app.core.security import create_access_token
from app.models.appel import AppelFonds
from app.models.audit import AuditLog
from app.models.cle import CleLot, CleRepartition
from app.models.exercice import Exercice
from app.models.reprise import EtatReprise
from tests.conftest import _make_membre, auth


def _lot(client, token, numero="1", tantiemes=500):
    r = client.post("/api/lots", json={"numero": numero, "tantiemes": tantiemes}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _exercice(client, token, annee=2027, **champs):
    r = client.post("/api/exercices", json={"annee": annee, **champs}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _budget(client, token, ex_id, montant=1000.0, libelle="Charges"):
    r = client.post(f"/api/exercices/{ex_id}/budget", json={"libelle": libelle, "montant": montant},
                    headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _appel(client, token, ex_id, montant=1000.0, **champs):
    corps = {"libelle": "Appel Q1", "date_emission": "2027-01-05", "montant_total": montant, **champs}
    r = client.post(f"/api/exercices/{ex_id}/appels", json=corps, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _mouvement(client, token, ex_id, appel_id, type_="encaissement", montant=100.0):
    r = client.post(f"/api/exercices/{ex_id}/mouvements", json={
        "date": "2027-01-15", "libelle": "Virement", "type": type_, "categorie": "charges",
        "montant": montant, "appel_id": appel_id}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- suppression
def test_suppression_autorisee_et_audit(client, db, copro_a, token_a):
    _lot(client, token_a)
    ex = _exercice(client, token_a)
    appel = _appel(client, token_a, ex["id"])
    r = client.delete(f"/api/appels/{appel['id']}", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert client.get(f"/api/exercices/{ex['id']}/appels", headers=auth(token_a)).json() == []
    db.expire_all()
    journal = db.query(AuditLog).filter(AuditLog.action == "appel_supprime").all()
    assert len(journal) == 1
    assert "Appel Q1" in journal[0].detail and "1000,00" in journal[0].detail


def test_suppression_refusee_appel_paye(client, db, copro_a, token_a):
    _lot(client, token_a)
    ex = _exercice(client, token_a)
    appel = _appel(client, token_a, ex["id"])
    _mouvement(client, token_a, ex["id"], appel["id"], type_="encaissement")
    r = client.delete(f"/api/appels/{appel['id']}", headers=auth(token_a))
    assert r.status_code == 422
    assert "1 encaissement(s)" in r.json()["detail"]
    assert [a["id"] for a in client.get(f"/api/exercices/{ex['id']}/appels", headers=auth(token_a)).json()] == [appel["id"]]


def test_suppression_refusee_mouvement_rattache(client, db, copro_a, token_a):
    _lot(client, token_a)
    ex = _exercice(client, token_a)
    appel = _appel(client, token_a, ex["id"])
    _mouvement(client, token_a, ex["id"], appel["id"], type_="depense")
    r = client.delete(f"/api/appels/{appel['id']}", headers=auth(token_a))
    assert r.status_code == 422
    assert "1 mouvement(s)" in r.json()["detail"]
    assert [a["id"] for a in client.get(f"/api/exercices/{ex['id']}/appels", headers=auth(token_a)).json()] == [appel["id"]]


def test_suppression_refusee_reprise(client, db, copro_a, token_a):
    _lot(client, token_a)
    ex = _exercice(client, token_a)
    appel = _appel(client, token_a, ex["id"])
    etat = EtatReprise(copropriete_id=copro_a.id, date=date(2026, 12, 31))
    db.add(etat)
    db.flush()
    a = db.get(AppelFonds, appel["id"])
    a.reprise_etat_id = etat.id
    db.commit()
    r = client.delete(f"/api/appels/{appel['id']}", headers=auth(token_a))
    assert r.status_code == 422
    assert "reprise" in r.json()["detail"]


def test_suppression_refusee_regularisation(client, db, copro_a, token_a):
    _lot(client, token_a)
    ex = _exercice(client, token_a)
    autre = _exercice(client, token_a, annee=2026)
    appel = _appel(client, token_a, ex["id"])
    a = db.get(AppelFonds, appel["id"])
    a.regularisation_de_id = autre["id"]
    db.commit()
    r = client.delete(f"/api/appels/{appel['id']}", headers=auth(token_a))
    assert r.status_code == 422
    assert "régularisation" in r.json()["detail"]


def test_suppression_refusee_exercice_clos(client, db, copro_a, token_a):
    _lot(client, token_a)
    ex = _exercice(client, token_a)
    appel = _appel(client, token_a, ex["id"])
    r = client.put(f"/api/exercices/{ex['id']}", json={"annee": 2027, "cloture": True}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    r = client.delete(f"/api/appels/{appel['id']}", headers=auth(token_a))
    assert r.status_code == 422
    assert "clôturé" in r.json()["detail"]


def test_suppression_refusee_comptes_approuves(client, db, copro_a, token_a):
    _lot(client, token_a)
    ex = _exercice(client, token_a, annee=2025)
    appel = _appel(client, token_a, ex["id"], date_emission="2025-01-05")
    r = client.put(f"/api/exercices/{ex['id']}", json={
        "annee": 2025, "cloture": True, "comptes_approuves_le": "2026-06-15"}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    r = client.delete(f"/api/appels/{appel['id']}", headers=auth(token_a))
    assert r.status_code == 422
    assert "approuvés" in r.json()["detail"]


# ---------------------------------------------------------------- modification
def test_modification_repartition_exacte_et_fonds_travaux(client, db, copro_a, token_a):
    _lot(client, token_a, "1", 500)
    _lot(client, token_a, "2", 300)
    _lot(client, token_a, "3", 200)
    ex = _exercice(client, token_a, fonds_travaux_montant=50)
    _budget(client, token_a, ex["id"], 1000.0)
    appel = _appel(client, token_a, ex["id"], montant=1000.0, inclut_fonds_travaux=True)
    assert appel["fonds_travaux_montant"] == 50.0

    r = client.put(f"/api/appels/{appel['id']}", json={
        "libelle": "Appel révisé", "date_emission": "2027-02-10", "date_echeance": "2027-03-01",
        "montant_total": 1333.33}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["libelle"] == "Appel révisé"
    assert (d["date_emission"], d["date_echeance"]) == ("2027-02-10", "2027-03-01")
    assert d["montant_total"] == 1333.33
    # 50 × 1333,33 / 1000 = 66,6665 -> 66,67 au centime près.
    assert d["fonds_travaux_montant"] == 66.67 and d["inclut_fonds_travaux"] is True
    assert sum(D(str(p["montant_charges"])) for p in d["parts"]) == D("1333.33")
    assert sum(D(str(p["montant_fonds_travaux"])) for p in d["parts"]) == D("66.67")
    # Répartition charges aux tantièmes (500/300/200) : plus fort reste, somme exacte.
    par_lot = {p["lot_numero"]: D(str(p["montant_charges"])) for p in d["parts"]}
    assert par_lot["1"] + par_lot["2"] + par_lot["3"] == D("1333.33")
    ft_par_lot = {p["lot_numero"]: D(str(p["montant_fonds_travaux"])) for p in d["parts"]}
    assert sum(ft_par_lot.values()) == D("66.67")
    db.expire_all()
    journal = db.query(AuditLog).filter(AuditLog.action == "appel_modifie").all()
    assert len(journal) == 1
    assert "1000,00" in journal[0].detail and "1333,33" in journal[0].detail and "→" in journal[0].detail
    assert "Appel Q1" in journal[0].detail and "Appel révisé" in journal[0].detail


def test_modification_appel_sur_une_cle(client, db, copro_a, token_a):
    l1 = _lot(client, token_a, "1", 500)
    _lot(client, token_a, "2", 500)
    cle = CleRepartition(copropriete_id=copro_a.id, nom="Escalier A")
    db.add(cle)
    db.flush()
    db.add(CleLot(cle_id=cle.id, lot_id=l1["id"], tantiemes=1000))
    db.commit()
    ex = _exercice(client, token_a)
    appel = _appel(client, token_a, ex["id"], montant=100.0, cle_id=cle.id)
    r = client.put(f"/api/appels/{appel['id']}", json={
        "libelle": "Travaux escalier", "date_emission": "2027-01-05", "montant_total": 200.0},
        headers=auth(token_a))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["montant_total"] == 200.0
    assert len(d["parts"]) == 1 and d["parts"][0]["lot_id"] == l1["id"]
    assert d["parts"][0]["montant_charges"] == 200.0


def test_modification_ajustement_manuel_valide_et_invalide(client, db, copro_a, token_a):
    l1 = _lot(client, token_a, "1", 500)
    l2 = _lot(client, token_a, "2", 500)
    ex = _exercice(client, token_a, fonds_travaux_montant=50)
    _budget(client, token_a, ex["id"], 1000.0)
    appel = _appel(client, token_a, ex["id"], montant=1000.0, inclut_fonds_travaux=True)

    # Valide : 400 + 600 = 1000, fonds 20 + 30 = 50.
    r = client.put(f"/api/appels/{appel['id']}", json={
        "libelle": "Ajusté", "date_emission": "2027-01-05", "montant_total": 1000.0,
        "parts": [
            {"lot_id": l1["id"], "montant_charges": 400.0, "montant_fonds_travaux": 20.0},
            {"lot_id": l2["id"], "montant_charges": 600.0, "montant_fonds_travaux": 30.0},
        ]}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    parts = {p["lot_id"]: p for p in r.json()["parts"]}
    assert parts[l1["id"]]["montant_charges"] == 400.0
    assert parts[l2["id"]]["montant_charges"] == 600.0
    assert parts[l1["id"]]["montant_fonds_travaux"] == 20.0
    assert parts[l2["id"]]["montant_fonds_travaux"] == 30.0

    # Invalide : somme des charges 900 ≠ 1000.
    r = client.put(f"/api/appels/{appel['id']}", json={
        "libelle": "Ajusté", "date_emission": "2027-01-05", "montant_total": 1000.0,
        "parts": [
            {"lot_id": l1["id"], "montant_charges": 400.0, "montant_fonds_travaux": 20.0},
            {"lot_id": l2["id"], "montant_charges": 500.0, "montant_fonds_travaux": 30.0},
        ]}, headers=auth(token_a))
    assert r.status_code == 422
    assert "somme des parts" in r.json()["detail"] and "1000,00" in r.json()["detail"]

    # Invalide : fonds de travaux 40 ≠ 50 attendu.
    r = client.put(f"/api/appels/{appel['id']}", json={
        "libelle": "Ajusté", "date_emission": "2027-01-05", "montant_total": 1000.0,
        "parts": [
            {"lot_id": l1["id"], "montant_charges": 400.0, "montant_fonds_travaux": 20.0},
            {"lot_id": l2["id"], "montant_charges": 600.0, "montant_fonds_travaux": 20.0},
        ]}, headers=auth(token_a))
    assert r.status_code == 422
    assert "fonds de travaux" in r.json()["detail"]
    # L'appel n'a pas été modifié par les refus.
    assert [a["libelle"] for a in client.get(f"/api/exercices/{ex['id']}/appels", headers=auth(token_a)).json()] == ["Ajusté"]


def test_modification_refusee_si_paye(client, db, copro_a, token_a):
    _lot(client, token_a)
    ex = _exercice(client, token_a)
    appel = _appel(client, token_a, ex["id"])
    _mouvement(client, token_a, ex["id"], appel["id"], type_="encaissement")
    r = client.put(f"/api/appels/{appel['id']}", json={
        "libelle": "X", "date_emission": "2027-01-05", "montant_total": 1200.0}, headers=auth(token_a))
    assert r.status_code == 422
    assert "encaissement(s)" in r.json()["detail"]


def test_modification_refusee_exercice_clos_ou_approuve(client, db, copro_a, token_a):
    _lot(client, token_a)
    ex = _exercice(client, token_a, annee=2025)
    appel = _appel(client, token_a, ex["id"], date_emission="2025-01-05")
    assert client.put(f"/api/exercices/{ex['id']}", json={"annee": 2025, "cloture": True},
                      headers=auth(token_a)).status_code == 200
    r = client.put(f"/api/appels/{appel['id']}", json={
        "libelle": "X", "date_emission": "2025-01-05", "montant_total": 1200.0}, headers=auth(token_a))
    assert r.status_code == 422 and "clôturé" in r.json()["detail"]
    assert client.put(f"/api/exercices/{ex['id']}", json={
        "annee": 2025, "cloture": True, "comptes_approuves_le": "2026-06-15"},
        headers=auth(token_a)).status_code == 200
    r = client.put(f"/api/appels/{appel['id']}", json={
        "libelle": "X", "date_emission": "2025-01-05", "montant_total": 1200.0}, headers=auth(token_a))
    assert r.status_code == 422 and "approuvés" in r.json()["detail"]


# ---------------------------------------------------------------- régénération
def test_regeneration_apercu_execution_et_refus_paiement(client, db, copro_a, token_a):
    _lot(client, token_a, "1", 600)
    _lot(client, token_a, "2", 400)
    ex = _exercice(client, token_a, fonds_travaux_montant=110)
    budget = _budget(client, token_a, ex["id"], 2200.0, "Budget voté")

    # Aperçu : montants calculés sans créer d'appel (cas de Fred : budget 2 200 €, résolution 6).
    r = client.get(f"/api/exercices/{ex['id']}/appels/regeneration/apercu?nb_appels=4", headers=auth(token_a))
    assert r.status_code == 200, r.text
    ap = r.json()
    assert len(ap["appels"]) == 4
    assert sum(a["montant_total"] for a in ap["appels"]) == 2200.0
    assert sum(a["fonds_travaux_montant"] for a in ap["appels"]) == 110.0
    assert ap["total"] == 2200.0 and ap["fonds_travaux_total"] == 110.0
    assert client.get(f"/api/exercices/{ex['id']}/appels", headers=auth(token_a)).json() == []

    # Régénération : 4 appels créés depuis le budget.
    r = client.post(f"/api/exercices/{ex['id']}/appels/regenerer", json={"nb_appels": 4}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    anciens = r.json()
    assert len(anciens) == 4
    assert sum(a["montant_total"] for a in anciens) == 2200.0
    assert sum(a["fonds_travaux_montant"] for a in anciens) == 110.0
    anciens_libelles = {a["libelle"] for a in anciens}

    # Le budget est corrigé (2 400 € et cotisation 120 €), puis on régénère en 2 appels.
    assert client.put(f"/api/budget/{budget['id']}", json={"libelle": "Budget voté", "montant": 2400.0},
                      headers=auth(token_a)).status_code == 200
    assert client.put(f"/api/exercices/{ex['id']}", json={
        "annee": 2027, "cloture": False, "comptes_approuves_le": None,
        "fonds_travaux_montant": 120}, headers=auth(token_a)).status_code == 200
    r = client.post(f"/api/exercices/{ex['id']}/appels/regenerer", json={"nb_appels": 2}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    nouveaux = r.json()
    assert len(nouveaux) == 2
    assert sum(a["montant_total"] for a in nouveaux) == 2400.0
    assert sum(a["fonds_travaux_montant"] for a in nouveaux) == 120.0
    assert {a["libelle"] for a in nouveaux} == {"Provisions 2027 — S1 (1/2)", "Provisions 2027 — S2 (2/2)"}
    assert not (anciens_libelles & {a["libelle"] for a in nouveaux})
    db.expire_all()
    assert db.query(AppelFonds).filter(AppelFonds.exercice_id == ex["id"]).count() == 2
    db.expire_all()
    assert db.query(AuditLog).filter(AuditLog.action == "appel_supprime",
                                     AuditLog.detail.like("%régénération%")).count() == 4
    assert db.query(AuditLog).filter(AuditLog.action == "appels_provisions_regeneres").count() == 2

    # Un paiement sur un appel : aperçu et régénération refusés en 422, appels intacts.
    _mouvement(client, token_a, ex["id"], nouveaux[0]["id"], type_="encaissement")
    r = client.get(f"/api/exercices/{ex['id']}/appels/regeneration/apercu?nb_appels=2", headers=auth(token_a))
    assert r.status_code == 422 and "encaissement(s)" in r.json()["detail"]
    r = client.post(f"/api/exercices/{ex['id']}/appels/regenerer", json={"nb_appels": 2}, headers=auth(token_a))
    assert r.status_code == 422 and "encaissement(s)" in r.json()["detail"]
    restants = client.get(f"/api/exercices/{ex['id']}/appels", headers=auth(token_a)).json()
    assert {a["id"] for a in restants} == {a["id"] for a in nouveaux}


def test_regeneration_refusee_si_appel_travaux_ou_mouvement(client, db, copro_a, token_a):
    _lot(client, token_a)
    ex = _exercice(client, token_a)
    _budget(client, token_a, ex["id"], 1000.0)
    appel = _appel(client, token_a, ex["id"], montant=500.0, nature="travaux")
    r = client.post(f"/api/exercices/{ex['id']}/appels/regenerer", json={"nb_appels": 2}, headers=auth(token_a))
    assert r.status_code == 422 and "provisions" in r.json()["detail"]
    db.expire_all()
    assert db.query(AppelFonds).filter(AppelFonds.id == appel["id"]).first() is not None


# ---------------------------------------------------------------- isolation et rôle
def test_isolation_et_syndic_seul(client, db, copro_a, copro_b, token_a, token_b):
    _lot(client, token_a)
    ex = _exercice(client, token_a)
    _budget(client, token_a, ex["id"], 1000.0)
    appel = _appel(client, token_a, ex["id"])
    corps = {"libelle": "X", "date_emission": "2027-01-05", "montant_total": 1000.0}

    # Autre copropriété : 404 avec le message exact.
    r = client.put(f"/api/appels/{appel['id']}", json=corps, headers=auth(token_b))
    assert r.status_code == 404 and r.json()["detail"] == "Appel introuvable"
    r = client.delete(f"/api/appels/{appel['id']}", headers=auth(token_b))
    assert r.status_code == 404 and r.json()["detail"] == "Appel introuvable"
    r = client.get(f"/api/exercices/{ex['id']}/appels/regeneration/apercu", headers=auth(token_b))
    assert r.status_code == 404 and r.json()["detail"] == "Exercice introuvable"
    r = client.post(f"/api/exercices/{ex['id']}/appels/regenerer", json={"nb_appels": 2}, headers=auth(token_b))
    assert r.status_code == 404 and r.json()["detail"] == "Exercice introuvable"

    # Copropriétaire : syndic seul, 403.
    membre = _make_membre(db, "membre.144@test.fr", copro_a)
    tok = create_access_token(membre.id, copro_a.id)
    assert client.put(f"/api/appels/{appel['id']}", json=corps, headers=auth(tok)).status_code == 403
    assert client.delete(f"/api/appels/{appel['id']}", headers=auth(tok)).status_code == 403
    assert client.get(f"/api/exercices/{ex['id']}/appels/regeneration/apercu", headers=auth(tok)).status_code == 403
    assert client.post(f"/api/exercices/{ex['id']}/appels/regenerer", json={"nb_appels": 2},
                       headers=auth(tok)).status_code == 403
    # L'appel est intact.
    assert [a["id"] for a in client.get(f"/api/exercices/{ex['id']}/appels", headers=auth(token_a)).json()] == [appel["id"]]
