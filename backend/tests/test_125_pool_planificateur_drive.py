"""Pool de connexions : planificateur, transferts du drive et export ZIP (issue #125, PR 2).

Reproduction sur le vrai code : pool volontairement petit (2 + 3, attente 2 s) et I/O
réseau simulées lentes. Un tick de relances (rappel de sondage), un transfert de fichier
vers le drive et un export ZIP lisent chacun des données puis attendent longtemps un
service distant. Avant correctif, la session ouverte pour le travail tient une connexion
pendant toute l'attente ; après correctif, chaque unité de travail a sa session courte,
rendue pendant l'I/O, et `checkedout` reste à 0.

Base SQLite fichier (aucun PostgreSQL sur cette machine) : le mécanisme testé est celui de
`QueuePool`, identique. Les routes appelées sont celles de production.
"""
import io
import threading
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import app.core.scheduler as scheduler
from app.core.database import Base, get_db
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models.ag import AG, AgSondage
from app.models.copropriete import Copropriete
from app.models.document import Document
from app.models.lot import Lot
from app.models.user import User, UserCopro
from app.services import drive_fichiers, emailer
from app.services import sauvegarde as svc

DUREE_IO = 1.2


class FauxSMTPLent:
    """SMTP simulé : l'envoi dure DUREE_IO et note les connexions sorties du pool."""

    evenement = None
    checkedout = []
    moteur = None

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
        FauxSMTPLent.checkedout.append(FauxSMTPLent.moteur.pool.checkedout())
        FauxSMTPLent.envois.append(msg["To"])
        if FauxSMTPLent.evenement is not None:
            FauxSMTPLent.evenement.set()
        time.sleep(DUREE_IO)


class StockageLent:
    """Stockage de documents simulé : chaque lecture/écriture dure DUREE_IO."""

    def __init__(self, moteur, contenu=b"x" * 4096):
        self.moteur = moteur
        self.contenu = contenu
        self.fichiers = {}
        self.sorties = []
        self.evenement = threading.Event()

    def _attendre(self):
        self.sorties.append(self.moteur.pool.checkedout())
        self.evenement.set()
        time.sleep(DUREE_IO)

    def existe(self, nom):
        return nom == "doc1.pdf" or nom in self.fichiers

    def lire_par_blocs(self, nom):
        self._attendre()
        yield self.contenu

    def enregistrer(self, nom, flux):
        self._attendre()
        self.fichiers[nom] = flux.read()

    def taille(self, nom):
        return len(self.fichiers.get(nom, b""))

    def supprimer(self, nom):
        self.fichiers.pop(nom, None)

    def nom_libre(self, dossier, nom):
        return f"{dossier}/{nom}"


@pytest.fixture()
def sable(tmp_path, monkeypatch):
    """Base fichier + pool 2/3/2 s + un syndic, un copropriétaire, une AG, un sondage, un document."""
    moteur = create_engine(f"sqlite:///{tmp_path / 'pool-125b.sqlite'}",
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
    anciens = (main_module.SessionLocal, scheduler.SessionLocal)
    main_module.SessionLocal = Fabrique
    scheduler.SessionLocal = Fabrique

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
            lieu="Salle", rappel_jours=0)
    db.add(ag)
    db.commit()
    db.add(AgSondage(ag_id=ag.id, date_limite=datetime.now() - timedelta(hours=1), statut="ouvert",
                     duree_minutes=60))
    db.add(Document(copropriete_id=copro.id, libelle="Facture EDF", fichier="doc1.pdf",
                    emplacement="", categorie="facture", date_ajout=date.today(),
                    taille=4096, empreinte="a" * 64))
    db.commit()
    jeton = create_access_token(syndic.id, copro.id)
    db.close()

    FauxSMTPLent.envois, FauxSMTPLent.checkedout = [], []
    FauxSMTPLent.moteur, FauxSMTPLent.evenement = moteur, None
    monkeypatch.setattr(emailer.smtplib, "SMTP", FauxSMTPLent)
    monkeypatch.setattr(emailer.smtplib, "SMTP_SSL", FauxSMTPLent)

    yield SimpleNamespace(client=TestClient(app, raise_server_exceptions=False), token=jeton,
                          moteur=moteur, Fabrique=Fabrique)

    app.dependency_overrides.clear()
    main_module.SessionLocal, scheduler.SessionLocal = anciens
    moteur.dispose()


def _entetes(token):
    return {"Authorization": f"Bearer {token}"}


def _requete_courte(sable):
    debut = time.monotonic()
    r = sable.client.get("/api/ag", headers=_entetes(sable.token))
    attente = time.monotonic() - debut
    assert r.status_code == 200, f"{r.status_code} : {r.text[:200]}"
    assert attente < 1.0, f"requête courte bloquée {attente:.1f}s"
    return attente


def test_tick_relances_smtp_lent_ne_tient_aucune_connexion(sable):
    """Le tick des relances envoie un e-mail lent : aucune connexion ne doit rester sortie du pool."""
    FauxSMTPLent.evenement = threading.Event()
    erreurs = {}

    def tick():
        try:
            scheduler._tick_relances()
        except Exception as e:  # noqa: BLE001 — l'erreur est relevée par l'assertion
            erreurs["e"] = e

    t = threading.Thread(target=tick)
    t.start()
    assert FauxSMTPLent.evenement.wait(10), "aucun envoi SMTP n'a eu lieu"
    sorties = FauxSMTPLent.moteur.pool.checkedout()
    _requete_courte(sable)
    t.join(20)

    assert "e" not in erreurs, f"tick en échec : {erreurs['e']!r}"
    assert not t.is_alive()
    assert sorties == 0, f"connexions sorties du pool pendant le SMTP : {sorties}"
    assert len(FauxSMTPLent.envois) >= 1


def test_transfert_drive_lent_ne_tient_aucune_connexion(sable):
    """Un déplacement de fichier vers le drive (copie et envoi lents) ne tient aucune connexion."""
    source = StockageLent(sable.moteur)
    destination = StockageLent(sable.moteur)
    erreurs = {}

    def transferer():
        db = sable.Fabrique()
        try:
            copro = db.get(Copropriete, 1)
            drive_fichiers.deplacer_vers_drive(db, copro, source, destination)
        except Exception as e:  # noqa: BLE001
            erreurs["e"] = e
        finally:
            db.close()

    t = threading.Thread(target=transferer)
    t.start()
    assert source.evenement.wait(10), "la copie n'a pas commencé"
    _requete_courte(sable)
    t.join(20)

    assert "e" not in erreurs, f"transfert en échec : {erreurs['e']!r}"
    assert not t.is_alive()
    assert source.sorties and destination.sorties
    assert max(source.sorties + destination.sorties) == 0, \
        f"connexions sorties pendant le transfert : {source.sorties + destination.sorties}"

    db = sable.Fabrique()
    try:
        doc = db.query(Document).one()
        assert doc.emplacement == "drive"
        assert doc.taille == 4096
    finally:
        db.close()


def test_export_zip_stockage_lent_ne_tient_aucune_connexion(sable):
    """Un export ZIP qui lit un stockage lent ne tient aucune connexion pendant la lecture."""
    stockage = StockageLent(sable.moteur)
    sortie = io.BytesIO()
    erreurs = {}

    def exporter():
        db = sable.Fabrique()
        try:
            copro = db.get(Copropriete, 1)
            svc.exporter(db, copro, stockage, sortie, mot_de_passe="motdepasse123",
                         donnees_personnelles=True, fichiers=True)
        except Exception as e:  # noqa: BLE001
            erreurs["e"] = e
        finally:
            db.close()

    t = threading.Thread(target=exporter)
    t.start()
    assert stockage.evenement.wait(10), "la lecture du stockage n'a pas commencé"
    _requete_courte(sable)
    t.join(30)

    assert "e" not in erreurs, f"export en échec : {erreurs['e']!r}"
    assert not t.is_alive()
    assert stockage.sorties
    assert max(stockage.sorties) == 0, f"connexions sorties pendant la lecture : {stockage.sorties}"
    assert sortie.getbuffer().nbytes > 0
