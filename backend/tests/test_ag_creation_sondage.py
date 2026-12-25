"""Création d'une AG en sondage de dates : la séquence exacte du formulaire (tâche 114).

Le front (frontend/src/pages/Ag.tsx, AgModal.save) envoie, dans cet ordre :
1. GET /api/ag/modele-annuelle?jour=<date> — au montage du formulaire, en mode « date fixe » ;
2. POST /api/ag — l'AG en mode « sondage », avec ses propositions ;
3. POST /api/ag/{id}/resolutions-types — les résolutions types pré-cochées, quand le type est « annuelle » ;
4. GET /api/ag — rechargement de la page après « Créer ».

La date de l'AG est forcément vide en mode sondage : aucune de ces requêtes ne doit réclamer une date fixée.
Les gardes de date restent en place là où elles ont un sens (convocation, PV, présences, correspondance,
notifications du PV, vote en ligne) : ces tests le vérifient aussi.
"""
from datetime import date, datetime, timedelta

import pytest

from app.core.security import create_access_token
from app.models.ag import AG, Resolution
from app.routes import ag as routes_ag
from tests.conftest import _make_membre, auth

JOUR = date.today()
DEMAIN = JOUR + timedelta(days=1)


@pytest.fixture()
def envois(monkeypatch):
    boite = []
    monkeypatch.setattr(routes_ag, "envoyer_email", lambda copro, dest, sujet, corps: boite.append((dest, corps)))
    return boite


def _corps_sondage(propositions=None, rappel_jours=21):
    """Corps envoyé par AgModal.save en mode sondage (les champs « commun » du formulaire)."""
    return {
        "type_ag": "annuelle",
        "lieu": "",
        "notes": "",
        "rappel_jours": rappel_jours,
        "lien_visio": "",
        "statut": "projet",
        "mode_date": "sondage",
        "sondage": {
            "date_limite": (datetime.now() + timedelta(days=14)).replace(second=0, microsecond=0).isoformat(),
            "duree_minutes": 60,
            "propositions": propositions or [
                {"date": str(JOUR + timedelta(days=7)), "heure_debut": "16:00", "heure_fin": "19:00"},
                {"date": str(JOUR + timedelta(days=8)), "heure_debut": "17:00", "heure_fin": "20:00"},
                {"date": str(JOUR + timedelta(days=9)), "heure_debut": "18:00", "heure_fin": "21:00"},
            ],
        },
    }


def _creer_sondage(client, token, **kw):
    r = client.post("/api/ag", json=_corps_sondage(**kw), headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _codes_precoches(client, token, jour: date) -> list[str]:
    r = client.get(f"/api/ag/modele-annuelle?jour={jour}", headers=auth(token))
    assert r.status_code == 200, r.text
    return [m["code"] for m in r.json() if m["coche"]]


def _libelles_precoches(client, token, jour: date) -> list[str]:
    r = client.get(f"/api/ag/modele-annuelle?jour={jour}", headers=auth(token))
    assert r.status_code == 200, r.text
    return [m["libelle"] for m in r.json() if m["coche"]]


# ------------------------------------------------------------------ la séquence du formulaire
@pytest.mark.parametrize("jour", [date(2026, 12, 25), date(2026, 6, 15)])
def test_creation_ag_sondage_annuelle_comme_le_front(client, db, copro_a, syndic_a, token_a, jour):
    """Créer une AG annuelle en sondage, puis ses résolutions types : le parcours du bouton « Créer ».

    Avant correction, la 3e requête répond 422 « La date de l'AG n'est pas fixée : validez un début du
    sondage avant de continuer. » et le syndic voit ce message alors qu'il n'a rien demandé de tel.

    Le modèle de résolutions types suit la date de l'AG (premier jour proposé au sondage), pas le jour
    d'ouverture du formulaire : entre le 25 et le 31 décembre, les plages J+7 à J+9 tombent l'année
    suivante et les libellés portent les exercices de cette année-là. Attendu calculé sur `jour_ag`.
    """
    propositions = [
        {"date": str(jour + timedelta(days=7)), "heure_debut": "16:00", "heure_fin": "19:00"},
        {"date": str(jour + timedelta(days=8)), "heure_debut": "17:00", "heure_fin": "20:00"},
        {"date": str(jour + timedelta(days=9)), "heure_debut": "18:00", "heure_fin": "21:00"},
    ]
    jour_ag = min(date.fromisoformat(p["date"]) for p in propositions)
    codes = _codes_precoches(client, token_a, jour_ag)       # 1. le modèle de l'AG, pré-coché
    assert codes, "le modèle annuel doit proposer au moins une résolution pré-cochée"

    ag = _creer_sondage(client, token_a, propositions=propositions)   # 2. POST /api/ag
    assert ag["date"] is None and ag["mode_date"] == "sondage" and ag["statut"] == "projet"

    r = client.post(f"/api/ag/{ag['id']}/resolutions-types", json={"codes": codes}, headers=auth(token_a))
    assert r.status_code == 200, r.text                       # 3. POST /api/ag/{id}/resolutions-types
    assert [x["libelle"] for x in r.json()] == _libelles_precoches(client, token_a, jour_ag)   # ordre du modèle

    liste = client.get("/api/ag", headers=auth(token_a))      # 4. rechargement de la page
    assert liste.status_code == 200
    ag2 = next(a for a in liste.json() if a["id"] == ag["id"])
    assert ag2["date"] is None                               # la date reste à fixer
    assert ag2["sondage"]["statut"] == "ouvert" and len(ag2["sondage"]) >= 1
    assert len(ag2["resolutions"]) == len(codes)             # l'ordre du jour est prêt
    assert [x["numero"] for x in ag2["resolutions"]] == list(range(1, len(codes) + 1))

    s = client.get(f"/api/ag/{ag['id']}/sondage", headers=auth(token_a))
    assert s.status_code == 200 and len(s.json()["propositions"]) == 3
    db.expire_all()
    assert db.query(AG).filter(AG.id == ag["id"]).one().date is None


def test_resolutions_types_suivent_le_premier_jour_propose(client, db, copro_a, syndic_a, token_a):
    """Sans date d'AG, les résolutions types se calculent sur le premier jour proposé au sondage.

    L'AG se tiendra dans les plages proposées : l'exercice écoulé est celui de cette année-là, pas celui
    de l'année où le syndic prépare le sondage. Ici l'exercice 2027 n'existe pas : seul 2026 (année de la
    première proposition) permet d'approuver des comptes ; un calcul sur l'année en cours échouerait aussi.
    """
    annee = JOUR.year + 1
    ex = client.post("/api/exercices", json={"annee": annee - 1}, headers=auth(token_a))
    assert ex.status_code == 200, ex.text
    ex_id = ex.json()["id"]
    ag = _creer_sondage(client, token_a, propositions=[
        {"date": f"{annee}-01-15", "heure_debut": "16:00", "heure_fin": "19:00"}])
    r = client.post(f"/api/ag/{ag['id']}/resolutions-types", json={"codes": ["comptes"]}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    db.expire_all()
    comptes = db.query(Resolution).filter(Resolution.ag_id == ag["id"],
                                          Resolution.nature == "approbation_comptes").one()
    assert comptes.exercice_id == ex_id


def test_ag_sondage_extraordinaire_sans_resolutions_types(client, token_a):
    """Une AG extraordinaire en sondage se crée sans modèle annuel : aucune requête de résolutions types."""
    corps = _corps_sondage()
    corps["type_ag"] = "extraordinaire"
    r = client.post("/api/ag", json=corps, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["date"] is None and r.json()["resolutions"] == []


# ------------------------------------------------------------------ modificaton, ouverture de la page
def test_modifier_une_ag_en_sondage_ne_declenche_pas_la_garde(client, token_a):
    """Changer le lieu ou le rappel d'une AG en sondage : PUT sans date, accepté, la date reste vide."""
    ag = _creer_sondage(client, token_a)
    r = client.put(f"/api/ag/{ag['id']}", json={
        "type_ag": "annuelle", "lieu": "Salle des fêtes", "notes": "préparation", "rappel_jours": 30,
        "lien_visio": "", "date": None, "heure": "", "statut": "projet",
    }, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["lieu"] == "Salle des fêtes" and r.json()["date"] is None
    assert r.json()["sondage"]["statut"] == "ouvert"


def test_ouverture_de_la_page_ag_sondage_sans_garde(client, db, copro_a, syndic_a, token_a):
    """La page AG charge la liste, le sondage, les présences, la réponse et les invitations : rien n'exige de date."""
    ag = _creer_sondage(client, token_a)
    marie = _make_membre(db, "marie114@exemple.fr", copro_a)
    t_marie = create_access_token(marie.id, copro_a.id)
    for chemin in (f"/api/ag/{ag['id']}/sondage", f"/api/ag/{ag['id']}/presences",
                   f"/api/ag/{ag['id']}/invitations"):
        r = client.get(chemin, headers=auth(token_a))
        assert r.status_code == 200, f"{chemin} : {r.text}"
    r = client.get(f"/api/ag/{ag['id']}/ma-reponse", headers=auth(t_marie))
    assert r.status_code == 200, r.text


def test_convoquer_une_ag_en_sondage_sans_date_refuse(client, token_a):
    """La garde garde son sens : on ne convoque pas une AG sans date (statut « convoquée »)."""
    ag = _creer_sondage(client, token_a)
    r = client.put(f"/api/ag/{ag['id']}", json={
        "type_ag": "annuelle", "lieu": "", "notes": "", "rappel_jours": 21, "lien_visio": "",
        "date": None, "heure": "", "statut": "convoquee",
    }, headers=auth(token_a))
    assert r.status_code == 422 and "n'est pas fixée" in r.json()["detail"]


# ------------------------------------------------------------------ gardes conservées, rappels
def test_gardes_de_date_conservees_sur_une_ag_en_sondage(client, token_a, envois):
    """Convocation, PV, présences, correspondance, notifications, vote en ligne : toujours 422 sans date.

    Les résolutions types ajoutées à l'AG ne doivent pas ouvrir ces routes : la garde n'est pas contournée.
    """
    ag = _creer_sondage(client, token_a)
    codes = _codes_precoches(client, token_a, JOUR)
    assert client.post(f"/api/ag/{ag['id']}/resolutions-types",
                       json={"codes": codes}, headers=auth(token_a)).status_code == 200
    for methode, chemin in (("post", f"/api/ag/{ag['id']}/invitations"),
                            ("get", f"/api/ag/{ag['id']}/pv"),
                            ("post", f"/api/ag/{ag['id']}/pv/envoyer"),
                            ("get", f"/api/ag/{ag['id']}/feuille-presence"),
                            ("get", f"/api/ag/{ag['id']}/formulaires-correspondance.pdf"),
                            ("get", f"/api/ag/{ag['id']}/correspondance"),
                            ("get", f"/api/ag/{ag['id']}/notifications-pv")):
        r = getattr(client, methode)(chemin, headers=auth(token_a))
        assert r.status_code == 422, f"{chemin} : {r.status_code} {r.text}"
        assert "n'est pas fixée" in r.json()["detail"], chemin
    assert envois == []


def test_rappels_automatiques_ignorent_une_ag_en_sondage(client, db, token_a, envois):
    """Le job de rappels filtre les AG sans date : aucune convocation ne part, aucune exception."""
    from app.services.rappels_ag import run_rappels_ag
    ag = _creer_sondage(client, token_a, rappel_jours=21)
    stats = run_rappels_ag(db)
    assert stats["ag_rappel"] == 0 and stats["convocations"] == 0 and envois == []
    db.expire_all()
    assert db.query(AG).filter(AG.id == ag["id"]).one().convocation_envoyee is not True
