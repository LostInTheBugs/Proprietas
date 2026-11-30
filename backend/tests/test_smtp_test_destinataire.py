"""E-mail de test SMTP : destinataire choisi, jamais l'adresse expéditeur (issue #124).

Comportement voulu :
- par défaut, le test part vers l'adresse de l'utilisateur connecté (le syndic qui clique) ;
- le champ « Envoyer le test à » permet de choisir une autre adresse (espaces ignorés) ;
- adresse invalide → 422 avec un message explicite, aucun envoi ;
- compte sans adresse et champ vide → 422 explicite, aucun envoi ;
- droits inchangés : un copropriétaire (membre) reste refusé (403).

L'adresse expéditeur peut être fictive (noreply@copro.tld) : elle ne sert PLUS de destinataire.
"""
import pytest

from app.core.security import create_access_token
from app.services import emailer
from tests.conftest import _make_membre, auth
from tests.test_smtp_instance import FauxSMTP


@pytest.fixture()
def smtp(monkeypatch):
    FauxSMTP.envois = []
    monkeypatch.setattr(emailer.smtplib, "SMTP", FauxSMTP)
    monkeypatch.setattr(emailer.smtplib, "SMTP_SSL", FauxSMTP)
    return FauxSMTP.envois


def _copro_smtp(db, copro, expediteur="noreply@copro.tld"):
    """Une copropriété avec son propre serveur et un expéditeur fictif (le cas de l'issue)."""
    copro.smtp_host = "smtp.copro.fr"
    copro.smtp_port = 587
    copro.smtp_user = "syndic"
    copro.smtp_password = "secret-copro"
    copro.email_expediteur = expediteur
    db.commit()


def test_destinataire_par_defaut_utilisateur_connecte(client, db, copro_a, syndic_a, token_a, smtp):
    _copro_smtp(db, copro_a)
    r = client.post("/api/smtp/test", json={}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert [e["a"] for e in smtp] == ["syndic.a@test.fr"]
    assert "syndic.a@test.fr" in r.json()["detail"]


def test_adresse_choisie_respectee(client, db, copro_a, token_a, smtp):
    _copro_smtp(db, copro_a)
    r = client.post("/api/smtp/test", json={"destinataire": "  verif@autre.fr  "},
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert [e["a"] for e in smtp] == ["verif@autre.fr"]
    assert "verif@autre.fr" in r.json()["detail"]
    # L'expéditeur reste celui de la configuration : il n'est jamais le destinataire.
    assert smtp[0]["de"] == "noreply@copro.tld"


def test_champ_vide_retombe_sur_l_adresse_du_compte(client, db, copro_a, token_a, smtp):
    _copro_smtp(db, copro_a)
    r = client.post("/api/smtp/test", json={"destinataire": ""}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert [e["a"] for e in smtp] == ["syndic.a@test.fr"]


def test_adresse_invalide_422(client, db, copro_a, token_a, smtp):
    _copro_smtp(db, copro_a)
    r = client.post("/api/smtp/test", json={"destinataire": "pas-une-adresse"},
                    headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "invalide" in r.json()["detail"]
    assert smtp == []


def test_compte_sans_adresse_et_champ_vide_422(client, db, copro_a, syndic_a, token_a, smtp):
    _copro_smtp(db, copro_a)
    syndic_a.email = ""
    db.commit()
    r = client.post("/api/smtp/test", json={}, headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "Envoyer le test à" in r.json()["detail"]
    assert smtp == []


def test_compte_sans_adresse_peut_choisir_une_adresse(client, db, copro_a, syndic_a, token_a, smtp):
    _copro_smtp(db, copro_a)
    syndic_a.email = ""
    db.commit()
    r = client.post("/api/smtp/test", json={"destinataire": "verif@autre.fr"},
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert [e["a"] for e in smtp] == ["verif@autre.fr"]


def test_droits_inchanges(client, db, copro_a, token_a, smtp):
    _copro_smtp(db, copro_a)
    membre = _make_membre(db, "membre.smtp@test.fr", copro_a)
    token = create_access_token(membre.id, copro_a.id)
    r = client.post("/api/smtp/test", json={"destinataire": "membre.smtp@test.fr"},
                    headers=auth(token))
    assert r.status_code == 403, r.text
    assert smtp == []
    assert client.post("/api/smtp/test", json={}, headers=auth(token_a)).status_code == 200
    assert len(smtp) == 1
