"""Sondage de dates à la création d'une AG (tâche 112).

Décisions de Fred : meilleur créneau = personnes puis tantièmes puis le plus tôt ; date limite avec heure,
refus dès que l'instant est atteint ; l'AG reste en « projet » après validation ; ancien sondage supprimé ;
début de plage libre mais durée en heures entières ; propositions modifiables tant qu'aucune réponse (409).
"""
from datetime import date, datetime, timedelta

import pytest

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.ag import (AG, AgSondage, AgSondageCreneau, AgSondageProposition,
                           AgSondageReponse)
from app.models.lot import Lot
from app.routes import ag as routes_ag
from tests.conftest import _make_membre, auth


@pytest.fixture()
def envois(monkeypatch):
    boite = []
    monkeypatch.setattr(routes_ag, "envoyer_email", lambda copro, dest, sujet, corps: boite.append((dest, corps)))
    monkeypatch.setattr(get_settings(), "frontend_url", "https://copro.exemple.fr/")
    return boite


def _immeuble(db, copro, syndic):
    """Syndic 100 ‰ ; Marie 500 ‰ (deux lots 300 + 200) ; Paul 400 ‰."""
    db.add(Lot(copropriete_id=copro.id, numero="S", tantiemes=100, proprietaire_id=syndic.id))
    marie = _make_membre(db, "marie@exemple.fr", copro)
    db.add_all([Lot(copropriete_id=copro.id, numero="1", tantiemes=300, proprietaire_id=marie.id),
                Lot(copropriete_id=copro.id, numero="2", tantiemes=200, proprietaire_id=marie.id)])
    paul = _make_membre(db, "paul@exemple.fr", copro)
    db.add(Lot(copropriete_id=copro.id, numero="3", tantiemes=400, proprietaire_id=paul.id))
    db.commit()
    return marie, paul


def _corps(propositions=None, limite=None, **extra):
    corps = {
        "type_ag": "annuelle",
        "mode_date": "sondage",
        "sondage": {
            "date_limite": (limite or datetime.now() + timedelta(days=10)).isoformat(timespec="minutes"),
            "propositions": propositions or [{"date": "2027-01-12", "heure_debut": "16:00", "heure_fin": "19:00"}],
        },
    }
    corps.update(extra)
    return corps


def _creer(client, token, **kw):
    r = client.post("/api/ag", json=_corps(**kw), headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _sondage(client, token, ag_id):
    r = client.get(f"/api/ag/{ag_id}/sondage", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _creneaux(s):
    return [c for p in s["propositions"] for c in p["creneaux"]]


def _repondre(client, token, ag_id, ids):
    return client.put(f"/api/ag/{ag_id}/sondage/mes-disponibilites", json={"creneau_ids": ids},
                      headers=auth(token))


# ------------------------------------------------------------------ création
def test_creation_sondage_decoupe_les_plages_en_creneaux_d_une_heure(client, token_a):
    ag = _creer(client, token_a, propositions=[
        {"date": "2027-01-12", "heure_debut": "16:00", "heure_fin": "19:00"},
        {"date": "2027-01-14", "heure_debut": "17:00", "heure_fin": "20:00"},
    ])
    assert ag["date"] is None
    assert ag["mode_date"] == "sondage"
    assert ag["sondage"]["statut"] == "ouvert"
    s = _sondage(client, token_a, ag["id"])
    assert len(s["propositions"]) == 2
    debuts = [c["debut"] for c in _creneaux(s)]
    assert len(debuts) == 6
    assert debuts[:3] == ["2027-01-12T16:00:00", "2027-01-12T17:00:00", "2027-01-12T18:00:00"]
    assert debuts[3:] == ["2027-01-14T17:00:00", "2027-01-14T18:00:00", "2027-01-14T19:00:00"]


def test_plage_demi_heure_acceptee_si_duree_entiere(client, token_a):
    ag = _creer(client, token_a, propositions=[
        {"date": "2027-01-12", "heure_debut": "16:30", "heure_fin": "18:30"}])
    assert [c["debut"] for c in _creneaux(_sondage(client, token_a, ag["id"]))] == \
        ["2027-01-12T16:30:00", "2027-01-12T17:30:00"]


@pytest.mark.parametrize("debut,fin", [("16:00", "18:30"), ("16:30", "18:00")])
def test_plage_non_entiere_refusee_422(client, token_a, debut, fin):
    r = client.post("/api/ag", json=_corps(propositions=[
        {"date": "2027-01-12", "heure_debut": debut, "heure_fin": fin}]), headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "nombre entier d'heures" in r.text


def test_fin_avant_debut_refusee_422(client, token_a):
    r = client.post("/api/ag", json=_corps(propositions=[
        {"date": "2027-01-12", "heure_debut": "19:00", "heure_fin": "18:00"}]), headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "après son début" in r.text


def test_creation_sondage_invalide(client, token_a):
    limite = (datetime.now() + timedelta(days=10)).isoformat(timespec="minutes")
    vide = {"mode_date": "sondage", "sondage": {"date_limite": limite, "propositions": []}}
    assert client.post("/api/ag", json=vide, headers=auth(token_a)).status_code == 422
    # date fournie avec un sondage : refusée (elle n'est pas encore fixée)
    assert client.post("/api/ag", json=_corps(date="2027-01-12"), headers=auth(token_a)).status_code == 422
    # sondage fourni en mode date fixe : refusé
    assert client.post("/api/ag", json={"mode_date": "fixe", "sondage": _corps()["sondage"]},
                       headers=auth(token_a)).status_code == 422
    # mode date fixe sans date : refusé
    assert client.post("/api/ag", json={"mode_date": "fixe"}, headers=auth(token_a)).status_code == 422


# ------------------------------------------------------------------ réponses
def test_reponse_apres_date_limite_refusee(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    cid = _creneaux(_sondage(client, token_a, ag["id"]))[0]["id"]
    t_marie = create_access_token(marie.id, copro_a.id)
    assert _repondre(client, t_marie, ag["id"], [cid]).status_code == 200

    row = db.query(AgSondage).filter(AgSondage.ag_id == ag["id"]).one()
    row.date_limite = datetime.now() - timedelta(seconds=1)
    db.commit()

    r = _repondre(client, t_marie, ag["id"], [])
    assert r.status_code == 422, r.text
    assert "date limite" in r.json()["detail"]
    db.expire_all()
    assert db.query(AgSondageReponse).count() == 1       # les réponses acquises ne sont pas effacées
    assert _creneaux(_sondage(client, token_a, ag["id"]))[0]["nb_disponibles"] == 1   # toujours consultables


def test_calcul_personnes_et_tantiemes_generaux(client, db, copro_a, syndic_a, token_a):
    marie, paul = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    s = _sondage(client, token_a, ag["id"])
    c16, c17, c18 = [c["id"] for c in _creneaux(s)]
    t_marie, t_paul = create_access_token(marie.id, copro_a.id), create_access_token(paul.id, copro_a.id)

    assert _repondre(client, t_marie, ag["id"], [c16]).status_code == 200
    totaux = {c["id"]: (c["nb_disponibles"], c["tantiemes_disponibles"])
              for c in _creneaux(_sondage(client, token_a, ag["id"]))}
    # Marie a deux lots : une personne, 300 + 200 = 500 ‰.
    assert totaux[c16] == (1, 500)
    assert totaux[c17] == (0, 0)

    assert _repondre(client, t_paul, ag["id"], [c16, c17]).status_code == 200
    totaux = {c["id"]: (c["nb_disponibles"], c["tantiemes_disponibles"])
              for c in _creneaux(_sondage(client, token_a, ag["id"]))}
    assert totaux[c16] == (2, 900)
    assert totaux[c17] == (1, 400)

    assert _repondre(client, t_marie, ag["id"], []).status_code == 200
    totaux = {c["id"]: (c["nb_disponibles"], c["tantiemes_disponibles"])
              for c in _creneaux(_sondage(client, token_a, ag["id"]))}
    assert totaux[c16] == (1, 400)          # Marie décoche : personnes ET tantièmes baissent
    assert totaux[c17] == (1, 400)


def test_meilleur_creneau_mis_en_evidence(client, db, copro_a, syndic_a, token_a):
    marie, paul = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    c16, c17, c18 = [c["id"] for c in _creneaux(_sondage(client, token_a, ag["id"]))]
    t_marie, t_paul = create_access_token(marie.id, copro_a.id), create_access_token(paul.id, copro_a.id)

    # 1) même nombre de personnes : les tantièmes départagent — Marie (500 ‰) sur 17 h bat Paul (400 ‰) sur 16 h.
    _repondre(client, t_marie, ag["id"], [c17])
    _repondre(client, t_paul, ag["id"], [c16])
    s = _sondage(client, token_a, ag["id"])
    assert [c["id"] for c in _creneaux(s) if c["meilleur"]] == [c17], _creneaux(s)

    # 2) le nombre de personnes passe avant les tantièmes : Marie seule (1 personne, 500 ‰) sur 16 h contre
    #    Paul + le syndic (2 personnes, 500 ‰) sur 17 h — le plus tardif gagne.
    _repondre(client, t_marie, ag["id"], [c16])
    _repondre(client, t_paul, ag["id"], [c17])
    _repondre(client, token_a, ag["id"], [c17])
    s = _sondage(client, token_a, ag["id"])
    assert [c["id"] for c in _creneaux(s) if c["meilleur"]] == [c17]

    # 3) égalité parfaite (2 personnes, 900 ‰ sur 16 h et 17 h) : le plus tôt gagne.
    _repondre(client, t_marie, ag["id"], [c16, c17])
    _repondre(client, t_paul, ag["id"], [c16, c17])
    _repondre(client, token_a, ag["id"], [])
    s = _sondage(client, token_a, ag["id"])
    assert [c["id"] for c in _creneaux(s) if c["meilleur"]] == [c16]


def test_aucun_meilleur_creneau_sans_reponse(client, token_a):
    ag = _creer(client, token_a)
    assert not any(c["meilleur"] for c in _creneaux(_sondage(client, token_a, ag["id"])))


# ------------------------------------------------------------------ validation
def test_validation_creneau_fixe_la_date_et_clot_le_sondage(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    cid = _creneaux(_sondage(client, token_a, ag["id"]))[0]["id"]
    r = client.post(f"/api/ag/{ag['id']}/sondage/valider", json={"creneau_id": cid}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["date"] == "2027-01-12"
    assert out["heure"] == "16:00"
    assert out["statut"] == "projet"                 # le syndic convoque ensuite (décision de Fred)
    assert out["sondage"]["statut"] == "clos"
    assert out["sondage"]["creneau_retenu_id"] == cid
    db.expire_all()
    row = db.query(AgSondage).filter(AgSondage.ag_id == ag["id"]).one()
    assert row.valide_le is not None

    assert client.post(f"/api/ag/{ag['id']}/sondage/valider", json={"creneau_id": cid},
                       headers=auth(token_a)).status_code == 409
    t_marie = create_access_token(marie.id, copro_a.id)
    r = _repondre(client, t_marie, ag["id"], [cid])
    assert r.status_code == 422 and "clos" in r.json()["detail"]


# ------------------------------------------------------------------ convocation / date fixe
def test_convocation_bloquee_sans_date(client, db, copro_a, syndic_a, token_a, envois):
    _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    r = client.post(f"/api/ag/{ag['id']}/invitations", headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "n'est pas fixée" in r.json()["detail"]
    assert envois == []

    from app.services.rappels_ag import run_rappels_ag
    stats = run_rappels_ag(db)
    assert stats["ag_rappel"] == 0 and envois == []

    cid = _creneaux(_sondage(client, token_a, ag["id"]))[0]["id"]
    client.post(f"/api/ag/{ag['id']}/sondage/valider", json={"creneau_id": cid}, headers=auth(token_a))
    r = client.post(f"/api/ag/{ag['id']}/invitations", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert len(envois) >= 1


def test_ag_date_fixe_inchangee(client, db, copro_a, syndic_a, token_a, envois):
    _immeuble(db, copro_a, syndic_a)
    jour = date.today() + timedelta(days=30)
    r = client.post("/api/ag", json={"date": str(jour), "heure": "18:30"}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    ag = r.json()
    assert ag["mode_date"] == "fixe" and ag["sondage"] is None and ag["date"] == str(jour)
    assert client.get(f"/api/ag/{ag['id']}/sondage", headers=auth(token_a)).status_code == 404
    assert client.post(f"/api/ag/{ag['id']}/invitations", headers=auth(token_a)).status_code == 200
    assert envois
    assert client.get(f"/api/ag/{ag['id']}/pv", headers=auth(token_a)).status_code == 200


# ------------------------------------------------------------------ droits et suppression
def test_droits_et_isolation_sondage(client, db, copro_a, syndic_a, token_a, token_b):
    marie, paul = _immeuble(db, copro_a, syndic_a)
    sans_lot = _make_membre(db, "sanslot@exemple.fr", copro_a)
    ag = _creer(client, token_a)
    cid = _creneaux(_sondage(client, token_a, ag["id"]))[0]["id"]
    t_sans = create_access_token(sans_lot.id, copro_a.id)
    t_marie = create_access_token(marie.id, copro_a.id)

    assert _repondre(client, t_sans, ag["id"], [cid]).status_code == 403     # aucun lot
    assert client.post(f"/api/ag/{ag['id']}/sondage/valider", json={"creneau_id": cid},
                       headers=auth(t_marie)).status_code == 403            # pas syndic
    assert client.get(f"/api/ag/{ag['id']}/sondage", headers=auth(token_b)).status_code == 404
    assert _repondre(client, token_b, ag["id"], [cid]).status_code == 404
    assert client.post(f"/api/ag/{ag['id']}/sondage/valider", json={"creneau_id": cid},
                       headers=auth(token_b)).status_code == 404
    assert client.post(f"/api/ag/{ag['id']}/sondage/propositions",
                       json={"date": "2027-01-13", "heure_debut": "10:00", "heure_fin": "11:00"},
                       headers=auth(token_b)).status_code == 404
    # Le syndic propriétaire d'un lot répond comme les autres.
    assert _repondre(client, token_a, ag["id"], [cid]).status_code == 200


def test_suppression_ag_supprime_le_sondage(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    cid = _creneaux(_sondage(client, token_a, ag["id"]))[0]["id"]
    assert _repondre(client, create_access_token(marie.id, copro_a.id), ag["id"], [cid]).status_code == 200
    assert db.query(AgSondageReponse).count() == 1

    assert client.delete(f"/api/ag/{ag['id']}", headers=auth(token_a)).status_code == 200
    db.expire_all()
    assert db.get(AG, ag["id"]) is None
    for modele in (AgSondage, AgSondageProposition, AgSondageCreneau, AgSondageReponse):
        assert db.query(modele).count() == 0, modele


# ------------------------------------------------------------------ propositions
def test_propositions_modifiables_sans_reponse_puis_409(client, db, copro_a, syndic_a, token_a):
    _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    r = client.post(f"/api/ag/{ag['id']}/sondage/propositions",
                    json={"date": "2027-01-13", "heure_debut": "10:00", "heure_fin": "12:00"},
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert len(r.json()["propositions"]) == 2
    pid = r.json()["propositions"][-1]["id"]

    r = client.put(f"/api/sondage-propositions/{pid}",
                   json={"date": "2027-01-13", "heure_debut": "09:00", "heure_fin": "11:00"},
                   headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert [c["debut"] for c in r.json()["propositions"][-1]["creneaux"]] == \
        ["2027-01-13T09:00:00", "2027-01-13T10:00:00"]

    # Une plage identique à une autre est refusée.
    assert client.post(f"/api/ag/{ag['id']}/sondage/propositions",
                       json={"date": "2027-01-12", "heure_debut": "16:00", "heure_fin": "19:00"},
                       headers=auth(token_a)).status_code == 409

    r = client.delete(f"/api/sondage-propositions/{pid}", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert len(r.json()["propositions"]) == 1
    pid = r.json()["propositions"][0]["id"]
    cid = r.json()["propositions"][0]["creneaux"][0]["id"]

    # Première réponse : les propositions sont figées (409 sur ajout, modification, suppression).
    assert _repondre(client, token_a, ag["id"], [cid]).status_code == 200
    assert client.post(f"/api/ag/{ag['id']}/sondage/propositions",
                       json={"date": "2027-01-14", "heure_debut": "09:00", "heure_fin": "10:00"},
                       headers=auth(token_a)).status_code == 409
    assert client.put(f"/api/sondage-propositions/{pid}",
                      json={"date": "2027-01-12", "heure_debut": "17:00", "heure_fin": "19:00"},
                      headers=auth(token_a)).status_code == 409
    assert client.delete(f"/api/sondage-propositions/{pid}", headers=auth(token_a)).status_code == 409


def test_derniere_proposition_non_supprimable(client, token_a):
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    r = client.delete(f"/api/sondage-propositions/{pid}", headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert len(_sondage(client, token_a, ag["id"])["propositions"]) == 1
