"""Mises à jour : comparaison de versions, vérification GitHub (ETag, erreurs),
droits (admin d'instance uniquement), demande d'application et mode bureau."""
import pytest

from app.core.config import get_settings
from app.services import updates
from tests.conftest import auth

REL = [
    {"tag_name": "2026.10.003", "draft": False, "prerelease": False, "published_at": "2026-10-25",
     "html_url": "https://x/3", "body": "## 2026.10.003\n- correctif PV"},
    {"tag_name": "2026.10.002", "draft": False, "prerelease": False, "published_at": "2026-10-22",
     "html_url": "https://x/2", "body": "## 2026.10.002\n- nouveauté"},
    {"tag_name": "2026.10.001", "draft": False, "prerelease": False, "published_at": "2026-10-20",
     "html_url": "https://x/1", "body": "## 2026.10.001"},
    {"tag_name": "2026.10.004", "draft": True, "prerelease": False, "body": "brouillon"},
    {"tag_name": "v1.2.0", "draft": False, "prerelease": False, "body": "format non conforme"},
]


@pytest.fixture(autouse=True)
def _isoler(tmp_path, monkeypatch):
    """Dossier partagé jetable, version installée fixée, admin d'instance = syndic A."""
    s = get_settings()
    monkeypatch.setattr(s, "update_dir", str(tmp_path / "updates"))
    monkeypatch.setattr(s, "update_mode", "server")
    monkeypatch.setattr(updates, "VERSION", "2026.10.001")


def _github(monkeypatch, code=200, data=REL, etag='"abc"', exc=None, images=None, image_exc=None):
    appels = []

    def fake(prev_etag=""):
        appels.append(prev_etag)
        if exc:
            raise exc
        return code, data, etag
    monkeypatch.setattr(updates, "_fetch_releases", fake)
    _images(monkeypatch, existantes=images, exc=image_exc)
    return appels


def _images(monkeypatch, existantes=None, exc=None):
    """Simule ghcr.io : `existantes` = versions dont l'image existe (None = toutes)."""
    vues = []

    def fake(version):
        vues.append(version)
        if exc:
            raise exc
        return existantes is None or version in existantes
    monkeypatch.setattr(updates, "image_existe", fake)
    return vues


def test_vtuple_ordonne_versions_et_correctifs():
    assert updates.vtuple("2026.10.002") > updates.vtuple("2026.10.001-c5")
    assert updates.vtuple("2026.10.001-c2") > updates.vtuple("2026.10.001")
    assert updates.vtuple("2026.11.001") > updates.vtuple("2026.10.999")


def test_check_liste_les_changements_et_ignore_brouillons(monkeypatch):
    _github(monkeypatch)
    st = updates.run_check()
    assert st["available"] is True
    assert st["latest"]["version"] == "2026.10.003"
    assert [c["version"] for c in st["changes"]] == ["2026.10.003", "2026.10.002"]
    assert "correctif PV" in st["changes"][0]["notes"]
    assert st["check"]["error"] == ""


def test_check_304_reutilise_le_cache_et_envoie_l_etag(monkeypatch):
    _github(monkeypatch)
    updates.run_check()
    appels = _github(monkeypatch, code=304, data=[])
    st = updates.run_check()
    assert appels == ['"abc"']                       # If-None-Match envoyé
    assert st["latest"]["version"] == "2026.10.003"  # cache conservé


def test_check_erreur_reseau_notee_sans_planter(monkeypatch):
    _github(monkeypatch, exc=OSError("réseau indisponible"))
    st = updates.run_check()
    assert "réseau indisponible" in st["check"]["error"]
    assert st["available"] is False


# ---------------------------------------------------------------- image GHCR (tâche 124b)
def test_image_absente_propose_la_version_precedente(monkeypatch):
    _github(monkeypatch, images={"2026.10.002"})        # 2026.10.003 : image supprimée
    st = updates.run_check()
    assert st["available"] is True
    assert st["latest"]["version"] == "2026.10.002"
    assert [c["version"] for c in st["changes"]] == ["2026.10.002"]


def test_aucune_image_rien_n_est_propose(monkeypatch):
    _github(monkeypatch, images=set())
    st = updates.run_check()
    assert st["available"] is False
    assert st["latest"] is None


def test_ghcr_injoignable_erreur_et_rien_propose(monkeypatch):
    _github(monkeypatch, image_exc=OSError("ghcr.io injoignable"))
    st = updates.run_check()
    assert st["available"] is False
    assert st["latest"] is None
    assert "ghcr.io injoignable" in st["check"]["error"]


def test_images_verifiees_au_plus_trois_candidates(monkeypatch):
    data = [{"tag_name": f"2026.10.00{i}", "draft": False, "prerelease": False,
             "published_at": "2026-10-20", "html_url": "", "body": ""} for i in range(5, 0, -1)]
    monkeypatch.setattr(updates, "_fetch_releases", lambda prev="": (200, data, '"x"'))
    vues = _images(monkeypatch, existantes=set())
    st = updates.run_check()
    assert vues == ["2026.10.005", "2026.10.004", "2026.10.003"]
    assert st["available"] is False
    assert st["latest"] is None


def test_cas_normal_inchange(monkeypatch):
    _github(monkeypatch)                                # toutes les images existent
    st = updates.run_check()
    assert st["latest"]["version"] == "2026.10.003"
    assert [c["version"] for c in st["changes"]] == ["2026.10.003", "2026.10.002"]
    assert st["check"]["error"] == ""


def test_check_304_reverifie_l_image_supprimee(monkeypatch):
    _github(monkeypatch)
    updates.run_check()
    _github(monkeypatch, code=304, data=[], images=set())   # release inchangée, image 003 supprimée
    st = updates.run_check()
    assert st["latest"] is None and st["available"] is False


def test_reference_image_deduite_du_depot(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "update_image", "")
    assert updates._image_ref() == "ghcr.io/lostinthebugs/proprietas"
    monkeypatch.setattr(s, "update_image", "ghcr.io/exemple/copro")
    assert updates._image_ref() == "ghcr.io/exemple/copro"


@pytest.fixture(autouse=True)
def _admin_a(db, syndic_a):
    """Le syndic A est administrateur de l'instance (case cochée dans l'application)."""
    syndic_a.is_instance_admin = True
    db.commit()


def test_routes_reservees_a_l_admin_d_instance(client, token_a, token_b):
    assert client.get("/api/admin/updates", headers=auth(token_b)).status_code == 403
    assert client.get("/api/admin/updates", headers=auth(token_a)).status_code == 200
    assert client.get("/api/updates/me", headers=auth(token_a)).json() == {"instance_admin": True}
    assert client.get("/api/updates/me", headers=auth(token_b)).json() == {"instance_admin": False}


def test_version_publique(client):
    r = client.get("/api/version")
    assert r.status_code == 200 and "version" in r.json()


def test_appliquer_depose_une_demande_unique(client, token_a, monkeypatch):
    _github(monkeypatch)
    client.post("/api/admin/updates/check", headers=auth(token_a))
    r = client.post("/api/admin/updates/apply", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["request"]["version"] == "2026.10.003"
    assert r.json()["request"]["by"] == "syndic.a@test.fr"
    assert client.post("/api/admin/updates/apply", headers=auth(token_a)).status_code == 409
    r = client.delete("/api/admin/updates/request", headers=auth(token_a))
    assert r.json()["request"] is None


def test_appliquer_refuse_si_deja_a_jour(client, token_a, monkeypatch):
    _github(monkeypatch, data=[REL[2]])
    client.post("/api/admin/updates/check", headers=auth(token_a))
    assert client.post("/api/admin/updates/apply", headers=auth(token_a)).status_code == 400


def test_mode_bureau_notifie_mais_n_applique_pas(client, token_a, monkeypatch):
    monkeypatch.setattr(get_settings(), "update_mode", "desktop")
    _github(monkeypatch)
    st = client.post("/api/admin/updates/check", headers=auth(token_a)).json()
    assert st["available"] is True
    assert client.post("/api/admin/updates/apply", headers=auth(token_a)).status_code == 400


def test_reglages_valides_et_bornes(client, token_a):
    r = client.put("/api/admin/updates/settings", headers=auth(token_a),
                   json={"check_interval_s": 21600, "auto_apply": True})
    assert r.json()["settings"] == {"check_interval_s": 21600, "auto_apply": True, "ignorer_auto": ""}
    r = client.put("/api/admin/updates/settings", headers=auth(token_a), json={"check_interval_s": 60})
    assert r.status_code == 400


def test_tick_auto_apply_depose_la_demande(monkeypatch):
    _github(monkeypatch)
    updates.write_settings({"auto_apply": True})
    updates.tick()
    assert updates.state()["request"]["version"] == "2026.10.003"


def test_tick_sans_auto_apply_ne_demande_rien(monkeypatch):
    _github(monkeypatch)
    updates.tick()
    st = updates.state()
    assert st["available"] is True and st["request"] is None


def test_bureau_le_syndic_local_est_admin(client, token_a, token_b, monkeypatch):
    monkeypatch.setattr(get_settings(), "update_mode", "desktop")
    assert client.get("/api/updates/me", headers=auth(token_b)).json() == {"instance_admin": True}


# ---------------------------------------------------------------- tâche 42 : deux versions
def _precedente(version="2026.09.010", **autres):
    import json
    from pathlib import Path
    d = Path(get_settings().update_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "update-applier.json").write_text(json.dumps(
        {"seen_at": 1, "result": "ok", "precedente": {"version": version, "image": True, "octets": 304000000, **autres}}))


def test_etat_indique_la_version_precedente(client, token_a):
    assert client.get("/api/admin/updates", headers=auth(token_a)).json()["applier"]["precedente"] is None
    _precedente()
    p = client.get("/api/admin/updates", headers=auth(token_a)).json()["applier"]["precedente"]
    assert p == {"version": "2026.09.010", "image": True, "octets": 304000000}
    _precedente("2026.10.001")                          # = version installée : rien à proposer
    assert client.get("/api/admin/updates", headers=auth(token_a)).json()["applier"]["precedente"] is None


@pytest.mark.parametrize("route, action", [("rollback", "rollback"), ("oublier-precedente", "oublier_precedente")])
def test_demandes_sur_la_version_precedente(client, token_a, token_b, route, action):
    url = f"/api/admin/updates/{route}"
    assert client.post(url, headers=auth(token_a)).status_code == 400        # rien de conservé
    _precedente()
    assert client.post(url, headers=auth(token_b)).status_code == 403        # pas administrateur
    r = client.post(url, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["request"] == {**r.json()["request"], "version": "2026.09.010", "action": action}
    assert client.post(url, headers=auth(token_a)).status_code == 409        # une demande à la fois


def test_action_de_demande_validee():
    with pytest.raises(ValueError):
        updates.write_request("2026.10.002", "x", "rm -rf")


# ---------------------------------------------------------------- tâche 43 : retour arrière et automatique
# Cas réel (ionos01, 09/11/2026) : retour arrière 2026.11.014 → 2026.11.013, puis 3 minutes plus tard
# l'application automatique a réinstallé 2026.11.014.

def test_retour_arriere_suspend_l_automatique_pour_la_version_quittee(client, token_a, monkeypatch):
    _github(monkeypatch)                               # dernière : 2026.10.003 ; installée : 2026.10.001
    monkeypatch.setattr(updates, "VERSION", "2026.10.003")
    monkeypatch.setattr("app.routes.updates.VERSION", "2026.10.003")
    _precedente("2026.10.002")
    client.put("/api/admin/updates/settings", json={"auto_apply": True}, headers=auth(token_a))
    assert client.post("/api/admin/updates/rollback", headers=auth(token_a)).status_code == 200
    assert updates.read_settings()["ignorer_auto"] == "2026.10.003"
    # L'applicateur a fait le retour arrière : 2026.10.002 est en service, la demande est traitée.
    updates.cancel_request()
    monkeypatch.setattr(updates, "VERSION", "2026.10.002")
    updates.tick()
    assert updates.state()["request"] is None          # 2026.10.003 n'est pas réinstallée


def test_l_automatique_reprend_avec_une_version_plus_recente(monkeypatch):
    _github(monkeypatch)
    s = updates.write_settings({"auto_apply": True})
    updates.ignorer_en_automatique("2026.10.002")
    updates.tick()
    assert updates.state()["request"]["version"] == "2026.10.003"


def test_mise_a_jour_manuelle_leve_la_suspension(client, token_a, monkeypatch):
    _github(monkeypatch)
    client.post("/api/admin/updates/check", headers=auth(token_a))
    updates.ignorer_en_automatique("2026.10.003")
    assert client.post("/api/admin/updates/apply", headers=auth(token_a)).status_code == 200
    assert updates.read_settings()["ignorer_auto"] == ""
