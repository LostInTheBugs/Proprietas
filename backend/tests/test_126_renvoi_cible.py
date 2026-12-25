"""Renvoi ciblé de l'e-mail d'information sur l'AG (tâche 126).

Cas réel : une adresse e-mail était fausse ; elle est corrigée, puis l'information est renvoyée
à cette seule personne. Le corps facultatif `{"personne_ids": [...]}` limite les envois aux
copropriétaires nommés ; sans corps, l'envoi à tous reste strictement inchangé.
"""
from app.core.security import create_access_token
from app.models.audit import AuditLog
from app.models.lot import Lot
from tests.conftest import _make_membre, auth
from tests.test_ag_sondage_dates import JOUR, JOUR_PLUS_2, _creer, _immeuble, _sondage, envois  # noqa: F401 (fixture)


def _ag_date(client, token):
    """AG en sondage dont la date est validée : l'information peut partir."""
    ag = _creer(client, token)
    pid = _sondage(client, token, ag["id"])["propositions"][0]["id"]
    r = client.post(f"/api/ag/{ag['id']}/sondage/valider",
                    json={"proposition_id": pid, "debut": f"{JOUR}T16:00:00"}, headers=auth(token))
    assert r.status_code == 200, r.text
    return ag


def test_sans_corps_envoie_a_tous(client, db, copro_a, syndic_a, token_a, envois):
    marie, paul = _immeuble(db, copro_a, syndic_a)
    ag = _ag_date(client, token_a)
    r = client.post(f"/api/ag/{ag['id']}/invitations", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert sorted(dest for dest, _ in envois) == sorted([syndic_a.email, marie.email, paul.email])
    assert r.json() == {"envoyes": 3, "sans_email": 0, "erreurs": []}


def test_une_personne_seule_recoit_a_sa_nouvelle_adresse(client, db, copro_a, syndic_a, token_a, envois):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    marie.email = "marie.corrigee@exemple.fr"
    db.commit()
    ag = _ag_date(client, token_a)

    r = client.post(f"/api/ag/{ag['id']}/invitations",
                    json={"personne_ids": [marie.id]}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json() == {"envoyes": 1, "sans_email": 0, "erreurs": []}
    assert [dest for dest, _ in envois] == ["marie.corrigee@exemple.fr"]

    inv = client.get(f"/api/ag/{ag['id']}/invitations", headers=auth(token_a)).json()
    assert [(i["personne_email"], i["statut"]) for i in inv] == [("marie.corrigee@exemple.fr", "envoye")]

    db.rollback()
    log = db.query(AuditLog).filter(AuditLog.action == "invitations_renvoyees").one()
    assert log.detail == "renvoi ciblé à 1 personne(s)"
    assert log.copro_id == copro_a.id


def test_personne_d_une_autre_copropriete_refusee(client, db, copro_a, syndic_a, copro_b, token_a, envois):
    _immeuble(db, copro_a, syndic_a)
    etranger = _make_membre(db, "etranger@exemple.fr", copro_b)
    ag = _ag_date(client, token_a)

    r = client.post(f"/api/ag/{ag['id']}/invitations",
                    json={"personne_ids": [etranger.id]}, headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "ne sont pas copropriétaires de cette copropriété" in r.json()["detail"]
    assert envois == []


def test_personne_sans_adresse_signalee_sans_email(client, db, copro_a, syndic_a, token_a, envois):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    marie.email = ""
    db.commit()
    ag = _ag_date(client, token_a)

    r = client.post(f"/api/ag/{ag['id']}/invitations",
                    json={"personne_ids": [marie.id]}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json() == {"envoyes": 0, "sans_email": 1, "erreurs": []}
    assert envois == []


def test_coproprietaire_refuse_403(client, db, copro_a, syndic_a, token_a, envois):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _ag_date(client, token_a)
    t_marie = create_access_token(marie.id, copro_a.id)

    r = client.post(f"/api/ag/{ag['id']}/invitations",
                    json={"personne_ids": [syndic_a.id]}, headers=auth(t_marie))
    assert r.status_code == 403, r.text
    assert envois == []


def test_liste_vide_refusee(client, db, copro_a, syndic_a, token_a, envois):
    _immeuble(db, copro_a, syndic_a)
    ag = _ag_date(client, token_a)

    r = client.post(f"/api/ag/{ag['id']}/invitations", json={"personne_ids": []}, headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "au moins un destinataire" in r.json()["detail"]
    assert envois == []


def test_liste_complete_des_destinataires_avec_adresse_actuelle(client, db, copro_a, syndic_a, token_a):
    marie, paul = _immeuble(db, copro_a, syndic_a)
    sans_adresse = _make_membre(db, "sansadresse@exemple.fr", copro_a)
    db.add(Lot(copropriete_id=copro_a.id, numero="4", tantiemes=0, proprietaire_id=sans_adresse.id))
    sans_adresse.email = ""
    db.commit()
    marie.email = "marie.corrigee@exemple.fr"
    db.commit()
    ag = _ag_date(client, token_a)

    r = client.get(f"/api/ag/{ag['id']}/destinataires", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert sorted((d["nom"], d["email"]) for d in r.json()) == sorted([
        (syndic_a.nom, syndic_a.email),
        (marie.nom, "marie.corrigee@exemple.fr"),
        (paul.nom, paul.email),
    ])
