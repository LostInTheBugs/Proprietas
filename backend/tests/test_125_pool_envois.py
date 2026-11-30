"""Pool de connexions et envois d'e-mails en série (issue #125).

Reproduction sur le vrai code : pool volontairement petit (2 + 3, attente 2 s) et SMTP
simulé lent. Avant correctif, cinq envois simultanés immobilisent les cinq places : la
sixième requête, comme une requête courte pendant les envois, échoue en 500 après
`pool_timeout`. Après correctif, les envois ne tiennent aucune connexion : la requête
courte passe immédiatement et `checkedout` reste à 0 pendant les envois.

Base SQLite fichier (aucun PostgreSQL sur cette machine) : le mécanisme testé est celui de
`QueuePool`, identique. Les routes appelées sont celles de production.
"""
import threading
import time
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models.ag import AG
from app.models.copropriete import Copropriete
from app.models.invitation import Invitation
from app.models.lot import Lot
from app.models.user import User, UserCopro
from app.services import emailer

DUREE_ENVOI = 4.0


class FauxSMTPLent:
    """SMTP simulé : chaque envoi dure DUREE_ENVOI et note les connexions sorties du pool."""
    envois = []
    checkedout = []
    moteur = None
    duree = DUREE_ENVOI
    barriere = None

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def ehlo(self):
        pass

    def starttls(self):
        pass

    def login(self, user, password):
        pass

    def send_message(self, msg):
        if FauxSMTPLent.barriere is not None:
            FauxSMTPLent.barriere.wait(timeout=10)   # tous les envois en cours en même temps
        FauxSMTPLent.envois.append(msg["To"])
        FauxSMTPLent.checkedout.append(FauxSMTPLent.moteur.pool.checkedout())
        time.sleep(FauxSMTPLent.duree)


@pytest.fixture()
def sable(tmp_path, monkeypatch):
    """Base fichier + pool 2/3/2 s + un syndic, un copropriétaire, une AG datée."""
    moteur = create_engine(f"sqlite:///{tmp_path / 'pool-125.sqlite'}",
                           connect_args={"check_same_thread": False, "timeout": 30},
                           pool_size=2, max_overflow=3, pool_timeout=2)

    @event.listens_for(moteur, "connect")
    def _journal(conn, _):
        conn.execute("PRAGMA journal_mode=WAL")

    Base.metadata.create_all(moteur)
    Fabrique = sessionmaker(bind=moteur, autocommit=False, autoflush=False)

    def override_get_db():
        db = Fabrique()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    import app.main as main_module
    ancien_sessionlocal = main_module.SessionLocal
    main_module.SessionLocal = Fabrique

    db = Fabrique()
    copro = Copropriete(nom="Résidence Pool", smtp_host="smtp.test", smtp_port=587,
                        smtp_user="syndic", email_expediteur="syndic@test.fr")
    db.add(copro)
    db.commit()
    syndic = User(email="syndic.pool@test.fr", password_hash=hash_password("test1234"),
                  nom="Syndic Pool", role="syndic", copropriete_id=copro.id)
    proprio = User(email="proprio@test.fr", password_hash=hash_password("test1234"),
                   nom="Proprio", prenom="Paul", role="membre", copropriete_id=copro.id)
    db.add_all([syndic, proprio])
    db.commit()
    db.add_all([UserCopro(user_id=syndic.id, copropriete_id=copro.id, principale=True),
                UserCopro(user_id=proprio.id, copropriete_id=copro.id, principale=True),
                Lot(copropriete_id=copro.id, numero="1", tantiemes=1000, proprietaire_id=proprio.id)])
    ag = AG(copropriete_id=copro.id, date=date(2026, 12, 15), heure="18:30", type_ag="annuelle",
            lieu="Salle")
    db.add(ag)
    db.commit()
    ag_id = ag.id
    jeton = create_access_token(syndic.id, copro.id)
    db.close()

    FauxSMTPLent.envois, FauxSMTPLent.checkedout = [], []
    FauxSMTPLent.moteur, FauxSMTPLent.barriere = moteur, None
    monkeypatch.setattr(emailer.smtplib, "SMTP", FauxSMTPLent)
    monkeypatch.setattr(emailer.smtplib, "SMTP_SSL", FauxSMTPLent)

    yield SimpleNamespace(client=TestClient(app, raise_server_exceptions=False), ag_id=ag_id,
                          token=jeton, moteur=moteur, Fabrique=Fabrique)

    app.dependency_overrides.clear()
    main_module.SessionLocal = ancien_sessionlocal
    moteur.dispose()


def _entetes(token):
    return {"Authorization": f"Bearer {token}"}


def test_six_envois_simultanes_tous_acceptes(sable):
    """Six envois de convocations en même temps : aucune requête ne doit échouer faute de connexion."""
    statuts = {}

    def envoyer(i):
        r = sable.client.post(f"/api/ag/{sable.ag_id}/invitations", headers=_entetes(sable.token))
        statuts[i] = r.status_code

    debut = time.monotonic()
    threads = [threading.Thread(target=envoyer, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    duree = time.monotonic() - debut

    assert sorted(statuts.values()) == [200] * 6, f"statuts : {statuts}"
    assert duree < 3 * DUREE_ENVOI, f"durée : {duree:.1f}s"
    assert len(FauxSMTPLent.envois) == 6

    db = sable.Fabrique()
    try:
        assert db.query(func.count(Invitation.id)).scalar() == 6
        assert db.get(AG, sable.ag_id).convocation_envoyee is True
    finally:
        db.close()


def test_requete_courte_pendant_cinq_envois_lents(sable):
    """Pendant cinq envois lents, une requête courte passe et aucune connexion n'est tenue."""
    FauxSMTPLent.barriere = threading.Barrier(5)
    statuts = []
    court = TestClient(app, raise_server_exceptions=False)

    def envoyer(_):
        r = sable.client.post(f"/api/ag/{sable.ag_id}/invitations", headers=_entetes(sable.token))
        statuts.append(r.status_code)

    threads = [threading.Thread(target=envoyer, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    time.sleep(0.5)                      # les cinq envois sont entrés dans le SMTP simulé
    debut = time.monotonic()
    r = court.get("/api/ag", headers=_entetes(sable.token))
    attente = time.monotonic() - debut
    for t in threads:
        t.join()

    assert r.status_code == 200, f"{r.status_code} : {r.text[:200]}"
    assert attente < 1.5, f"requête courte bloquée {attente:.1f}s"
    assert statuts == [200] * 5, f"statuts : {statuts}"
    assert len(FauxSMTPLent.envois) == 5
    assert FauxSMTPLent.checkedout and max(FauxSMTPLent.checkedout) == 0, \
        f"connexions sorties pendant les envois : {FauxSMTPLent.checkedout}"
