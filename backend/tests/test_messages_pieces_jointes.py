"""Pièces jointes des messages groupés (demande de Fred, 23/12/2026).

- Un fichier téléversé et un document pris dans Documents partent dans le MÊME e-mail, joint à
  chaque destinataire (multipart, type MIME deviné, nom accentué encodé en RFC 2231) ;
- limites contrôlées par le serveur, refus 422 en français : 10 Mo au total, 10 pièces,
  extensions d'exécutables et de scripts refusées ;
- un document d'une autre copropriété est refusé (404 « Document introuvable », isolation) ;
- « Enregistrer aussi dans Documents » passe par le mécanisme d'ajout existant ;
- l'historique garde nom, taille et document_id des pièces ; un fichier téléversé sans
  enregistrement n'est pas ajouté à Documents.
"""
import email
import email.policy
from datetime import date

import pytest

from app.models.document import Document
from app.services import emailer
from tests.conftest import auth
from tests.test_ag_presences import _immeuble

PDF = b"%PDF-1.7\n" + b"contenu de la facture " * 20
PNG = b"\x89PNG\r\n\x1a\n" + b"plan des travaux " * 20


class _FauxSMTP:
    """Faux serveur SMTP : garde le message brut tel qu'il partirait (aucun envoi réel)."""
    envois: list = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def ehlo(self):
        pass

    def send_message(self, msg):
        _FauxSMTP.envois.append(msg.as_bytes())


@pytest.fixture()
def smtp(monkeypatch):
    _FauxSMTP.envois = []
    monkeypatch.setattr(emailer.smtplib, "SMTP", _FauxSMTP)
    return _FauxSMTP.envois


def _smtp_copro(db, copro):
    """Serveur d'envoi de la copropriété : port 2525 (ni STARTTLS ni authentification)."""
    copro.smtp_host = "127.0.0.1"
    copro.smtp_port = 2525
    copro.smtp_user = ""
    copro.smtp_password = ""
    copro.email_expediteur = "syndic@exemple.fr"
    db.commit()


def _envoyer(client, token, fichiers=(), documents=(), enregistrer=False):
    champs = {"sujet": "Travaux", "corps": "Bonjour {prenom},\nVoici les pièces.", "cible": "tous",
              "document_ids": [str(d) for d in documents]}
    if enregistrer:
        champs["enregistrer_documents"] = "1"
    files = [("fichiers", (nom, contenu, mime)) for nom, contenu, mime in fichiers]
    return client.post("/api/messages", data=champs, files=files or None, headers=auth(token))


def _decoder(raw: bytes):
    return email.message_from_bytes(raw, policy=email.policy.default)


def _pieces(msg):
    return [(p.get_filename(), p.get_payload(decode=True), p.get_content_type())
            for p in msg.iter_attachments()]


def _deposer_document(client, token, nom, contenu, mime, libelle):
    r = client.post("/api/documents", data={"categorie": "autre", "libelle": libelle},
                    files={"fichier": (nom, contenu, mime)}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def test_email_avec_deux_pieces_televersee_et_document(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a, syndic_a, [300, 300, 300])
    _smtp_copro(db, copro_a)
    doc = _deposer_document(client, token_a, "plan.png", PNG, "image/png", "Plan des travaux")

    # Un fichier téléversé (nom accentué) + un document de Documents
    r = _envoyer(client, token_a, fichiers=[("Facture électricité.pdf", PDF, "application/pdf")],
                 documents=[doc["id"]])
    assert r.status_code == 200, r.text
    assert r.json()["nb_envoyes"] == 4
    assert len(smtp) == 4                       # un e-mail par destinataire (le syndic a aussi un lot)

    for raw in smtp:
        msg = _decoder(raw)
        assert "Voici les pièces." in msg.get_body(preferencelist=("plain",)).get_content()
        assert _pieces(msg) == [
            ("Plan des travaux.png", PNG, "image/png"),
            ("Facture électricité.pdf", PDF, "application/pdf"),
        ]
    # Nom accentué : encodage RFC 2231 sur le fil, relu intact par le client mail
    texte = smtp[0].decode("utf-8", "replace")
    assert "filename*=utf-8''Facture%20%C3%A9lectricit%C3%A9.pdf" in texte

    # Le fichier téléversé n'est PAS ajouté à Documents (un seul document, celui déposé avant)
    docs = client.get("/api/documents", headers=auth(token_a)).json()
    assert [d["id"] for d in docs] == [doc["id"]]
    assert docs[0]["taille"] == len(PNG)

    # Historique : nom, taille, document_id s'il y en a un
    h = client.get("/api/messages", headers=auth(token_a)).json()
    assert h[0]["pieces_jointes"] == [
        {"nom": "Plan des travaux.png", "taille": len(PNG), "document_id": doc["id"]},
        {"nom": "Facture électricité.pdf", "taille": len(PDF), "document_id": None},
    ]

    # Documents seulement (sans fichier téléversé) : accepté aussi
    smtp.clear()
    r = _envoyer(client, token_a, documents=[doc["id"]])
    assert r.status_code == 200, r.text
    assert len(smtp) == 4 and _pieces(_decoder(smtp[0])) == [("Plan des travaux.png", PNG, "image/png")]


def test_refus_au_dela_de_10_mo(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a, syndic_a, [300])
    _smtp_copro(db, copro_a)
    gros = b"%PDF-1.7\n" + b"x" * (10 * 1024 * 1024)
    r = _envoyer(client, token_a, fichiers=[("gros.pdf", gros, "application/pdf")])
    assert r.status_code == 422, r.text
    assert "dépassent 10 Mo au total" in r.json()["detail"]
    # Deux fichiers dont la somme dépasse 10 Mo (6 + 5)
    r = _envoyer(client, token_a, fichiers=[("a.pdf", b"%PDF-1.7\n" + b"a" * (6 * 1024 * 1024), "application/pdf"),
                                            ("b.pdf", b"%PDF-1.7\n" + b"b" * (5 * 1024 * 1024), "application/pdf")])
    assert r.status_code == 422
    assert smtp == []


def test_refus_plus_de_10_pieces(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a, syndic_a, [300])
    _smtp_copro(db, copro_a)
    fichiers = [(f"piece{i}.pdf", b"%PDF-1.7\n" + b"x" * 10, "application/pdf") for i in range(11)]
    r = _envoyer(client, token_a, fichiers=fichiers)
    assert r.status_code == 422, r.text
    assert "10 pièces jointes au plus" in r.json()["detail"]
    assert smtp == []
    r = _envoyer(client, token_a, fichiers=fichiers[:10])
    assert r.status_code == 200, r.text
    assert len(smtp) == 2 and all(len(_pieces(_decoder(raw))) == 10 for raw in smtp)


@pytest.mark.parametrize("nom", ["programme.exe", "script.PS1", "macro.vbs", "lancer.bat", "outil.cmd",
                                 "page.js", "archive.jar", "installation.msi", "ecran.scr", "maj.sh"])
def test_refus_extension_interdite(client, db, copro_a, syndic_a, token_a, smtp, nom):
    _immeuble(db, copro_a, syndic_a, [300])
    _smtp_copro(db, copro_a)
    r = _envoyer(client, token_a, fichiers=[(nom, b"contenu", "application/octet-stream")])
    assert r.status_code == 422, r.text
    assert "exécutable ou un script" in r.json()["detail"]
    assert smtp == []


def test_refus_document_extension_interdite(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a, syndic_a, [300])
    _smtp_copro(db, copro_a)
    doc = Document(copropriete_id=copro_a.id, categorie="autre", libelle="script", fichier="script.sh",
                   emplacement="", date_ajout=date.today())
    db.add(doc)
    db.commit()
    r = _envoyer(client, token_a, documents=[doc.id])
    assert r.status_code == 422, r.text
    assert "exécutable ou un script" in r.json()["detail"]
    assert smtp == []


def test_refus_document_autre_copropriete(client, db, copro_a, copro_b, syndic_a, token_a, token_b, smtp):
    _immeuble(db, copro_a, syndic_a, [300])
    _smtp_copro(db, copro_a)
    doc_b = _deposer_document(client, token_b, "secret.pdf", PDF, "application/pdf", "Pièce de la copropriété B")
    # Aucun identifiant ne récupère le fichier d'une autre copropriété
    r = _envoyer(client, token_a, fichiers=[("lettre.pdf", PDF, "application/pdf")], documents=[doc_b["id"]])
    assert r.status_code == 404, r.text
    assert r.json()["detail"] == "Document introuvable"
    assert smtp == []                                   # rien n'est parti
    assert client.get("/api/messages", headers=auth(token_a)).json() == []
    assert client.get(f"/api/documents/{doc_b['id']}/download", headers=auth(token_a)).status_code == 404
    # Un identifiant inexistant est refusé de la même façon
    r = _envoyer(client, token_a, documents=[99999])
    assert r.status_code == 404 and smtp == []


def test_enregistrer_aussi_dans_documents(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a, syndic_a, [300, 300])
    _smtp_copro(db, copro_a)
    avant = client.get("/api/documents", headers=auth(token_a)).json()
    r = _envoyer(client, token_a, fichiers=[("Attestation.pdf", PDF, "application/pdf")], enregistrer=True)
    assert r.status_code == 200, r.text

    docs = client.get("/api/documents", headers=auth(token_a)).json()
    assert len(docs) == len(avant) + 1
    doc = next(d for d in docs if d["libelle"] == "Attestation")
    assert doc["categorie"] == "autre" and doc["taille"] == len(PDF) and doc["fichier"].endswith(".pdf")
    assert client.get(f"/api/documents/{doc['id']}/download", headers=auth(token_a)).content == PDF
    # L'e-mail porte bien la pièce ; l'historique garde le document_id du document créé
    assert _pieces(_decoder(smtp[0])) == [("Attestation.pdf", PDF, "application/pdf")]
    h = client.get("/api/messages", headers=auth(token_a)).json()
    assert h[0]["pieces_jointes"] == [{"nom": "Attestation.pdf", "taille": len(PDF), "document_id": doc["id"]}]


def test_enregistrer_refuse_type_hors_documents(client, db, copro_a, syndic_a, token_a, smtp):
    _immeuble(db, copro_a, syndic_a, [300])
    _smtp_copro(db, copro_a)
    r = _envoyer(client, token_a, fichiers=[("note.txt", b"bonjour", "text/plain")], enregistrer=True)
    assert r.status_code == 422, r.text
    assert "ne peut pas être enregistré dans Documents" in r.json()["detail"]
    assert smtp == [] and client.get("/api/documents", headers=auth(token_a)).json() == []
