"""Sondage de dates par intervalles de disponibilité (tâche 113).

Décisions de Fred : plages libres à la minute avec une durée estimée d'AG pour tout le sondage ;
intervalles de disponibilité par personne, dans la plage et sans chevauchement ; débuts candidats =
début de plage + débuts d'intervalles ; meilleur début = personnes, puis tantièmes, puis le plus tôt ;
le syndic retient n'importe quel début candidat et l'AG reste en « projet ».
"""
from datetime import date, datetime, timedelta

import pytest

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.ag import AG, AgSondage, AgSondageDisponibilite, AgSondageProposition
from app.models.lot import Lot
from app.routes import ag as routes_ag
from tests.conftest import _make_membre, auth

# Dates des plages relatives au jour d'exécution : le 12/01/2027, une date fixe serait « aujourd'hui »
# (ou déjà passée selon l'heure) et les tests casseraient sans qu'aucun code n'ait changé.
JOUR = (date.today() + timedelta(days=30)).isoformat()
JOUR_PLUS_1 = (date.today() + timedelta(days=31)).isoformat()
JOUR_PLUS_2 = (date.today() + timedelta(days=32)).isoformat()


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


def _corps(propositions=None, limite=None, duree=60, **extra):
    corps = {
        "type_ag": "annuelle",
        "mode_date": "sondage",
        "sondage": {
            "date_limite": (limite or datetime.now() + timedelta(days=10)).isoformat(timespec="minutes"),
            "duree_minutes": duree,
            "propositions": propositions or [{"date": JOUR, "heure_debut": "16:00", "heure_fin": "19:00"}],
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


def _debuts(s, i=0):
    return s["propositions"][i]["debuts"]


def _heure(x: str) -> str:
    """« 2027-01-12T17:30:00 » → « 17:30 »."""
    return x[11:16]


def _repondre(client, token, ag_id, dispo: dict[int, list[tuple[str, str]]]):
    corps = {"propositions": [{"proposition_id": pid,
                               "intervalles": [{"debut": d, "fin": f} for d, f in intervalles]}
                              for pid, intervalles in dispo.items()]}
    return client.put(f"/api/ag/{ag_id}/sondage/mes-disponibilites", json=corps, headers=auth(token))


# ------------------------------------------------------------------ création
def test_creation_plage_a_la_minute(client, token_a):
    ag = _creer(client, token_a, propositions=[
        {"date": JOUR, "heure_debut": "16:30", "heure_fin": "19:10"},
        {"date": JOUR_PLUS_2, "heure_debut": "17:45", "heure_fin": "19:00"},
    ], duree=60)
    assert ag["date"] is None
    assert ag["mode_date"] == "sondage"
    assert ag["sondage"]["statut"] == "ouvert"
    assert ag["sondage"]["duree_minutes"] == 60
    s = _sondage(client, token_a, ag["id"])
    assert [(p["heure_debut"], p["heure_fin"]) for p in s["propositions"]] == \
        [("16:30", "19:10"), ("17:45", "19:00")]
    # Sans réponse, le seul début candidat est le début de la plage.
    assert [_heure(d["debut"]) for d in _debuts(s, 0)] == ["16:30"]
    assert [_heure(d["debut"]) for d in _debuts(s, 1)] == ["17:45"]


def test_plage_plus_courte_que_la_duree_refusee_422(client, token_a):
    r = client.post("/api/ag", json=_corps(duree=90, propositions=[
        {"date": JOUR, "heure_debut": "16:00", "heure_fin": "17:20"}]), headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "au moins aussi longue que la durée estimée" in r.text


def test_duree_negative_refusee_422(client, token_a):
    r = client.post("/api/ag", json=_corps(duree=0), headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "durée estimée" in r.text


def test_fin_avant_debut_refusee_422(client, token_a):
    r = client.post("/api/ag", json=_corps(propositions=[
        {"date": JOUR, "heure_debut": "19:00", "heure_fin": "18:00"}]), headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "après son début" in r.text


def test_creation_sondage_invalide(client, token_a):
    limite = (datetime.now() + timedelta(days=10)).isoformat(timespec="minutes")
    vide = {"mode_date": "sondage", "sondage": {"date_limite": limite, "propositions": []}}
    assert client.post("/api/ag", json=vide, headers=auth(token_a)).status_code == 422
    # date fournie avec un sondage : refusée (elle n'est pas encore fixée)
    assert client.post("/api/ag", json=_corps(date=JOUR), headers=auth(token_a)).status_code == 422
    # sondage fourni en mode date fixe : refusé
    assert client.post("/api/ag", json={"mode_date": "fixe", "sondage": _corps()["sondage"]},
                       headers=auth(token_a)).status_code == 422
    # mode date fixe sans date : refusé
    assert client.post("/api/ag", json={"mode_date": "fixe"}, headers=auth(token_a)).status_code == 422


# ------------------------------------------------------------------ intervalles et calcul
def test_exemple_de_fred_debut_a_17h30(client, db, copro_a, syndic_a, token_a):
    """Plage 16h-19h, AG de 60 min, une personne disponible 17h30-19h : le meilleur début est 17h30."""
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a, propositions=[
        {"date": JOUR, "heure_debut": "16:00", "heure_fin": "19:00"}], duree=60)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    assert _repondre(client, create_access_token(marie.id, copro_a.id), ag["id"],
                     {pid: [("17:30", "19:00")]}).status_code == 200
    debuts = _debuts(_sondage(client, token_a, ag["id"]))
    par_heure = {_heure(d["debut"]): d for d in debuts}
    # Débuts candidats : début de plage et débuts d'intervalles — rien d'autre à balayer.
    assert sorted(par_heure) == ["16:00", "17:30"]
    assert (par_heure["16:00"]["nb_disponibles"], par_heure["16:00"]["tantiemes_disponibles"]) == (0, 0)
    meilleur = next(d for d in debuts if d["meilleur"])
    assert (_heure(meilleur["debut"]), _heure(meilleur["fin"])) == ("17:30", "18:30")
    assert (meilleur["nb_disponibles"], meilleur["tantiemes_disponibles"]) == (1, 500)


def test_intervalle_hors_plage_refuse_422(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    t_marie = create_access_token(marie.id, copro_a.id)
    for debut, fin in (("15:30", "17:00"), ("18:00", "19:30")):
        r = _repondre(client, t_marie, ag["id"], {pid: [(debut, fin)]})
        assert r.status_code == 422, r.text
        assert "sort de la plage" in r.json()["detail"]
    db.expire_all()
    assert db.query(AgSondageDisponibilite).count() == 0


def test_intervalles_chevauches_refuses_422(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    r = _repondre(client, create_access_token(marie.id, copro_a.id), ag["id"],
                  {pid: [("16:00", "18:00"), ("17:00", "19:00")]})
    assert r.status_code == 422, r.text
    assert "ne doivent pas se chevaucher" in r.json()["detail"]


def test_intervalle_inverse_refuse_422(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    r = _repondre(client, create_access_token(marie.id, copro_a.id), ag["id"], {pid: [("18:00", "17:00")]})
    assert r.status_code == 422, r.text
    assert "finir après son début" in r.json()["detail"]


def test_calcul_personnes_et_tantiemes_generaux(client, db, copro_a, syndic_a, token_a):
    marie, paul = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    t_marie, t_paul = create_access_token(marie.id, copro_a.id), create_access_token(paul.id, copro_a.id)

    assert _repondre(client, t_marie, ag["id"], {pid: [("16:00", "17:00")]}).status_code == 200
    totaux = {_heure(d["debut"]): (d["nb_disponibles"], d["tantiemes_disponibles"])
              for d in _debuts(_sondage(client, token_a, ag["id"]))}
    # Marie a deux lots : une personne, 300 + 200 = 500 ‰.
    assert totaux == {"16:00": (1, 500)}

    assert _repondre(client, t_paul, ag["id"], {pid: [("16:00", "17:00"), ("17:00", "18:00")]}).status_code == 200
    totaux = {_heure(d["debut"]): (d["nb_disponibles"], d["tantiemes_disponibles"])
              for d in _debuts(_sondage(client, token_a, ag["id"]))}
    assert totaux["16:00"] == (2, 900)
    assert totaux["17:00"] == (1, 400)

    assert _repondre(client, t_marie, ag["id"], {pid: []}).status_code == 200
    totaux = {_heure(d["debut"]): (d["nb_disponibles"], d["tantiemes_disponibles"])
              for d in _debuts(_sondage(client, token_a, ag["id"]))}
    assert totaux == {"16:00": (1, 400), "17:00": (1, 400)}


def test_departage_personnes_puis_tantiemes_puis_plus_tot(client, db, copro_a, syndic_a, token_a):
    marie, paul = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    t_marie, t_paul = create_access_token(marie.id, copro_a.id), create_access_token(paul.id, copro_a.id)

    # 1) même nombre de personnes : les tantièmes départagent — Marie (500 ‰) à 16 h bat Paul (400 ‰) à 17 h.
    _repondre(client, t_marie, ag["id"], {pid: [("16:00", "17:00")]})
    _repondre(client, t_paul, ag["id"], {pid: [("17:00", "18:00")]})
    s = _sondage(client, token_a, ag["id"])
    assert [_heure(d["debut"]) for d in _debuts(s) if d["meilleur"]] == ["16:00"]

    # 2) le nombre de personnes passe avant les tantièmes : Paul + le syndic (2 personnes, 500 ‰) à 17 h
    #    battent Marie seule (1 personne, 500 ‰) à 16 h.
    _repondre(client, token_a, ag["id"], {pid: [("17:00", "18:00")]})
    s = _sondage(client, token_a, ag["id"])
    assert [_heure(d["debut"]) for d in _debuts(s) if d["meilleur"]] == ["17:00"]

    # 3) égalité parfaite (2 personnes, 900 ‰ à 16 h et à 17 h, deux intervalles par personne) :
    #    le plus tôt gagne.
    _repondre(client, token_a, ag["id"], {pid: []})
    for t in (t_marie, t_paul):
        _repondre(client, t, ag["id"], {pid: [("16:00", "17:00"), ("17:00", "18:00")]})
    s = _sondage(client, token_a, ag["id"])
    debuts = _debuts(s)
    assert [(d["nb_disponibles"], d["tantiemes_disponibles"]) for d in debuts] == [(2, 900), (2, 900)]
    assert _heure(debuts[0]["debut"]) == "16:00" and debuts[0]["meilleur"] and not debuts[1]["meilleur"]


def test_meilleur_debut_par_proposition(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a, propositions=[
        {"date": JOUR, "heure_debut": "16:00", "heure_fin": "19:00"},
        {"date": JOUR_PLUS_2, "heure_debut": "16:00", "heure_fin": "19:00"},
    ], duree=60)
    p1, p2 = [p["id"] for p in _sondage(client, token_a, ag["id"])["propositions"]]
    t_marie = create_access_token(marie.id, copro_a.id)
    # Disponible sur la première seulement, à partir de 18 h.
    assert _repondre(client, t_marie, ag["id"], {p1: [("18:00", "19:00")], p2: []}).status_code == 200
    s = _sondage(client, token_a, ag["id"])
    assert [_heure(d["debut"]) for d in _debuts(s, 0) if d["meilleur"]] == ["18:00"]
    assert not any(d["meilleur"] for d in _debuts(s, 1))


def test_aucun_meilleur_debut_sans_reponse(client, token_a):
    ag = _creer(client, token_a)
    assert not any(d["meilleur"] for d in _debuts(_sondage(client, token_a, ag["id"])))


def test_duree_estimee_modifiable_avant_reponse_puis_409(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    r = client.put(f"/api/ag/{ag['id']}/sondage/duree", json={"duree_minutes": 90}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["duree_minutes"] == 90
    assert _heure(_debuts(r.json())[0]["fin"]) == "17:30"
    # Une plage plus courte que la nouvelle durée est refusée.
    r = client.post(f"/api/ag/{ag['id']}/sondage/propositions",
                    json={"date": JOUR_PLUS_1, "heure_debut": "10:00", "heure_fin": "11:00"},
                    headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "au moins aussi longue que la durée estimée" in r.json()["detail"]
    # Une réponse reçue fige la durée.
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    assert _repondre(client, create_access_token(marie.id, copro_a.id), ag["id"],
                     {pid: [("16:00", "17:30")]}).status_code == 200
    r = client.put(f"/api/ag/{ag['id']}/sondage/duree", json={"duree_minutes": 60}, headers=auth(token_a))
    assert r.status_code == 409, r.text


# ------------------------------------------------------------------ validation
def test_validation_debut_candidat_fixe_la_date_et_clot_le_sondage(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    t_marie = create_access_token(marie.id, copro_a.id)
    assert _repondre(client, t_marie, ag["id"], {pid: [("17:30", "19:00")]}).status_code == 200

    # Un début hors des candidats (17h45 n'est ni le début de la plage ni celui d'un intervalle) est refusé.
    r = client.post(f"/api/ag/{ag['id']}/sondage/valider",
                    json={"proposition_id": pid, "debut": f"{JOUR}T17:45:00"}, headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "début possible" in r.json()["detail"]
    # Un début candidat sans personne disponible reste retenable : le syndic décide.
    r = client.post(f"/api/ag/{ag['id']}/sondage/valider",
                    json={"proposition_id": pid, "debut": f"{JOUR}T16:00:00"}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["date"] == JOUR and out["heure"] == "16:00"
    assert out["statut"] == "projet"                 # le syndic convoque ensuite (décision de Fred)
    assert out["sondage"]["statut"] == "clos"
    assert out["sondage"]["debut_retenu"].startswith(f"{JOUR}T16:00")
    db.expire_all()
    row = db.query(AgSondage).filter(AgSondage.ag_id == ag["id"]).one()
    assert row.valide_le is not None and row.debut_retenu == datetime.fromisoformat(f"{JOUR}T16:00:00")

    assert client.post(f"/api/ag/{ag['id']}/sondage/valider",
                       json={"proposition_id": pid, "debut": f"{JOUR}T17:30:00"},
                       headers=auth(token_a)).status_code == 409
    r = _repondre(client, t_marie, ag["id"], {pid: [("17:30", "19:00")]})
    assert r.status_code == 422 and "clos" in r.json()["detail"]


def test_validation_debut_du_meilleur_candidat(client, db, copro_a, syndic_a, token_a):
    """17h30 retenu (exemple de Fred) : la date et l'heure de l'AG sont celles du début candidat."""
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    _repondre(client, create_access_token(marie.id, copro_a.id), ag["id"], {pid: [("17:30", "19:00")]})
    r = client.post(f"/api/ag/{ag['id']}/sondage/valider",
                    json={"proposition_id": pid, "debut": f"{JOUR}T17:30:00"}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert (r.json()["date"], r.json()["heure"]) == (JOUR, "17:30")
    assert r.json()["sondage"]["debut_retenu"].startswith(f"{JOUR}T17:30")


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

    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    client.post(f"/api/ag/{ag['id']}/sondage/valider",
                json={"proposition_id": pid, "debut": f"{JOUR}T16:00:00"}, headers=auth(token_a))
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
    marie, _ = _immeuble(db, copro_a, syndic_a)
    sans_lot = _make_membre(db, "sanslot@exemple.fr", copro_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    t_sans = create_access_token(sans_lot.id, copro_a.id)
    t_marie = create_access_token(marie.id, copro_a.id)

    assert _repondre(client, t_sans, ag["id"], {pid: [("16:00", "17:00")]}).status_code == 403   # aucun lot
    assert client.post(f"/api/ag/{ag['id']}/sondage/valider",
                       json={"proposition_id": pid, "debut": f"{JOUR}T16:00:00"},
                       headers=auth(t_marie)).status_code == 403                                # pas syndic
    assert client.put(f"/api/ag/{ag['id']}/sondage/duree", json={"duree_minutes": 90},
                      headers=auth(t_marie)).status_code == 403
    assert client.get(f"/api/ag/{ag['id']}/sondage", headers=auth(token_b)).status_code == 404
    assert _repondre(client, token_b, ag["id"], {pid: [("16:00", "17:00")]}).status_code == 404
    assert client.post(f"/api/ag/{ag['id']}/sondage/valider",
                       json={"proposition_id": pid, "debut": f"{JOUR}T16:00:00"},
                       headers=auth(token_b)).status_code == 404
    assert client.post(f"/api/ag/{ag['id']}/sondage/propositions",
                       json={"date": JOUR_PLUS_1, "heure_debut": "10:00", "heure_fin": "11:00"},
                       headers=auth(token_b)).status_code == 404
    # Le syndic propriétaire d'un lot répond comme les autres.
    assert _repondre(client, token_a, ag["id"], {pid: [("16:00", "17:00")]}).status_code == 200


def test_suppression_ag_supprime_le_sondage(client, db, copro_a, syndic_a, token_a):
    marie, _ = _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    assert _repondre(client, create_access_token(marie.id, copro_a.id), ag["id"],
                     {pid: [("16:00", "17:00")]}).status_code == 200
    assert db.query(AgSondageDisponibilite).count() == 1

    assert client.delete(f"/api/ag/{ag['id']}", headers=auth(token_a)).status_code == 200
    db.expire_all()
    assert db.get(AG, ag["id"]) is None
    for modele in (AgSondage, AgSondageProposition, AgSondageDisponibilite):
        assert db.query(modele).count() == 0, modele


# ------------------------------------------------------------------ propositions
def test_propositions_modifiables_sans_reponse_puis_409(client, db, copro_a, syndic_a, token_a):
    _immeuble(db, copro_a, syndic_a)
    ag = _creer(client, token_a)
    r = client.post(f"/api/ag/{ag['id']}/sondage/propositions",
                    json={"date": JOUR_PLUS_1, "heure_debut": "10:00", "heure_fin": "12:00"},
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert len(r.json()["propositions"]) == 2
    pid = r.json()["propositions"][-1]["id"]

    r = client.put(f"/api/sondage-propositions/{pid}",
                   json={"date": JOUR_PLUS_1, "heure_debut": "09:00", "heure_fin": "11:00"},
                   headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert [d["debut"] for d in r.json()["propositions"][-1]["debuts"]] == [f"{JOUR_PLUS_1}T09:00:00"]

    # Une plage identique à une autre est refusée.
    assert client.post(f"/api/ag/{ag['id']}/sondage/propositions",
                       json={"date": JOUR, "heure_debut": "16:00", "heure_fin": "19:00"},
                       headers=auth(token_a)).status_code == 409

    r = client.delete(f"/api/sondage-propositions/{pid}", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert len(r.json()["propositions"]) == 1
    pid = r.json()["propositions"][0]["id"]

    # Première réponse : les propositions et la durée sont figées (409 sur ajout, modification, suppression).
    assert _repondre(client, token_a, ag["id"], {pid: [("16:00", "17:00")]}).status_code == 200
    assert client.post(f"/api/ag/{ag['id']}/sondage/propositions",
                       json={"date": JOUR_PLUS_2, "heure_debut": "09:00", "heure_fin": "10:00"},
                       headers=auth(token_a)).status_code == 409
    assert client.put(f"/api/sondage-propositions/{pid}",
                      json={"date": JOUR, "heure_debut": "17:00", "heure_fin": "19:00"},
                      headers=auth(token_a)).status_code == 409
    assert client.delete(f"/api/sondage-propositions/{pid}", headers=auth(token_a)).status_code == 409
    assert client.put(f"/api/ag/{ag['id']}/sondage/duree", json={"duree_minutes": 90},
                      headers=auth(token_a)).status_code == 409


def test_derniere_proposition_non_supprimable(client, token_a):
    ag = _creer(client, token_a)
    pid = _sondage(client, token_a, ag["id"])["propositions"][0]["id"]
    r = client.delete(f"/api/sondage-propositions/{pid}", headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert len(_sondage(client, token_a, ag["id"])["propositions"]) == 1


# ------------------------------------------------------------------ migration
def test_migration_convertit_les_creneaux_en_intervalles(tmp_path):
    """Les réponses d'un sondage à créneaux deviennent des intervalles, créneaux contigus fusionnés."""
    from alembic import command
    from sqlalchemy import create_engine, inspect, text

    from app import demarrage

    url = f"sqlite:///{tmp_path / 'migration.db'}"
    cfg = demarrage.config_alembic(url)
    command.upgrade(cfg, "b4c7d9e1f2a3")
    moteur = create_engine(url)
    with moteur.begin() as c:
        c.execute(text("INSERT INTO coproprietes (id, nom) VALUES (1, 'Copro')"))
        c.execute(text("INSERT INTO users (id, email, password_hash, nom) VALUES "
                       "(1, 'marie@exemple.fr', 'x', 'Marie'), (2, 'paul@exemple.fr', 'x', 'Paul')"))
        c.execute(text("INSERT INTO ags (id, copropriete_id, mode_date) VALUES (1, 1, 'sondage')"))
        c.execute(text("INSERT INTO ag_sondages (id, ag_id, date_limite, statut, cree_le) VALUES "
                       "(1, 1, '2027-01-01 12:00:00', 'ouvert', '2026-12-01 12:00:00')"))
        c.execute(text("INSERT INTO ag_sondage_propositions (id, sondage_id, date, heure_debut, heure_fin, ordre) "
                       "VALUES (1, 1, :jour, '16:00', '19:00', 0)"), {"jour": JOUR})
        for i, h in enumerate((16, 17, 18), start=1):
            c.execute(text("INSERT INTO ag_sondage_creneaux (id, proposition_id, debut, fin) "
                           "VALUES (:i, 1, :d, :f)"),
                      {"i": i, "d": f"{JOUR} {h}:00:00", "f": f"{JOUR} {h + 1}:00:00"})
        # Marie : 16h, 17h et 18h (trois créneaux contigus) ; Paul : 17h et 18h.
        for i in (1, 2, 3):
            c.execute(text("INSERT INTO ag_sondage_reponses (creneau_id, personne_id, repondu_le) "
                           "VALUES (:i, 1, '2026-12-02 10:00:00')"), {"i": i})
        for i in (2, 3):
            c.execute(text("INSERT INTO ag_sondage_reponses (creneau_id, personne_id, repondu_le) "
                           "VALUES (:i, 2, '2026-12-02 11:00:00')"), {"i": i})
        c.execute(text("UPDATE ag_sondages SET creneau_retenu_id = 2 WHERE id = 1"))

    command.upgrade(cfg, "head")
    tables = inspect(create_engine(url)).get_table_names()
    assert "ag_sondage_creneaux" not in tables and "ag_sondage_reponses" not in tables
    assert "ag_sondage_disponibilites" in tables
    with moteur.begin() as c:
        lignes = c.execute(text("SELECT personne_id, debut, fin FROM ag_sondage_disponibilites "
                                "ORDER BY personne_id")).all()
        duree, retenu = c.execute(text("SELECT duree_minutes, debut_retenu FROM ag_sondages")).one()
    assert [(r[0], datetime.fromisoformat(str(r[1])), datetime.fromisoformat(str(r[2]))) for r in lignes] == [
        (1, datetime.fromisoformat(f"{JOUR}T16:00:00"), datetime.fromisoformat(f"{JOUR}T19:00:00")),
        (2, datetime.fromisoformat(f"{JOUR}T17:00:00"), datetime.fromisoformat(f"{JOUR}T19:00:00")),
    ]
    assert duree == 60
    assert datetime.fromisoformat(str(retenu)) == datetime.fromisoformat(f"{JOUR}T17:00:00")

    # Retour arrière : les créneaux d'une heure et leurs réponses sont reconstruits.
    command.downgrade(cfg, "b4c7d9e1f2a3")
    with moteur.begin() as c:
        assert c.execute(text("SELECT COUNT(*) FROM ag_sondage_creneaux")).scalar() == 3
        assert c.execute(text("SELECT COUNT(*) FROM ag_sondage_reponses")).scalar() == 5
        assert c.execute(text("SELECT creneau_retenu_id FROM ag_sondages WHERE id = 1")).scalar() == 2
    command.upgrade(cfg, "head")
