"""Tâche 160 — anti-double enregistrement : idempotence serveur et anti-doublon des échéanciers.

- deux POST de transfert avec la même clé -> un seul mouvement, même réponse ;
- idem pour le paiement d'un copropriétaire et la création d'un mouvement ;
- deux envois d'échéanciers le même jour -> le second ne renvoie rien sans « Renvoyer quand même » ;
- les clés sont isolées entre copropriétés ;
- une clé expirée après 24 h (horloge simulée) laisse la requête créer de nouveau ;
- une requête sans clé garde le comportement d'avant.
"""
import pytest
from alembic import command
from sqlalchemy import create_engine, inspect

from app import demarrage
from app.models.echeancier import EcheancierEnvoi
from app.models.exercice import Exercice
from app.models.mouvement import Mouvement
from tests.conftest import auth
from tests.test_echeancier_150 import _copro_150, _generer, smtp  # noqa: F401 (fixture)
from tests.test_paiement_coproprietaire import _situation

Y = 2026
CLE = "3f6f0b57-2b0e-4c2b-9a57-9d1f6c1a2b3c"
BASE = "e4b7c2a9d1f6"


def _exercice(db, copro, annee=Y):
    ex = Exercice(copropriete_id=copro.id, annee=annee, cloture=False)
    db.add(ex)
    db.commit()
    db.refresh(ex)
    return ex


def _transfert(client, token, cle=CLE):
    headers = auth(token)
    if cle is not None:
        headers = {**headers, "Idempotency-Key": cle}
    return client.post("/api/copro/transfert-fonds-travaux",
                       json={"date": f"{Y}-02-01", "montant": 125}, headers=headers)


def test_transfert_meme_cle_un_seul_mouvement_meme_reponse(client, db, copro_a, syndic_a, token_a):
    _exercice(db, copro_a)
    r1 = _transfert(client, token_a)
    r2 = _transfert(client, token_a)
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    assert r1.json() == r2.json()
    db.expire_all()
    assert db.query(Mouvement).filter(Mouvement.copropriete_id == copro_a.id).count() == 1


def test_paiement_meme_cle_un_seul_encaissement_meme_reponse(client, db, copro_a, syndic_a, token_a):
    martin, _, l1, _, l3 = _situation(db, copro_a)
    corps = {"proprietaire_id": martin.id, "date": f"{Y}-05-02", "montant": 500, "libelle": "Virement Martin",
             "repartition": [{"lot_id": l1.id, "montant": 300}, {"lot_id": l3.id, "montant": 200}]}
    h = {**auth(token_a), "Idempotency-Key": CLE}
    r1 = client.post("/api/paiements", json=corps, headers=h)
    r2 = client.post("/api/paiements", json=corps, headers=h)
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    assert r1.json() == r2.json() and len(r1.json()) == 2
    db.expire_all()
    assert db.query(Mouvement).filter(Mouvement.copropriete_id == copro_a.id).count() == 2


def test_mouvement_meme_cle_un_seul_mouvement(client, db, copro_a, syndic_a, token_a):
    ex = _exercice(db, copro_a)
    corps = {"date": f"{Y}-03-01", "libelle": "Assurance", "type": "depense", "categorie": "charges",
             "montant": 90}
    h = {**auth(token_a), "Idempotency-Key": CLE}
    r1 = client.post(f"/api/exercices/{ex.id}/mouvements", json=corps, headers=h)
    r2 = client.post(f"/api/exercices/{ex.id}/mouvements", json=corps, headers=h)
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    assert r1.json() == r2.json()
    db.expire_all()
    assert db.query(Mouvement).filter(Mouvement.copropriete_id == copro_a.id).count() == 1


def test_echeanciers_deux_envois_meme_jour_sans_renvoyer(client, db, copro_a, syndic_a, token_a, smtp):
    alice, bob, lot1, lot12, lot2, ex = _copro_150(db, copro_a, syndic_a)
    _generer(client, token_a, ex)
    r1 = client.post("/api/echeanciers/envoyer", json={"exercice_id": ex.id}, headers=auth(token_a))
    assert r1.status_code == 200 and r1.json()["nb_envoyes"] == 2 and len(smtp) == 2, r1.text
    r2 = client.post("/api/echeanciers/envoyer", json={"exercice_id": ex.id}, headers=auth(token_a))
    assert r2.status_code == 200, r2.text
    out2 = r2.json()
    assert out2["nb_envoyes"] == 0 and out2["nb_deja_envoyes"] == 2 and len(out2["deja_envoyes"]) == 2
    assert len(smtp) == 2
    db.expire_all()
    assert db.query(EcheancierEnvoi).count() == 2
    # « Renvoyer quand même » : l'envoi repart vers les mêmes destinataires.
    r3 = client.post("/api/echeanciers/envoyer", json={"exercice_id": ex.id, "renvoyer": True},
                     headers=auth(token_a))
    assert r3.status_code == 200 and r3.json()["nb_envoyes"] == 2 and len(smtp) == 4, r3.text


def test_cles_isolees_entre_coproprietes(client, db, copro_a, copro_b, syndic_a, syndic_b, token_a, token_b):
    _exercice(db, copro_a)
    _exercice(db, copro_b)
    r1 = _transfert(client, token_a)
    r2 = _transfert(client, token_b)
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    assert r1.json()["id"] != r2.json()["id"]
    db.expire_all()
    assert db.query(Mouvement).filter(Mouvement.copropriete_id == copro_a.id).count() == 1
    assert db.query(Mouvement).filter(Mouvement.copropriete_id == copro_b.id).count() == 1


def test_cle_expiree_apres_24h_horloge_simulee(client, db, copro_a, syndic_a, token_a, monkeypatch):
    from datetime import datetime
    from app.core import horloge
    t = {"maintenant": datetime(2026, 12, 26, 10, 0, 0)}
    monkeypatch.setattr(horloge, "maintenant", lambda: t["maintenant"])
    _exercice(db, copro_a)
    assert _transfert(client, token_a).status_code == 200
    t["maintenant"] = datetime(2026, 12, 26, 23, 0, 0)
    assert _transfert(client, token_a).status_code == 200
    db.expire_all()
    assert db.query(Mouvement).count() == 1          # moins de 24 h : même réponse, rien de neuf
    t["maintenant"] = datetime(2026, 12, 27, 10, 0, 1)
    assert _transfert(client, token_a).status_code == 200
    db.expire_all()
    assert db.query(Mouvement).count() == 2          # clé expirée : la requête crée de nouveau


def test_sans_cle_comportement_inchange(client, db, copro_a, syndic_a, token_a):
    _exercice(db, copro_a)
    assert _transfert(client, token_a, cle=None).status_code == 200
    assert _transfert(client, token_a, cle=None).status_code == 200
    db.expire_all()
    assert db.query(Mouvement).filter(Mouvement.copropriete_id == copro_a.id).count() == 2


def test_migration_cles_idempotence_sqlite(tmp_path):
    url = f"sqlite:///{tmp_path / 'm160.db'}"
    cfg = demarrage.config_alembic(url)
    command.upgrade(cfg, BASE)
    command.upgrade(cfg, "head")
    moteur = create_engine(url)
    cols = {c["name"]: c for c in inspect(moteur).get_columns("cles_idempotence")}
    assert set(cols) == {"id", "copropriete_id", "portee", "cle", "reponse", "cree_le"}
    assert cols["cree_le"]["nullable"] is False and cols["cree_le"]["default"] is not None
    assert cols["portee"]["default"] is not None and cols["reponse"]["default"] is not None
    command.downgrade(cfg, BASE)
    assert "cles_idempotence" not in inspect(create_engine(url)).get_table_names()
    command.upgrade(cfg, "head")
    assert "cles_idempotence" in inspect(create_engine(url)).get_table_names()
