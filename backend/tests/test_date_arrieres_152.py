"""Tâche 152 : dates d'émission de l'appel des arriérés (aperçu) validées avant tout exercice."""
from app.models.exercice import Exercice
from tests.conftest import _make_membre, auth
from tests.test_appel_arrieres_146 import URL, _lot, _plan


def test_apercu_date_partielle_ou_hors_bornes_422_avant_recherche_d_exercice(db, client, copro_a,
                                                                             syndic_a, token_a):
    p = _make_membre(db, "laurence@test.fr", copro_a)
    lot = _lot(db, copro_a, "1", p)
    db.commit()
    plan = _plan(client, token_a, [{"lot_id": lot.id, "montant_du": "500"}])

    # Aucun exercice n'existe : le refus doit venir de la date, jamais de « Aucun exercice 2 ».
    assert db.query(Exercice).filter(Exercice.copropriete_id == copro_a.id).count() == 0
    for valeur in ("0002-01-01", "1999-12-31", "2101-01-01", "2027-01", "pas-une-date"):
        r = client.get(f"{URL}/{plan['id']}/arrieres/apercu",
                       params={"date_emission": valeur}, headers=auth(token_a))
        assert r.status_code == 422, (valeur, r.status_code, r.text)
        assert "Date d'émission invalide" in r.json()["detail"], (valeur, r.text)

    r = client.post(f"{URL}/{plan['id']}/arrieres/appeler",
                    json={"date_emission": "0002-01-01"}, headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "Date d'émission invalide" in r.json()["detail"], r.text
