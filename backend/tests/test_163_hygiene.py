"""Tâche 163, lot G (hygiène) — contrôles backend.

- Audit des coordonnées bancaires : le titulaire et la banque des deux comptes figurent au
  journal d'audit ; une première saisie (aucune valeur précédente) n'allume pas l'avertissement
  « changement récent » des documents.
- `GET /api/controle-coherence` : lecture seule, réservée au syndic, quatre contrôles.
- Diagnostic après mise à jour : lancé une fois quand la version change, exposé par
  `updates.state()["diagnostic"]`.
- Plus aucun `catch(() => {})` muet dans `frontend/src` (les 4 sites conservés portent une
  raison écrite).
"""
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.core.security import create_access_token
from app.models.audit import AuditLog
from app.models.appel import AppelFonds, AppelLot
from app.models.exercice import Exercice
from app.models.lot import Lot
from app.models.mouvement import Mouvement
from app.models.reprise import SoldeBancaire
from tests.conftest import _make_membre, auth

IBAN_SYND = "FR76 3000 6000 0112 3456 7890 189"
IBAN_AUTRE = "FR14 2004 1010 0505 0001 3M02 606"


def _copro_sans_comptes(db, copro):
    """Comptes bancaires vides (première saisie) et aucun avertissement en cours."""
    copro.compte_bancaire_separe = ""
    copro.compte_syndicat_bic = ""
    copro.compte_syndicat_titulaire = ""
    copro.compte_syndicat_banque = ""
    copro.fonds_travaux_iban = ""
    copro.fonds_travaux_bic = ""
    copro.fonds_travaux_titulaire = ""
    copro.fonds_travaux_banque = ""
    copro.compte_bancaire_modifie_le = None
    db.commit()
    return copro


def _colonne(db, copro, nom):
    db.expire_all()
    return getattr(db.get(type(copro), copro.id), nom)


# ---------------------------------------------------------------- audit bancaire
def test_audit_bancaire_titulaire_et_banque(client, db, copro_a, token_a):
    _copro_sans_comptes(db, copro_a)
    r = client.put("/api/copro", headers=auth(token_a), json={
        "compte_syndicat_titulaire": "Syndicat des copropriétaires A",
        "compte_syndicat_banque": "Banque Première",
        "fonds_travaux_titulaire": "Syndicat — fonds de travaux",
        "fonds_travaux_banque": "Banque Épargne",
    })
    assert r.status_code == 200, r.text
    lignes = db.query(AuditLog).filter(AuditLog.action == "coordonnees_bancaires").all()
    assert len(lignes) == 1
    detail = lignes[0].detail
    assert "Titulaire du compte du syndicat" in detail
    assert "Syndicat des copropriétaires A" in detail
    assert "Banque du compte du syndicat" in detail
    assert "Banque Première" in detail
    assert "Titulaire du compte du fonds de travaux" in detail
    assert "Banque du compte du fonds de travaux" in detail
    assert "Banque Épargne" in detail
    # Première saisie : aucune valeur précédente → pas d'avertissement « changement récent ».
    assert _colonne(db, copro_a, "compte_bancaire_modifie_le") is None
    # Un vrai changement (valeur précédente non vide) pose la date et s'audite.
    r2 = client.put("/api/copro", headers=auth(token_a), json={"compte_syndicat_banque": "Banque Deuxième"})
    assert r2.status_code == 200, r2.text
    db.expire_all()
    lignes = db.query(AuditLog).filter(AuditLog.action == "coordonnees_bancaires").order_by(AuditLog.id).all()
    assert len(lignes) == 2
    assert "Banque Première" in lignes[1].detail and "Banque Deuxième" in lignes[1].detail
    assert _colonne(db, copro_a, "compte_bancaire_modifie_le") is not None


def test_audit_bancaire_premiere_saisie_iban_sans_avertissement(client, db, copro_a, token_a):
    _copro_sans_comptes(db, copro_a)
    r = client.put("/api/copro", headers=auth(token_a), json={"compte_bancaire_separe": IBAN_SYND})
    assert r.status_code == 200, r.text
    assert _colonne(db, copro_a, "compte_bancaire_separe") == IBAN_SYND
    assert _colonne(db, copro_a, "compte_bancaire_modifie_le") is None
    assert db.query(AuditLog).filter(AuditLog.action == "coordonnees_bancaires").count() == 1
    # Changement d'un IBAN déjà présent : là, oui, avertissement.
    r2 = client.put("/api/copro", headers=auth(token_a), json={"compte_bancaire_separe": IBAN_AUTRE})
    assert r2.status_code == 200, r2.text
    assert _colonne(db, copro_a, "compte_bancaire_modifie_le") is not None


# ---------------------------------------------------------------- contrôle de cohérence
def _exercice(db, copro, annee=2025, cloture=False):
    e = Exercice(copropriete_id=copro.id, annee=annee, cloture=cloture)
    db.add(e)
    db.commit()
    db.refresh(e)
    return e


def _lot(db, copro):
    l = Lot(copropriete_id=copro.id, numero="1", tantiemes=100)
    db.add(l)
    db.commit()
    db.refresh(l)
    return l


def _appel(db, ex, lot, montant=Decimal("100.00")):
    a = AppelFonds(exercice_id=ex.id, libelle="Provisions", date_emission=date(ex.annee, 1, 15),
                   date_echeance=date(ex.annee, 2, 15), montant_total=montant,
                   fonds_travaux_montant=Decimal("0.00"), nature="provisions")
    db.add(a)
    db.commit()
    db.refresh(a)
    db.add(AppelLot(appel_id=a.id, lot_id=lot.id, montant_charges=montant,
                    montant_fonds_travaux=Decimal("0.00")))
    db.commit()
    return a


def _mouvement(db, copro, ex, **champs):
    defaut = dict(copropriete_id=copro.id, exercice_id=ex.id, date=date(ex.annee, 3, 1),
                  libelle="Encaissement", type="encaissement", categorie="appel",
                  montant=Decimal("100.00"))
    defaut.update(champs)
    m = Mouvement(**defaut)
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


def test_controle_coherence_ok(client, db, copro_a, token_a):
    ex = _exercice(db, copro_a)
    lot = _lot(db, copro_a)
    appel = _appel(db, ex, lot)
    _mouvement(db, copro_a, ex, lot_id=lot.id, appel_id=appel.id)
    db.add(SoldeBancaire(copropriete_id=copro_a.id, date=date(2025, 12, 31),
                         solde_syndicat=Decimal("100.00"), solde_fonds=Decimal("0.00")))
    db.commit()
    r = client.get("/api/controle-coherence", headers=auth(token_a))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is True and d["anomalies"] == 0, d
    assert [c["code"] for c in d["controles"]] == [
        "mouvements_cloture", "lettrages_orphelins", "mouvements_hors_exercice", "fonds_travaux_negatif"]
    assert all(c["ok"] and c["nombre"] == 0 for c in d["controles"])
    ligne = d["exercices"][0]
    assert ligne["annee"] == 2025 and ligne["net_syndicat"] == 100.0
    assert ligne["solde_cloture_syndicat"] == 100.0 and ligne["ecart_syndicat"] == 0.0


def test_controle_coherence_les_quatre_anomalies(client, db, copro_a, token_a):
    ex = _exercice(db, copro_a)
    lot = _lot(db, copro_a)
    appel = _appel(db, ex, lot)
    _mouvement(db, copro_a, ex, lot_id=lot.id, appel_id=appel.id)
    # 1) relevé bancaire du 31/12 ≠ solde calculé → écart de clôture.
    db.add(SoldeBancaire(copropriete_id=copro_a.id, date=date(2025, 12, 31),
                         solde_syndicat=Decimal("140.00"), solde_fonds=Decimal("0.00")))
    db.commit()
    # 2) mouvement lettré sur un appel inexistant (appel supprimé : SQLite ne pose pas SET NULL).
    orphelin = _mouvement(db, copro_a, ex, lot_id=lot.id, appel_id=9999, montant=Decimal("10.00"))
    # 3) mouvement daté hors de l'année de son exercice.
    hors = _mouvement(db, copro_a, ex, date=date(2024, 12, 20), montant=Decimal("5.00"))
    # 4) compte du fonds de travaux négatif au 31/12.
    _mouvement(db, copro_a, ex, date=date(2025, 6, 1), libelle="Travaux", type="depense",
               categorie="fonds_travaux", montant=Decimal("50.00"))
    r = client.get("/api/controle-coherence", headers=auth(token_a))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ok"] is False
    par_code = {c["code"]: c for c in d["controles"]}
    assert par_code["mouvements_cloture"]["nombre"] >= 1, d["anomalies_exercices"]
    assert par_code["lettrages_orphelins"]["nombre"] == 1
    assert par_code["mouvements_hors_exercice"]["nombre"] == 1
    assert par_code["fonds_travaux_negatif"]["nombre"] == 1
    assert d["lettrages_orphelins"][0]["mouvement_id"] == orphelin.id
    assert d["lettrages_orphelins"][0]["appel_id"] == 9999
    assert d["mouvements_hors_exercice"][0]["mouvement_id"] == hors.id
    assert d["mouvements_hors_exercice"][0]["exercice_annee"] == 2025
    assert d["mouvements_hors_exercice"][0]["date"] == "2024-12-20"
    neg = d["soldes_fonds_travaux_negatifs"][0]
    assert neg["annee"] == 2025 and neg["solde"] == -50.0
    ecart = [a for a in d["anomalies_exercices"] if a["type"] == "ecart_cloture"]
    syndicat = next(a for a in ecart if a["compte"] == "syndicat")
    # 100 + 10 + 5 encaissés sur le compte du syndicat, relevé saisi à 140 → écart 25.
    assert syndicat["ecart"] == 25.0 and syndicat["releve"] == 140.0, ecart
    # Compte du fonds de travaux : dépense de 50 sans encaissement, relevé à 0 → écart 50.
    fonds = next(a for a in ecart if a["compte"] == "fonds_travaux")
    assert fonds["ecart"] == 50.0, ecart


def test_controle_coherence_mouvement_apres_cloture(client, db, copro_a, token_a):
    ex = Exercice(copropriete_id=copro_a.id, annee=2025, cloture=True,
                  comptes_approuves_le=date(2026, 6, 15))
    db.add(ex)
    db.commit()
    db.refresh(ex)
    lot = _lot(db, copro_a)
    tardif = _mouvement(db, copro_a, ex, lot_id=lot.id, date=date(2026, 6, 20))
    d = client.get("/api/controle-coherence", headers=auth(token_a)).json()
    types = [a["type"] for a in d["anomalies_exercices"]]
    assert "mouvement_apres_cloture" in types, d["anomalies_exercices"]
    assert any(a.get("mouvement_id") == tardif.id for a in d["anomalies_exercices"])


def test_controle_coherence_reserve_au_syndic_et_isole(client, db, copro_a, copro_b, token_a, token_b):
    from tests.conftest import _make_syndic
    membre = _make_membre(db, "membre-coherence@test.fr", copro_a)
    jeton_membre = create_access_token(membre.id, copro_id=copro_a.id, ver=membre.token_version or 0)
    r = client.get("/api/controle-coherence", headers=auth(jeton_membre))
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "Réservé au syndic"
    assert client.get("/api/controle-coherence").status_code == 401
    # Isolation : une anomalie de la copropriété A n'apparaît pas chez B.
    ex_a = _exercice(db, copro_a)
    _mouvement(db, copro_a, ex_a, appel_id=4242)
    _make_syndic(db, "syndic-b-coherence@test.fr", copro_b)
    d_b = client.get("/api/controle-coherence", headers=auth(token_b)).json()
    assert d_b["copropriete_id"] == copro_b.id
    assert d_b["lettrages_orphelins"] == []
    d_a = client.get("/api/controle-coherence", headers=auth(token_a)).json()
    assert d_a["copropriete_id"] == copro_a.id
    assert len(d_a["lettrages_orphelins"]) == 1


def test_controle_coherence_lecture_seule(client, db, copro_a, token_a):
    """Le GET ne crée ni ne modifie aucune ligne."""
    _exercice(db, copro_a)
    _lot(db, copro_a)
    avant = db.query(Mouvement).count()
    r = client.get("/api/controle-coherence", headers=auth(token_a))
    assert r.status_code == 200
    assert db.query(Mouvement).count() == avant


# ---------------------------------------------------------------- diagnostic après mise à jour
def test_diagnostic_apres_changement_de_version(client, db, db_engine, copro_a, token_a, monkeypatch, tmp_path):
    import app.services.diagnostic_maj as dm
    from app.main import app
    from app.services import updates
    from sqlalchemy.orm import sessionmaker

    sessions = sessionmaker(bind=db_engine, autocommit=False, autoflush=False)
    monkeypatch.setattr(dm, "SessionLocal", sessions)
    monkeypatch.setattr(updates, "_dir", lambda: tmp_path)
    monkeypatch.setattr(dm, "SessionLocal", sessions)
    ex = _exercice(db, copro_a)
    lot = _lot(db, copro_a)
    _appel(db, ex, lot)

    res = dm.executer(app, forcer=False)
    assert res is not None
    assert res["precedente"] == ""
    assert res["copro"]["statut"] == 200, res["copro"]
    assert res["coherence"]["ok"] is True, res["coherence"]
    assert res["coherence"]["coproprietes"][0]["copropriete_id"] == copro_a.id
    # Écrit et exposé par updates.state().
    assert (tmp_path / "diagnostic.json").exists()
    assert updates.state()["diagnostic"]["version"] == res["version"]
    assert updates.state()["diagnostic"]["copro"]["statut"] == 200
    # Même version : rien à refaire.
    assert dm.executer(app, forcer=False) is None
    # Changement de version (mise à jour) : le diagnostic repart.
    updates._write("diagnostic.json", {"version": "2026.01.001"})
    res2 = dm.executer(app, forcer=False)
    assert res2 is not None and res2["precedente"] == "2026.01.001"


def test_get_interne_signale_une_erreur(client, db, db_engine, copro_a, token_a, monkeypatch, tmp_path):
    """Le GET interne rapporte le code et le détail d'une réponse non 200 (ici 404)."""
    import app.services.diagnostic_maj as dm
    from app.main import app
    from sqlalchemy.orm import sessionmaker

    sessions = sessionmaker(bind=db_engine, autocommit=False, autoflush=False)
    monkeypatch.setattr(dm, "SessionLocal", sessions)
    res = dm._get_interne(app, "/api/chemin-inexistant")
    assert res["statut"] == 404, res
    assert res["detail"], res


# ---------------------------------------------------------------- catch muets du frontend
def test_plus_aucun_catch_muet_dans_le_frontend():
    racine = Path(__file__).resolve().parents[2] / "frontend" / "src"
    assert racine.is_dir(), racine
    muets, conserves = [], []
    for f in list(racine.rglob("*.ts")) + list(racine.rglob("*.tsx")):
        for i, ligne in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if "catch(() => {})" in ligne:
                muets.append(f"{f.relative_to(racine)}:{i}")
            if "catch(() => { /* conservé" in ligne:
                conserves.append(f"{f.relative_to(racine)}:{i}")
    assert muets == [], f"catch muets restants : {muets}"
    assert len(conserves) == 4, conserves
