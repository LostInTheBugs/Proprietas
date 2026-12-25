"""E-mails du sondage de dates (tâche 115).

- invitation aux copropriétaires ayant une adresse (plages, durée estimée, date limite, lien vers l'AG) ;
- relance aux seuls copropriétaires sans aucune disponibilité saisie (mention « relance ») ;
- refus 409 quand le sondage est clos ou la date limite passée ;
- rappel automatique au syndic après la date limite, une seule fois, avec le meilleur début calculé ;
- journal d'audit pour chaque envoi ; migration de suivi (upgrade/downgrade/upgrade sur SQLite neuve).
"""
from datetime import date, datetime, timedelta

import pytest

from app.core.security import create_access_token, hash_password
from app.models.ag import AgSondage
from app.models.audit import AuditLog
from app.models.lot import Lot
from app.services.emailer import _date_fr
from app.models.user import User, UserCopro
from app.services import emailer
from app.services.rappels_ag import run_rappels_sondage
from tests.conftest import auth
from tests.test_smtp_instance import FauxSMTP
from tests.test_ag_sondage_dates import JOUR, JOUR_PLUS_2  # dates relatives


class FauxSMTPAvecCorps(FauxSMTP):
    """Le faux SMTP des tests existants, qui garde en plus le sujet et le corps des messages."""

    envois = []

    def send_message(self, msg):
        FauxSMTPAvecCorps.envois.append({
            "host": self.host, "port": self.port, "login": self.login_,
            "de": msg["From"], "a": msg["To"], "sujet": msg["Subject"], "corps": msg.get_content(),
        })


@pytest.fixture()
def smtp(monkeypatch, db, copro_a):
    FauxSMTPAvecCorps.envois = []
    monkeypatch.setattr(emailer.smtplib, "SMTP", FauxSMTPAvecCorps)
    monkeypatch.setattr(emailer.smtplib, "SMTP_SSL", FauxSMTPAvecCorps)
    for champ, valeur in (("smtp_host", "smtp.copro.fr"), ("smtp_port", 587), ("smtp_user", "syndic"),
                          ("smtp_password", "secret-copro"), ("email_expediteur", "syndic@copro.fr"),
                          ("frontend_url", "https://copro.exemple.fr")):
        setattr(copro_a, champ, valeur)
    db.commit()
    return FauxSMTPAvecCorps.envois


def _personne(db, copro, email, prenom, nom):
    u = User(email=email, password_hash=hash_password("test1234"), prenom=prenom, nom=nom,
             role="membre", copropriete_id=copro.id)
    db.add(u)
    db.commit()
    db.refresh(u)
    db.add(UserCopro(user_id=u.id, copropriete_id=copro.id, principale=True))
    db.commit()
    return u


def _immeuble(db, copro):
    """Marie 500 ‰, Paul 300 ‰, Claire 200 ‰ sans adresse e-mail ; le syndic ne possède pas de lot."""
    marie = _personne(db, copro, "marie@exemple.fr", "Marie", "Durand")
    paul = _personne(db, copro, "paul@exemple.fr", "Paul", "Petit")
    claire = _personne(db, copro, "claire@exemple.fr", "Claire", "Martin")
    claire.email = ""
    db.add_all([Lot(copropriete_id=copro.id, numero="1", tantiemes=500, proprietaire_id=marie.id),
                Lot(copropriete_id=copro.id, numero="2", tantiemes=300, proprietaire_id=paul.id),
                Lot(copropriete_id=copro.id, numero="3", tantiemes=200, proprietaire_id=claire.id)])
    db.commit()
    return marie, paul, claire


def _creer(client, token, limite=None, propositions=None, duree=60):
    corps = {
        "type_ag": "annuelle",
        "mode_date": "sondage",
        "sondage": {
            "date_limite": (limite or datetime.now() + timedelta(days=10)).isoformat(timespec="minutes"),
            "duree_minutes": duree,
            "propositions": propositions or [
                {"date": JOUR, "heure_debut": "16:00", "heure_fin": "19:00"}],
        },
    }
    r = client.post("/api/ag", json=corps, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _sondage(client, token, ag_id):
    r = client.get(f"/api/ag/{ag_id}/sondage", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _repondre(client, token, ag_id, proposition_id, intervalles):
    corps = {"propositions": [{"proposition_id": proposition_id,
                               "intervalles": [{"debut": d, "fin": f} for d, f in intervalles]}]}
    return client.put(f"/api/ag/{ag_id}/sondage/mes-disponibilites", json=corps, headers=auth(token))


def _apercu(client, token, ag_id):
    r = client.get(f"/api/ag/{ag_id}/sondage/emails", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ invitation
def test_invitation_aux_coproprietaires_avec_adresse(client, db, copro_a, syndic_a, token_a, smtp):
    marie, paul, claire = _immeuble(db, copro_a)
    ag = _creer(client, token_a, propositions=[
        {"date": JOUR, "heure_debut": "16:00", "heure_fin": "19:00"},
        {"date": JOUR_PLUS_2, "heure_debut": "17:00", "heure_fin": "20:00"},
    ])

    avant = _apercu(client, token_a, ag["id"])
    assert avant["destinataires"] == 2
    assert avant["sans_email"] == ["Claire Martin"]
    assert avant["relance_cibles"] == 2
    assert avant["dernier_envoi"] is None and avant["derniere_relance"] is None

    r = client.post(f"/api/ag/{ag['id']}/sondage/inviter", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json() == {"envoyes": 2, "sans_email": 1, "erreurs": []}
    assert sorted(e["a"] for e in smtp) == ["marie@exemple.fr", "paul@exemple.fr"]

    invitation = next(e for e in smtp if e["a"] == "marie@exemple.fr")
    assert invitation["sujet"] == "Sondage de dates — Résidence A : vos disponibilités"
    corps = invitation["corps"]
    assert "Plages proposées :" in corps
    assert f"  • {_date_fr(date.fromisoformat(JOUR))}, 16:00–19:00" in corps
    assert f"  • {_date_fr(date.fromisoformat(JOUR_PLUS_2))}, 17:00–20:00" in corps
    assert "Durée estimée de l'assemblée : 60 minutes." in corps
    assert "Date limite pour répondre :" in corps
    assert f"https://copro.exemple.fr/ag/{ag['id']}/date" in corps
    assert "Relance" not in corps
    print("\n===== E-MAIL D'INVITATION (généré par le test) =====\n" + corps + "\n===== FIN =====\n")

    db.expire_all()
    assert db.query(AuditLog).filter(AuditLog.action == "sondage_invitation_envoyee").count() == 2
    apres = _apercu(client, token_a, ag["id"])
    assert apres["dernier_envoi"] is not None and apres["derniere_relance"] is None


# ------------------------------------------------------------------ relance
def test_relance_limitee_aux_non_repondants(client, db, copro_a, syndic_a, token_a, smtp):
    marie, paul, claire = _immeuble(db, copro_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    assert _repondre(client, create_access_token(marie.id, copro_a.id), ag["id"], pid,
                     [("16:00", "17:00")]).status_code == 200
    assert client.post(f"/api/ag/{ag['id']}/sondage/inviter", headers=auth(token_a)).status_code == 200
    smtp.clear()

    avant = _apercu(client, token_a, ag["id"])
    assert avant["relance_cibles"] == 1                     # Paul ; Claire n'a pas d'adresse
    assert avant["dernier_envoi"] is not None

    r = client.post(f"/api/ag/{ag['id']}/sondage/relancer", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["envoyes"] == 1 and r.json()["sans_email"] == 1
    assert [e["a"] for e in smtp] == ["paul@exemple.fr"]
    assert smtp[0]["sujet"].startswith("Relance — Sondage de dates")
    assert "Relance : nous n'avons pas encore reçu vos disponibilités pour ce sondage." in smtp[0]["corps"]

    db.expire_all()
    assert db.query(AuditLog).filter(AuditLog.action == "sondage_relance_envoyee").count() == 1
    apres = _apercu(client, token_a, ag["id"])
    assert apres["derniere_relance"] is not None


# ------------------------------------------------------------------ 409
def test_409_sondage_clos_ou_date_limite_passee(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a)
    passe = _creer(client, token_a)
    s = db.query(AgSondage).filter(AgSondage.ag_id == passe["id"]).one()
    s.date_limite = datetime.now() - timedelta(minutes=1)
    db.commit()
    for action in ("inviter", "relancer"):
        r = client.post(f"/api/ag/{passe['id']}/sondage/{action}", headers=auth(token_a))
        assert r.status_code == 409, r.text
        assert "date limite" in r.json()["detail"]
    assert smtp == []

    clos = _creer(client, token_a)
    pid = _sondage(client, token_a, clos["id"])["propositions"][0]["id"]
    assert client.post(f"/api/ag/{clos['id']}/sondage/valider",
                       json={"proposition_id": pid, "debut": f"{JOUR}T16:00:00"},
                       headers=auth(token_a)).status_code == 200
    for action in ("inviter", "relancer"):
        r = client.post(f"/api/ag/{clos['id']}/sondage/{action}", headers=auth(token_a))
        assert r.status_code == 409, r.text
        assert "clos" in r.json()["detail"]
    assert smtp == []


# ------------------------------------------------------------------ rappel automatique au syndic
def test_rappel_au_syndic_une_seule_fois_apres_la_date_limite(client, db, copro_a, syndic_a, token_a, smtp):
    marie, _, _ = _immeuble(db, copro_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    assert _repondre(client, create_access_token(marie.id, copro_a.id), ag["id"], pid,
                     [("17:30", "19:00")]).status_code == 200

    # Rien avant la date limite.
    assert run_rappels_sondage(db)["envoyes"] == 0
    db.expire_all()
    limite = db.query(AgSondage).filter(AgSondage.ag_id == ag["id"]).one().date_limite
    assert run_rappels_sondage(db, maintenant=limite - timedelta(minutes=1))["envoyes"] == 0
    assert smtp == []

    stats = run_rappels_sondage(db, maintenant=limite + timedelta(minutes=1))
    assert stats["envoyes"] == 1 and stats["erreurs"] == []
    assert len(smtp) == 1 and smtp[0]["a"] == "syndic.a@test.fr"
    assert smtp[0]["sujet"] == "Rappel — Sondage de dates : choisissez le début — Résidence A"
    corps = smtp[0]["corps"]
    assert "La date limite du sondage de dates de la copropriété « Résidence A » est passée" in corps
    assert f"Meilleur début calculé : {_date_fr(date.fromisoformat(JOUR))} à 17:30–18:30 " \
           "(1 personne(s) disponible(s), 500 ‰)." in corps
    assert f"https://copro.exemple.fr/ag/{ag['id']}/date" in corps
    print("\n===== E-MAIL AU SYNDIC (généré par le test) =====\n" + corps + "\n===== FIN =====\n")

    # Une seule fois par sondage, même bien après la date limite.
    assert run_rappels_sondage(db, maintenant=limite + timedelta(days=3))["envoyes"] == 0
    assert len(smtp) == 1
    db.expire_all()
    assert db.query(AuditLog).filter(AuditLog.action == "sondage_rappel_syndic_envoye").count() == 1


def test_pas_de_rappel_au_syndic_si_le_sondage_est_clos(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    assert client.post(f"/api/ag/{ag['id']}/sondage/valider",
                       json={"proposition_id": pid, "debut": f"{JOUR}T16:00:00"},
                       headers=auth(token_a)).status_code == 200
    assert run_rappels_sondage(db, maintenant=datetime.now() + timedelta(days=30))["envoyes"] == 0
    assert smtp == []


# ------------------------------------------------------------------ droits
def test_coproprietaire_refuse_403(client, db, copro_a, syndic_a, token_a, smtp):
    marie, _, _ = _immeuble(db, copro_a)
    ag = _creer(client, token_a)
    t_marie = create_access_token(marie.id, copro_a.id)
    assert client.get(f"/api/ag/{ag['id']}/sondage/emails", headers=auth(t_marie)).status_code == 403
    for action in ("inviter", "relancer"):
        assert client.post(f"/api/ag/{ag['id']}/sondage/{action}", headers=auth(t_marie)).status_code == 403
    assert smtp == []


# ------------------------------------------------------------------ migration
def test_migration_colonnes_de_suivi_upgrade_downgrade_upgrade(tmp_path):
    from alembic import command
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, inspect

    from app import demarrage

    url = f"sqlite:///{tmp_path / 'migration-115.db'}"
    cfg = demarrage.config_alembic(url)
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    colonnes = {"invitation_envoyee_le", "relance_envoyee_le", "rappel_syndic_envoye_le"}

    command.upgrade(cfg, "head")
    presentes = {c["name"] for c in inspect(create_engine(url)).get_columns("ag_sondages")}
    assert colonnes <= presentes

    command.downgrade(cfg, "c113e4f5a6b7")
    presentes = {c["name"] for c in inspect(create_engine(url)).get_columns("ag_sondages")}
    assert not (colonnes & presentes)

    command.upgrade(cfg, "head")
    presentes = {c["name"] for c in inspect(create_engine(url)).get_columns("ag_sondages")}
    assert colonnes <= presentes
