"""Repousser la date limite d'un sondage de dates, puis relancer (demande de Fred, 07/12/2026).

Sur copro-9republique, la date limite du sondage est passée sans aucune réponse ni relance : l'invitation et la
relance étaient refusées (409) et rien ne permettait de rouvrir les réponses.

- Le syndic repousse la date limite d'un sondage ouvert, même après qu'elle est passée.
- La nouvelle date est dans le futur et précède le début de la dernière plage proposée (sinon personne ne
  pourrait plus répondre à temps) : 422 sinon. Sondage clos : 409. Copropriétaire : 403.
- Les réponses, l'invitation et la relance repartent jusqu'à la nouvelle date ; le rappel automatique au syndic
  repart aussi (il sera renvoyé à la nouvelle date limite).
- Journal d'audit : ancienne et nouvelle date.
"""
from datetime import date, datetime, timedelta

from app.core.security import create_access_token
from app.models.ag import AgSondage
from app.models.audit import AuditLog
from app.services import emailer
from app.services.rappels_ag import run_rappels_sondage
from tests.conftest import auth
from tests.test_ag_sondage_emails import _creer, _immeuble, _repondre, _sondage, smtp  # noqa: F401 (fixture)
from tests.test_ag_sondage_dates import JOUR, JOUR_PLUS_2  # dates relatives


def _expirer(db, ag_id):
    s = db.query(AgSondage).filter(AgSondage.ag_id == ag_id).one()
    s.date_limite = datetime.now() - timedelta(hours=1)
    s.rappel_syndic_envoye_le = datetime.now()
    db.commit()
    return s


def _repousser(client, token, ag_id, quand):
    return client.put(f"/api/ag/{ag_id}/sondage/date-limite",
                      json={"date_limite": quand.isoformat(timespec="minutes")}, headers=auth(token))


def test_repousser_puis_relancer(client, db, copro_a, syndic_a, token_a, smtp):
    marie, paul, _ = _immeuble(db, copro_a)
    ag = _creer(client, token_a)
    _expirer(db, ag["id"])
    assert client.post(f"/api/ag/{ag['id']}/sondage/relancer", headers=auth(token_a)).status_code == 409

    nouvelle = (datetime.now() + timedelta(days=3)).replace(second=0, microsecond=0)
    r = _repousser(client, token_a, ag["id"], nouvelle)
    assert r.status_code == 200, r.text
    assert r.json()["date_limite"].startswith(nouvelle.isoformat(timespec="minutes"))

    r = client.post(f"/api/ag/{ag['id']}/sondage/relancer", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert sorted(e["a"] for e in smtp) == ["marie@exemple.fr", "paul@exemple.fr"]
    assert emailer._date_heure_fr(nouvelle) in smtp[0]["corps"]   # l'e-mail porte la nouvelle date limite

    # Les réponses sont de nouveau acceptées.
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    assert _repondre(client, create_access_token(marie.id, copro_a.id), ag["id"], pid,
                     [("16:00", "17:00")]).status_code == 200


def test_rappel_au_syndic_repart(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a)
    ag = _creer(client, token_a)
    _expirer(db, ag["id"])
    nouvelle = datetime.now() + timedelta(days=2)
    assert _repousser(client, token_a, ag["id"], nouvelle).status_code == 200
    db.expire_all()
    s = db.query(AgSondage).filter(AgSondage.ag_id == ag["id"]).one()
    assert s.rappel_syndic_envoye_le is None
    assert run_rappels_sondage(db, maintenant=datetime.now())["envoyes"] == 0
    assert run_rappels_sondage(db, maintenant=s.date_limite + timedelta(minutes=1))["envoyes"] == 1


def test_dates_refusees(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a)
    ag = _creer(client, token_a)            # plage du 12/01/2027, 16:00–19:00
    r = _repousser(client, token_a, ag["id"], datetime.now() - timedelta(minutes=5))
    assert r.status_code == 422 and "futur" in r.json()["detail"]
    r = _repousser(client, token_a, ag["id"], datetime.fromisoformat(f"{JOUR}T16:00:00"))
    assert r.status_code == 422 and f"{date.fromisoformat(JOUR).strftime('%d/%m/%Y')} 16:00" in r.json()["detail"]
    assert _repousser(client, token_a, ag["id"], datetime.fromisoformat(f"{JOUR}T15:59:00")).status_code == 200


def test_sondage_clos_409_et_coproprietaire_403(client, db, copro_a, syndic_a, token_a, smtp):
    marie, _, _ = _immeuble(db, copro_a)
    ag = _creer(client, token_a)
    r = _repousser(client, create_access_token(marie.id, copro_a.id), ag["id"], datetime.now() + timedelta(days=1))
    assert r.status_code == 403
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    assert client.post(f"/api/ag/{ag['id']}/sondage/valider",
                       json={"proposition_id": pid, "debut": f"{JOUR}T16:00:00"},
                       headers=auth(token_a)).status_code == 200
    r = _repousser(client, token_a, ag["id"], datetime.now() + timedelta(days=1))
    assert r.status_code == 409 and "clos" in r.json()["detail"]


def test_journal_d_audit(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a)
    ag = _creer(client, token_a)
    s = _expirer(db, ag["id"])
    avant = s.date_limite
    nouvelle = (datetime.now() + timedelta(days=3)).replace(second=0, microsecond=0)
    assert _repousser(client, token_a, ag["id"], nouvelle).status_code == 200
    db.expire_all()
    log = db.query(AuditLog).filter(AuditLog.action == "sondage_date_limite_modifiee").one()
    assert f"{avant:%d/%m/%Y %H:%M}" in log.detail and f"{nouvelle:%d/%m/%Y %H:%M}" in log.detail
