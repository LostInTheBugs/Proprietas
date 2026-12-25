"""Relance automatique du sondage de dates, 48 h avant la date limite (demande de Fred, 07/12/2026).

Sur copro-9republique, la date limite est passée sans réponse ni relance. Désormais :
- 48 h avant la date limite, les copropriétaires (avec adresse) sans aucune disponibilité saisie reçoivent la
  relance, sans intervention du syndic ;
- une seule fois par date limite (`ag_sondages.relance_auto_envoyee_le`) ; repousser la date limite la réarme ;
- pas de relance automatique si l'invitation n'est jamais partie, si elle est partie il y a moins de 24 h, ou si
  le syndic a relancé lui-même dans les 24 dernières heures ; rien pour un sondage clos ou dont la date est passée ;
- journal d'audit « sondage_relance_auto_envoyee », date de dernière relance mise à jour.
"""
from datetime import datetime, timedelta

from app.models.ag import AgSondage
from app.models.audit import AuditLog
from app.services.rappels_ag import run_relances_sondage
from tests.conftest import auth
from tests.test_ag_sondage_emails import _creer, _immeuble, _sondage, smtp  # noqa: F401 (fixture)
from tests.test_ag_sondage_dates import JOUR, JOUR_PLUS_2  # dates relatives


def _preparer(client, db, token, limite_dans=timedelta(hours=40), invite_il_y_a=timedelta(days=5)):
    """Sondage dont la date limite tombe dans `limite_dans`, invitation envoyée il y a `invite_il_y_a`."""
    ag = _creer(client, token)
    s = db.query(AgSondage).filter(AgSondage.ag_id == ag["id"]).one()
    s.date_limite = (datetime.now() + limite_dans).replace(microsecond=0)
    s.invitation_envoyee_le = datetime.now() - invite_il_y_a if invite_il_y_a is not None else None
    db.commit()
    return ag, s


def test_relance_48h_avant_une_seule_fois(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a)
    ag, s = _preparer(client, db, token_a, limite_dans=timedelta(days=5))
    limite = s.date_limite
    # Trop tôt : rien.
    assert run_relances_sondage(db, maintenant=limite - timedelta(hours=49))["envoyes"] == 0
    stats = run_relances_sondage(db, maintenant=limite - timedelta(hours=47))
    assert stats["envoyes"] == 2 and stats["erreurs"] == []
    assert sorted(e["a"] for e in smtp) == ["marie@exemple.fr", "paul@exemple.fr"]
    assert smtp[0]["sujet"].startswith("Relance — Sondage de dates")
    # Une seule fois.
    assert run_relances_sondage(db, maintenant=limite - timedelta(hours=10))["envoyes"] == 0
    db.expire_all()
    s = db.query(AgSondage).filter(AgSondage.ag_id == ag["id"]).one()
    assert s.relance_auto_envoyee_le is not None and s.relance_envoyee_le is not None
    assert db.query(AuditLog).filter(AuditLog.action == "sondage_relance_auto_envoyee").count() == 2


def test_repousser_la_date_rearme_la_relance(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a)
    ag, s = _preparer(client, db, token_a)
    assert run_relances_sondage(db)["envoyes"] == 2
    nouvelle = datetime.now() + timedelta(days=4)
    r = client.put(f"/api/ag/{ag['id']}/sondage/date-limite",
                   json={"date_limite": nouvelle.isoformat(timespec="minutes")}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.query(AgSondage).filter(AgSondage.ag_id == ag["id"]).one().relance_auto_envoyee_le is None
    assert run_relances_sondage(db, maintenant=nouvelle - timedelta(hours=30))["envoyes"] == 2


def test_conditions_sans_relance(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a)
    _preparer(client, db, token_a, invite_il_y_a=None)                       # jamais invité
    _preparer(client, db, token_a, invite_il_y_a=timedelta(hours=3))         # invité il y a 3 h
    _, manuel = _preparer(client, db, token_a)                               # relancé à la main il y a 2 h
    manuel.relance_envoyee_le = datetime.now() - timedelta(hours=2)
    _preparer(client, db, token_a, limite_dans=-timedelta(hours=1))          # date limite passée
    ag_clos, _ = _preparer(client, db, token_a)                              # sondage clos
    db.commit()
    pid = _sondage(client, token_a, ag_clos["id"])["propositions"][0]["id"]
    assert client.post(f"/api/ag/{ag_clos['id']}/sondage/valider",
                       json={"proposition_id": pid, "debut": f"{JOUR}T16:00:00"},
                       headers=auth(token_a)).status_code == 200
    assert run_relances_sondage(db)["envoyes"] == 0
    assert smtp == []


def test_tout_le_monde_a_repondu(client, db, copro_a, syndic_a, token_a, smtp):
    """Personne à relancer : rien n'est envoyé, et le sondage n'est plus examiné ensuite."""
    from app.core.security import create_access_token
    from tests.test_ag_sondage_emails import _repondre
    marie, paul, _ = _immeuble(db, copro_a)
    ag, _ = _preparer(client, db, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    for p in (marie, paul):
        assert _repondre(client, create_access_token(p.id, copro_a.id), ag["id"], pid,
                         [("16:00", "17:00")]).status_code == 200
    assert run_relances_sondage(db)["envoyes"] == 0
    db.expire_all()
    assert db.query(AgSondage).filter(AgSondage.ag_id == ag["id"]).one().relance_auto_envoyee_le is not None
