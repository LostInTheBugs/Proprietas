"""Fonds de travaux depuis un exercice : aucune cotisation pour les années antérieures.

« Fonds de travaux depuis l'exercice » (coproprietes.fonds_travaux_depuis) est facultatif : vide,
le comportement historique s'applique (toutes les années). Avec 2025, les exercices 2022 à 2024
ne portent ni cotisation due ni cotisation manquante ; les appelés existants restent comptés.
"""
import io
import json
from datetime import date

import pyzipper

from app.models.copropriete import Copropriete
from app.models.exercice import BudgetLine, Exercice
from app.services import regularisation
from tests.conftest import auth
from tests.test_regularisation_charges import AUJOURDHUI, _exercice
from tests.test_sauvegarde import MDP, _export, _import, _ouvrir


def _ex(db, copro, annee, budget=1000):
    ex = Exercice(copropriete_id=copro.id, annee=annee, cloture=False)
    db.add(ex)
    db.flush()
    db.add(BudgetLine(exercice_id=ex.id, libelle="Charges", montant=budget))
    db.flush()
    return ex


def _attente(db, copro):
    return {x["annee"]: x for x in regularisation.en_attente(db, copro.id)}


def _scenario(db, copro):
    """Exercice 2025 de la fixture (cotisation 50, appelée 50) + 2022, 2023, 2024, 2026 à 1 000 de budget."""
    _exercice(db, copro)
    for annee in (2022, 2023, 2024, 2026):
        _ex(db, copro, annee)
    db.commit()


def test_sans_reglage_cotisation_sur_toutes_les_annees(db, copro_a):
    _scenario(db, copro_a)
    d = _attente(db, copro_a)
    for annee in (2022, 2023, 2024, 2026):
        assert (d[annee]["fonds_travaux_du"], d[annee]["fonds_travaux_manquant"]) == (50, 50)


def test_depuis_2025_supprime_les_annees_anterieures(db, copro_a):
    _scenario(db, copro_a)
    avant = _attente(db, copro_a)
    copro_a.fonds_travaux_depuis = 2025
    db.commit()
    apres = _attente(db, copro_a)
    assert sorted(apres) == [2025, 2026]
    assert 2022 not in apres and 2023 not in apres and 2024 not in apres
    for annee in (2025, 2026):
        for champ in ("fonds_travaux_du", "fonds_travaux_appele", "fonds_travaux_manquant", "ecart"):
            assert apres[annee][champ] == avant[annee][champ], (annee, champ)
    assert (apres[2026]["fonds_travaux_du"], apres[2026]["fonds_travaux_manquant"]) == (50, 50)
    assert (apres[2025]["fonds_travaux_du"], apres[2025]["fonds_travaux_manquant"]) == (47.5, 0)


def test_cumul_estime_et_comptes_par_annee_coherents(client, db, copro_a, syndic_a, token_a):
    _scenario(db, copro_a)
    copro_a.fonds_travaux_depuis = 2025
    db.commit()
    recap = client.get("/api/recap", headers=auth(token_a)).json()
    comptes = client.get("/api/comptes-par-annee", headers=auth(token_a)).json()
    par_lot = {e["lot"]["numero"]: e for e in recap["ensembles"]}
    for ligne in comptes["lignes"]:
        numero = ligne["lots"][0]
        annees = {a["annee"]: a for a in ligne["annees"]}
        for annee in (2022, 2023, 2024):
            assert annees[annee]["non_appele"] == 0
        assert round(sum(a["estime"] for a in ligne["annees"]), 2) == par_lot[numero]["solde_estime"]
        assert par_lot[numero]["estime_fonds_travaux"] == (30 if numero == "1" else 20)


def test_appel_exercice_anterieur_sans_part_fonds(client, db, copro_a, syndic_a, token_a):
    _exercice(db, copro_a)
    ex = _ex(db, copro_a, 2022)
    copro_a.fonds_travaux_depuis = 2025
    db.commit()
    r = client.post(f"/api/exercices/{ex.id}/appels", json={
        "libelle": "Provisions 2022", "date_emission": "2022-01-01", "date_echeance": "2022-01-15",
        "montant_total": 1000, "inclut_fonds_travaux": True}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["inclut_fonds_travaux"] is False
    assert d["fonds_travaux_montant"] == 0
    assert [p["montant_fonds_travaux"] for p in d["parts"]] == [0, 0]
    assert [p["montant_charges"] for p in d["parts"]] == [600, 400]


def _sans_champ(contenu):
    """Même sauvegarde, donnees.json privé de fonds_travaux_depuis (archive d'une version antérieure)."""
    src = _ouvrir(contenu)
    buf = io.BytesIO()
    with pyzipper.AESZipFile(buf, "w", compression=pyzipper.ZIP_DEFLATED,
                             encryption=pyzipper.WZ_AES) as dst:
        dst.setpassword(MDP.encode())
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "donnees.json":
                donnees = json.loads(data)
                for ligne in donnees["coproprietes"]:
                    ligne.pop("fonds_travaux_depuis", None)
                data = json.dumps(donnees, ensure_ascii=False).encode()
            dst.writestr(info.filename, data)
    return buf.getvalue()


def test_sauvegarde_aller_retour_conserve_le_champ(client, db, copro_a, syndic_a, token_a):
    copro_a.fonds_travaux_depuis = 2025
    db.commit()
    r = _import(client, token_a, _export(client, token_a))
    assert r.status_code == 200, r.text
    assert db.get(Copropriete, r.json()["copropriete_id"]).fonds_travaux_depuis == 2025


def test_ancienne_sauvegarde_sans_le_champ_s_importe(client, db, copro_a, syndic_a, token_a):
    copro_a.fonds_travaux_depuis = 2025
    db.commit()
    r = _import(client, token_a, _sans_champ(_export(client, token_a)))
    assert r.status_code == 200, r.text
    assert db.get(Copropriete, r.json()["copropriete_id"]).fonds_travaux_depuis is None
