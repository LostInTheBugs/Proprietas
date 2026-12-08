"""Invitation d'accès à la plateforme (demande de Fred, 08/12/2026).

Quand le syndic crée un compte, il ne choisit plus forcément de mot de passe : il invite la personne par e-mail
ou par courrier (PDF avec QR code). Le lien personnel ouvre une page où l'invité choisit son mot de passe.

- Sans mot de passe à la création, le compte ne peut pas se connecter tant qu'il n'est pas activé.
- Jeton aléatoire, stocké haché ; valable 30 jours (délai d'un courrier) ; une seule activation : le premier lien
  utilisé désactive les autres.
- E-mail : explications, lien, date d'expiration ; PDF : la même lettre, adresse postale, QR code du lien.
- Le syndic invite (ou réinvite) depuis la liste des comptes ; jamais un compte de sa copropriété déjà connecté.
- Pages publiques : lire l'invitation (prénom, copropriété), activer (mot de passe de 8 caractères au moins).
"""
from datetime import datetime, timedelta

import pytest

from app.models.audit import AuditLog
from app.models.invitation_acces import InvitationAcces
from app.models.user import User
from tests.conftest import auth
from tests.test_ag_sondage_emails import smtp  # noqa: F401 (fixture)


def _creer(client, token, **extra):
    corps = {"email": "lea@exemple.fr", "nom": "Martin", "prenom": "Léa", "adresse": "3 rue Haute, 57330 Hettange"}
    r = client.post("/api/auth/users", json={**corps, **extra}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _jeton_du_mail(corps: str) -> str:
    ligne = next(l for l in corps.splitlines() if "/activation/" in l)
    return ligne.strip().rsplit("/activation/", 1)[1]


def test_compte_sans_mot_de_passe_ne_se_connecte_pas(client, db, copro_a, syndic_a, token_a):
    u = _creer(client, token_a)
    assert u["jamais_connecte"] is True
    r = client.post("/api/auth/login", json={"email": "lea@exemple.fr", "password": ""})
    assert r.status_code in (400, 401, 422)


def test_invitation_par_email_puis_activation(client, db, copro_a, syndic_a, token_a, smtp):
    u = _creer(client, token_a)
    r = client.post(f"/api/auth/users/{u['id']}/invitation", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["envoye"] is True
    assert len(smtp) == 1 and smtp[0]["a"] == "lea@exemple.fr"
    assert "Résidence A" in smtp[0]["sujet"]
    corps = smtp[0]["corps"]
    assert "Bonjour Léa" in corps and "https://copro.exemple.fr/activation/" in corps
    jeton = _jeton_du_mail(corps)

    db.expire_all()
    inv = db.query(InvitationAcces).one()
    assert inv.jeton_hash != jeton and len(inv.jeton_hash) == 64          # stocké haché
    assert (inv.expire_le - inv.cree_le).days == 30

    info = client.get(f"/api/auth/activation/{jeton}")
    assert info.status_code == 200 and info.json()["prenom"] == "Léa" and info.json()["copropriete"] == "Résidence A"
    assert client.post("/api/auth/activation", json={"jeton": jeton, "mot_de_passe": "court"}).status_code == 422
    r = client.post("/api/auth/activation", json={"jeton": jeton, "mot_de_passe": "unBonMotDePasse"})
    assert r.status_code == 200, r.text
    assert client.post("/api/auth/login", json={"email": "lea@exemple.fr", "password": "unBonMotDePasse"}).status_code == 200
    # Une seule fois.
    assert client.post("/api/auth/activation", json={"jeton": jeton, "mot_de_passe": "unAutreMotDePasse"}).status_code == 410
    assert client.get(f"/api/auth/activation/{jeton}").status_code == 410
    assert db.query(AuditLog).filter(AuditLog.action == "acces_active").count() == 1


def test_pdf_avec_qr_code(client, db, copro_a, syndic_a, token_a):
    u = _creer(client, token_a)
    r = client.get(f"/api/auth/users/{u['id']}/invitation.pdf", headers=auth(token_a))
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    db.expire_all()
    assert db.query(InvitationAcces).filter(InvitationAcces.canal == "courrier").count() == 1


def test_le_premier_lien_utilise_desactive_les_autres(client, db, copro_a, syndic_a, token_a, smtp):
    u = _creer(client, token_a)
    client.post(f"/api/auth/users/{u['id']}/invitation", headers=auth(token_a))
    client.post(f"/api/auth/users/{u['id']}/invitation", headers=auth(token_a))
    j1, j2 = _jeton_du_mail(smtp[0]["corps"]), _jeton_du_mail(smtp[1]["corps"])
    assert client.post("/api/auth/activation", json={"jeton": j2, "mot_de_passe": "unBonMotDePasse"}).status_code == 200
    assert client.post("/api/auth/activation", json={"jeton": j1, "mot_de_passe": "unAutreMotDePasse"}).status_code == 410


def test_lien_expire(client, db, copro_a, syndic_a, token_a, smtp):
    u = _creer(client, token_a)
    client.post(f"/api/auth/users/{u['id']}/invitation", headers=auth(token_a))
    jeton = _jeton_du_mail(smtp[0]["corps"])
    inv = db.query(InvitationAcces).one()
    inv.expire_le = datetime.now() - timedelta(minutes=1)
    db.commit()
    r = client.post("/api/auth/activation", json={"jeton": jeton, "mot_de_passe": "unBonMotDePasse"})
    assert r.status_code == 410 and "expiré" in r.json()["detail"]


def test_jeton_inconnu(client):
    assert client.get("/api/auth/activation/nimportequoi").status_code == 404


@pytest.mark.parametrize("cas", ["deja_connecte", "autre_copro", "coproprietaire"])
def test_refus(client, db, copro_a, copro_b, syndic_a, syndic_b, token_a, token_b, cas):
    u = _creer(client, token_a)
    if cas == "deja_connecte":
        db.get(User, u["id"]).last_login_at = datetime.now()
        db.commit()
        assert client.post(f"/api/auth/users/{u['id']}/invitation", headers=auth(token_a)).status_code == 409
    elif cas == "autre_copro":
        assert client.post(f"/api/auth/users/{u['id']}/invitation", headers=auth(token_b)).status_code == 404
    else:
        from app.core.security import create_access_token
        tok = create_access_token(u["id"], copro_a.id)
        assert client.get(f"/api/auth/users/{u['id']}/invitation.pdf", headers=auth(tok)).status_code == 403


def test_mot_de_passe_initial_toujours_possible(client, db, copro_a, syndic_a, token_a):
    _creer(client, token_a, password="test12345")
    assert client.post("/api/auth/login", json={"email": "lea@exemple.fr", "password": "test12345"}).status_code == 200
