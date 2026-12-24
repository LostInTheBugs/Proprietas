"""Suppression d'un appel de fonds (DELETE /api/appels/{id})."""
from tests.conftest import auth


def _appel(client, token_a):
    r = client.post("/api/lots", json={"numero": "1", "tantiemes": 1000}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    r = client.post("/api/exercices", json={"annee": 2026}, headers=auth(token_a))
    ex = r.json()
    r = client.post(f"/api/exercices/{ex['id']}/appels", json={
        "libelle": "Appel Q1", "date_emission": "2026-01-05", "montant_total": 1000.0,
    }, headers=auth(token_a))
    assert r.status_code == 200, r.text
    return ex, r.json()


def test_suppression_appel_sans_mouvement(client, token_a):
    ex, appel = _appel(client, token_a)
    r = client.delete(f"/api/appels/{appel['id']}", headers=auth(token_a))
    assert r.status_code == 200, r.text
    r = client.get(f"/api/exercices/{ex['id']}/appels", headers=auth(token_a))
    assert r.json() == []


def test_suppression_appel_refusee_si_mouvement_rattache(client, token_a):
    ex, appel = _appel(client, token_a)
    r = client.post(f"/api/exercices/{ex['id']}/mouvements", json={
        "date": "2026-01-15", "libelle": "Virement", "type": "encaissement", "categorie": "charges",
        "montant": 1000.0, "lot_id": appel["parts"][0]["lot_id"], "appel_id": appel["id"],
    }, headers=auth(token_a))
    assert r.status_code == 200, r.text

    r = client.delete(f"/api/appels/{appel['id']}", headers=auth(token_a))
    assert r.status_code == 422
    assert "1 encaissement(s)" in r.json()["detail"]
    # L'appel est toujours là.
    r = client.get(f"/api/exercices/{ex['id']}/appels", headers=auth(token_a))
    assert [a["id"] for a in r.json()] == [appel["id"]]
