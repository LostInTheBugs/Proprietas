"""Retenir une heure libre dans une plage, ou fixer la date hors du sondage (tâche 125).

Fred obtient parfois l'accord des copropriétaires en direct alors qu'ils n'ont pas répondu sur la
plateforme : le syndic doit pouvoir retenir une heure à la minute dans une plage, ou une date
quelconque hors des plages.

- « Autre début » : heure à la minute dans la plage, durée estimée comprise (422 sinon) ; même effet
  que valider (date et heure fixées, sondage clos, AG en « projet »).
- « Fixer la date sans le sondage » : date et heure quelconques dans le futur (422 sinon), sondage
  clos, `debut_retenu` enregistré et mention « hors sondage » (affichage et journal d'audit).
- Les deux : syndic seulement (403), 409 si le sondage est déjà clos, possibles avant comme après la
  date limite et sans aucune réponse ; la convocation fonctionne ensuite.
"""
from datetime import datetime, timedelta

from app.core.security import create_access_token
from app.models.ag import AgSondage
from app.models.audit import AuditLog
from tests.conftest import auth
from tests.test_ag_sondage_dates import _creer, _immeuble, _repondre, _sondage, envois  # noqa: F401 (fixture)


def _autre(client, token, ag_id, proposition_id, debut):
    return client.post(f"/api/ag/{ag_id}/sondage/autre-debut",
                       json={"proposition_id": proposition_id, "debut": debut}, headers=auth(token))


def _hors(client, token, ag_id, debut):
    return client.post(f"/api/ag/{ag_id}/sondage/hors-sondage", json={"debut": debut}, headers=auth(token))


def _expirer(db, ag_id):
    s = db.query(AgSondage).filter(AgSondage.ag_id == ag_id).one()
    s.date_limite = datetime.now() - timedelta(hours=1)
    db.commit()
    return s


def test_autre_debut_dans_la_plage_sans_aucune_reponse(client, db, copro_a, syndic_a, token_a, envois):
    """17:30 dans 16:00–19:00 : refusé comme début candidat, accepté comme début libre."""
    _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)                       # plage 16:00–19:00, durée estimée 60 min
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    assert client.post(f"/api/ag/{ag['id']}/sondage/valider",
                       json={"proposition_id": pid, "debut": "2027-01-12T17:30:00"},
                       headers=auth(token_a)).status_code == 422

    r = _autre(client, token_a, ag["id"], pid, "2027-01-12T17:30:00")
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["date"], out["heure"]) == ("2027-01-12", "17:30")
    assert out["statut"] == "projet"                   # le syndic convoque ensuite
    assert out["sondage"]["statut"] == "clos"
    assert out["sondage"]["debut_retenu"].startswith("2027-01-12T17:30")
    assert out["sondage"]["hors_sondage"] is False
    db.expire_all()
    row = db.query(AgSondage).filter(AgSondage.ag_id == ag["id"]).one()
    assert row.debut_retenu == datetime(2027, 1, 12, 17, 30)
    assert row.hors_sondage is False and row.valide_le is not None
    assert db.query(AuditLog).filter(AuditLog.action == "ag_sondage_debut_libre_retenu").count() == 1

    # La convocation fonctionne ensuite.
    r = client.post(f"/api/ag/{ag['id']}/invitations", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert envois


def test_autre_debut_qui_depasse_la_plage_422(client, db, copro_a, syndic_a, token_a):
    _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    # 18:30 + 60 min = 19:30, au-delà de 19:00 ; 15:59 précède la plage.
    for debut in ("2027-01-12T18:30:00", "2027-01-12T15:59:00"):
        r = _autre(client, token_a, ag["id"], pid, debut)
        assert r.status_code == 422, r.text
        assert "tenir dans la plage" in r.json()["detail"]
    s = _sondage(client, token_a, ag["id"])
    assert s["statut"] == "ouvert" and s["debut_retenu"] is None


def test_autre_debut_apres_la_date_limite_et_avec_une_reponse(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    t_marie = create_access_token(marie.id, copro_a.id)
    assert _repondre(client, t_marie, ag["id"], {pid: [("17:30", "19:00")]}).status_code == 200
    _expirer(db, ag["id"])
    # 17:45 n'est ni le début de la plage ni celui d'un intervalle : c'est justement le cas de Fred.
    r = _autre(client, token_a, ag["id"], pid, "2027-01-12T17:45:00")
    assert r.status_code == 200, r.text
    assert (r.json()["date"], r.json()["heure"]) == ("2027-01-12", "17:45")


def test_date_hors_sondage_acceptee_et_sondage_clos(client, db, copro_a, syndic_a, token_a, envois):
    _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    r = _hors(client, token_a, ag["id"], "2027-03-05T18:45:00")   # hors des plages proposées
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["date"], out["heure"]) == ("2027-03-05", "18:45")
    assert out["statut"] == "projet"
    assert out["sondage"]["statut"] == "clos"
    assert out["sondage"]["debut_retenu"].startswith("2027-03-05T18:45")
    assert out["sondage"]["hors_sondage"] is True
    db.expire_all()
    log = db.query(AuditLog).filter(AuditLog.action == "ag_sondage_date_hors_sondage").one()
    assert "date fixée hors sondage" in log.detail and "05/03/2027" in log.detail and "18:45" in log.detail

    # Le sondage clos porte la marque, et la convocation fonctionne ensuite.
    s = _sondage(client, token_a, ag["id"])
    assert s["statut"] == "clos" and s["hors_sondage"] is True
    r = client.post(f"/api/ag/{ag['id']}/invitations", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert envois


def test_date_hors_sondage_passee_422(client, db, copro_a, syndic_a, token_a):
    _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    passe = (datetime.now() - timedelta(days=1)).replace(second=0, microsecond=0)
    r = _hors(client, token_a, ag["id"], passe.isoformat(timespec="minutes"))
    assert r.status_code == 422, r.text
    assert "futur" in r.json()["detail"]
    s = _sondage(client, token_a, ag["id"])
    assert s["statut"] == "ouvert" and s["debut_retenu"] is None


def test_coproprietaire_403(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    t_marie = create_access_token(marie.id, copro_a.id)
    assert _autre(client, t_marie, ag["id"], pid, "2027-01-12T17:30:00").status_code == 403
    assert _hors(client, t_marie, ag["id"], "2027-03-05T18:45:00").status_code == 403
    assert _sondage(client, token_a, ag["id"])["statut"] == "ouvert"


def test_sondage_clos_409(client, db, copro_a, syndic_a, token_a):
    _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    assert client.post(f"/api/ag/{ag['id']}/sondage/valider",
                       json={"proposition_id": pid, "debut": "2027-01-12T16:00:00"},
                       headers=auth(token_a)).status_code == 200
    r = _autre(client, token_a, ag["id"], pid, "2027-01-12T17:30:00")
    assert r.status_code == 409 and "déjà clos" in r.json()["detail"]
    r = _hors(client, token_a, ag["id"], "2027-03-05T18:45:00")
    assert r.status_code == 409 and "déjà clos" in r.json()["detail"]


def test_heure_a_la_seconde_422(client, db, copro_a, syndic_a, token_a):
    _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    r = _autre(client, token_a, ag["id"], pid, "2027-01-12T17:30:30")
    assert r.status_code == 422 and "à la minute" in r.json()["detail"]
