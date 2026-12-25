"""Dates d'émission et d'échéance des appels de provisions, réglables (tâche 151).

- reproduction du constat de Fred : l'ancienne règle donnait, pour chaque appel, émission = échéance
  = 1er du mois de la période (12 dates distinctes : ce n'était pas un bug de calcul mais la règle) ;
- émission = 1er du mois, N mois avant le début de période (appel_mois_avance, 0 à 3, défaut 1) :
  mensuel et trimestriel pour N = 0, 1 et 3, jour d'échéance 1, 5 et 28 ;
- un appel émis en décembre N−1 reste rattaché à l'exercice N (régularisation, comptes par année) ;
- statut « En retard » aux dates frontières (03/01 et 06/01) ;
- aperçu de régénération identique à la génération ;
- isolation des réglages entre copropriétés, validation (422 : N = 4 et N = −1 refusés) ;
- échéancier PDF et e-mail : émission ET échéance ; FIFO du recouvrement par échéance, lettrage.
"""
from datetime import date
from decimal import Decimal
from io import BytesIO

from pypdf import PdfReader

from app.models.exercice import Exercice
from app.models.lot import Lot
from app.models.mouvement import Mouvement
from app.services import appels_provisions, echeancier as service, echeancier_pdf, recouvrement
from tests.conftest import auth
from tests.test_appels_144 import _lot, _exercice, _budget

Y = 2027


def _emission(debut: date, mois_avance: int) -> date:
    """1er du mois, `mois_avance` mois avant `debut` (référence indépendante du code testé)."""
    total = debut.year * 12 + (debut.month - 1) - mois_avance
    return date(total // 12, total % 12 + 1, 1)


def _drapeau(client, token, **champs):
    return client.put("/api/copro", json=champs, headers=auth(token))


def _copro_prete(client, token, annee=Y):
    """Un lot, un exercice et un budget de 1 200 €."""
    lot = _lot(client, token, "1", 1000)
    ex = _exercice(client, token, annee)
    _budget(client, token, ex["id"], 1200.0)
    return lot, ex


def _generer(client, token, ex_id, nb=None):
    corps = {} if nb is None else {"nb_appels": nb}
    r = client.post(f"/api/exercices/{ex_id}/appels/generer", json=corps, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- 1. constat de Fred
def test_151_reproduction_constat_fred(client, db, copro_a, token_a):
    """12 appels 2027, réglages de l'ancienne règle (jour 1, délai 0) : chaque appel a la même date
    d'émission et d'échéance (le 1er de son mois) — 12 dates distinctes, pas un bug de calcul."""
    _lot(client, token_a, "1", 1000)
    ex = _exercice(client, token_a, Y)
    _budget(client, token_a, ex["id"], 1200.0)
    assert _drapeau(client, token_a, appel_jour_echeance=1, appel_mois_avance=0).status_code == 200
    appels = _generer(client, token_a, ex["id"], 12)
    assert len(appels) == 12
    assert [a["date_emission"] for a in appels] == [a["date_echeance"] for a in appels]
    assert [a["date_emission"] for a in appels] == [f"{Y}-{m:02d}-01" for m in range(1, 13)]
    assert appels[0]["libelle"] == f"Provisions {Y} — janvier (1/12)"
    assert appels[0]["date_emission"] == f"{Y}-01-01" and appels[0]["date_echeance"] == f"{Y}-01-01"


# ---------------------------------------------------------------- 2. calcul mensuel
def test_151_calcul_mensuel_defauts(client, db, copro_a, token_a):
    """Défauts (jour 5, émission 1 mois avant) et nombre d'appels par défaut (12 réglé) : l'appel de
    janvier 2027 est émis le 01/12/2026, échéance le 05/01/2027 ; les 12 libellés portent leur mois."""
    _lot(client, token_a, "1", 1000)
    ex = _exercice(client, token_a, Y)
    _budget(client, token_a, ex["id"], 1200.0)
    assert _drapeau(client, token_a, appel_nb_defaut=12).status_code == 200
    appels = _generer(client, token_a, ex["id"])          # nb_appels absent : 12 réglé
    assert len(appels) == 12
    mois = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
            "septembre", "octobre", "novembre", "décembre")
    for i, a in enumerate(appels):
        attendu_echeance = date(Y, 1 + i, 5)
        attendu_emission = _emission(date(Y, 1 + i, 1), 1)
        assert a["libelle"] == f"Provisions {Y} — {mois[i]} ({i + 1}/12)", a["libelle"]
        assert a["date_echeance"] == attendu_echeance.isoformat()
        assert a["date_emission"] == attendu_emission.isoformat()
    assert appels[0]["date_emission"] == "2026-12-01"
    assert appels[0]["date_echeance"] == "2027-01-05"
    assert appels[11]["date_emission"] == "2027-11-01"
    assert appels[11]["date_echeance"] == "2027-12-05"


# ---------------------------------------------------------------- 3. trimestriel, réglages
def test_151_calcul_trimestriel_et_personnalise(client, db, copro_a, token_a):
    _lot(client, token_a, "1", 1000)
    ex = _exercice(client, token_a, Y)
    _budget(client, token_a, ex["id"], 1200.0)
    appels = _generer(client, token_a, ex["id"], 4)       # défauts 5 / 1
    assert [a["libelle"] for a in appels] == [f"Provisions {Y} — T{i + 1} ({i + 1}/4)" for i in range(4)]
    periodes = [date(Y, 1, 1), date(Y, 4, 1), date(Y, 7, 1), date(Y, 10, 1)]
    for a, debut in zip(appels, periodes):
        assert a["date_echeance"] == date(debut.year, debut.month, 5).isoformat()
        assert a["date_emission"] == _emission(debut, 1).isoformat()
    assert [a["date_echeance"] for a in appels] == [f"{Y}-01-05", f"{Y}-04-05", f"{Y}-07-05", f"{Y}-10-05"]
    assert [a["date_emission"] for a in appels] == ["2026-12-01", "2027-03-01", "2027-06-01", "2027-09-01"]


    # Jour 1, délai 0 : émission et échéance le 1er du mois de période.
    assert _drapeau(client, token_a, appel_jour_echeance=1, appel_mois_avance=0).status_code == 200
    r = client.post(f"/api/exercices/{ex['id']}/appels/regenerer", json={"nb_appels": 4},
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    for a, debut in zip(r.json(), periodes):
        assert a["date_emission"] == debut.isoformat() and a["date_echeance"] == debut.isoformat()

    # Jour 28, émission le 1er du mois de période (N = 0).
    assert _drapeau(client, token_a, appel_jour_echeance=28, appel_mois_avance=0).status_code == 200
    r = client.post(f"/api/exercices/{ex['id']}/appels/regenerer", json={"nb_appels": 4},
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    for a, debut in zip(r.json(), periodes):
        assert a["date_emission"] == debut.isoformat()
        assert a["date_echeance"] == date(debut.year, debut.month, 28).isoformat()

    # Aperçu : mêmes dates que la régénération, sans écriture.
    ap = client.get(f"/api/exercices/{ex['id']}/appels/regeneration/apercu?nb_appels=4",
                    headers=auth(token_a)).json()
    assert [(a["date_emission"], a["date_echeance"]) for a in ap["appels"]] == \
        [(a["date_emission"], a["date_echeance"]) for a in r.json()]


def test_151_mensuel_et_trimestriel_pour_n_0_1_3(client, db, copro_a, token_a):
    """N = 0, 1 et 3 en mensuel (12 appels) et trimestriel (4 appels), échéance le 5."""
    _lot(client, token_a, "1", 1000)
    ex = _exercice(client, token_a, Y)
    _budget(client, token_a, ex["id"], 1200.0)
    for n in (0, 1, 3):
        assert _drapeau(client, token_a, appel_mois_avance=n).status_code == 200
        for nb in (12, 4):
            r = client.post(f"/api/exercices/{ex['id']}/appels/regenerer", json={"nb_appels": nb},
                            headers=auth(token_a))
            assert r.status_code == 200, r.text
            appels = r.json()
            assert len(appels) == nb
            for i, a in enumerate(appels):
                debut = appels_provisions.debut_periode(Y, i, nb)
                assert a["date_emission"] == _emission(debut, n).isoformat(), (n, nb, i)
                assert a["date_echeance"] == date(debut.year, debut.month, 5).isoformat()
    # N = 3, mensuel : janvier 2027 émis le 01/10/2026, décembre 2027 le 01/09/2027.
    r = client.post(f"/api/exercices/{ex['id']}/appels/regenerer", json={"nb_appels": 12},
                    headers=auth(token_a))
    appels = r.json()
    assert appels[0]["date_emission"] == "2026-10-01"
    assert appels[11]["date_emission"] == "2027-09-01"


# ---------------------------------------------------------------- 4. exercice N, pas N−1
def test_151_emission_decembre_rattachee_a_l_exercice_n(client, db, copro_a, token_a):
    _lot(client, token_a, "1", 1000)
    ex26 = _exercice(client, token_a, 2026)
    ex27 = _exercice(client, token_a, Y)
    _budget(client, token_a, ex27["id"], 1200.0)
    appels = _generer(client, token_a, ex27["id"], 12)
    assert appels[0]["date_emission"] == "2026-12-01"       # décembre N−1
    assert appels[0]["exercice_id"] == ex27["id"]           # et pourtant rattaché à N

    # Comptes par année : tout l'appelé est en 2027, rien en 2026.
    d = client.get("/api/comptes-par-annee", headers=auth(token_a)).json()
    par_annee = {a["annee"]: a for l in d["lignes"] for a in l["annees"]}
    assert Decimal(str(par_annee[2026]["appele"])) == Decimal("0")
    assert Decimal(str(par_annee[Y]["appele"])) == Decimal("1260.00")   # 1 200 € + 5 % fonds de travaux

    # Régularisation : aucune provision en 2026 (l'appel de décembre 2026 n'y part pas).
    r26 = client.get(f"/api/exercices/{ex26['id']}/regularisation", headers=auth(token_a))
    assert r26.status_code == 200, r26.text
    assert all(Decimal(str(l["provisions"])) == Decimal("0") for l in r26.json()["lignes"])
    r27 = client.get(f"/api/exercices/{ex27['id']}/regularisation", headers=auth(token_a))
    assert r27.status_code == 200, r27.text
    assert all(Decimal(str(l["provisions"])) == Decimal("1200.00") for l in r27.json()["lignes"])


# ---------------------------------------------------------------- 5. statut aux frontières
def test_151_statut_en_retard_aux_dates_frontieres(client, db, copro_a, token_a):
    _lot(client, token_a, "1", 1000)
    ex = _exercice(client, token_a, Y)
    _budget(client, token_a, ex["id"], 1200.0)
    appels = _generer(client, token_a, ex["id"], 12)
    assert appels[0]["date_echeance"] == "2027-01-05"
    db.expire_all()
    ex_db = db.get(Exercice, ex["id"])
    lot = db.query(Lot).filter(Lot.copropriete_id == copro_a.id).first()

    e3 = service.echeancier(db, copro_a, ex_db, lot, aujourd_hui=date(Y, 1, 3))
    assert all(l["statut"] == "a_venir" for l in e3["lignes"])
    assert service.statut_ensemble(e3) == ("a_venir", "À venir")

    e6 = service.echeancier(db, copro_a, ex_db, lot, aujourd_hui=date(Y, 1, 6))
    janvier = [l for l in e6["lignes"] if l["echeance"] == date(Y, 1, 5)][0]
    assert janvier["statut"] == "en_retard" and janvier["statut_label"] == "En retard"
    assert [l["statut"] for l in e6["lignes"] if l["echeance"] > date(Y, 1, 5)] == ["a_venir"] * 11
    assert service.statut_ensemble(e6) == ("en_retard", "En retard")


# ---------------------------------------------------------------- 6. aperçu = génération
def test_151_apercu_regeneration_identique_a_la_generation(client, db, copro_a, token_a):
    _lot(client, token_a, "1", 1000)
    ex = _exercice(client, token_a, Y)
    _budget(client, token_a, ex["id"], 1200.0)
    _generer(client, token_a, ex["id"], 4)                  # trimestre par défaut
    ap = client.get(f"/api/exercices/{ex['id']}/appels/regeneration/apercu?nb_appels=12",
                    headers=auth(token_a))
    assert ap.status_code == 200, ap.text
    r = client.post(f"/api/exercices/{ex['id']}/appels/regenerer", json={"nb_appels": 12},
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    cles = ("libelle", "date_emission", "date_echeance")
    assert [{k: a[k] for k in cles} for a in ap.json()["appels"]] == \
        [{k: a[k] for k in cles} for a in r.json()]
    assert all(a["montant_total"] == 100.0 for a in ap.json()["appels"])
    assert all(a["montant_total"] == 100.0 for a in r.json())


# ---------------------------------------------------------------- 7. isolation
def test_151_isolation_des_reglages_entre_coproprietes(client, db, copro_a, copro_b,
                                                       token_a, token_b):
    assert _drapeau(client, token_a, appel_jour_echeance=10, appel_mois_avance=3,
                    appel_nb_defaut=12).status_code == 200
    ca = client.get("/api/copro", headers=auth(token_a)).json()
    assert (ca["appel_jour_echeance"], ca["appel_mois_avance"], ca["appel_nb_defaut"]) == (10, 3, 12)
    cb = client.get("/api/copro", headers=auth(token_b)).json()
    assert (cb["appel_jour_echeance"], cb["appel_mois_avance"], cb["appel_nb_defaut"]) == (5, 1, 4)

    _lot(client, token_b, "1", 1000)
    ex_b = _exercice(client, token_b, Y)
    _budget(client, token_b, ex_b["id"], 1200.0)
    appels = _generer(client, token_b, ex_b["id"])           # 4 appels, échéance le 5
    assert len(appels) == 4
    assert appels[0]["date_echeance"] == "2027-01-05"
    assert appels[0]["date_emission"] == "2026-12-01"
    assert appels[0]["libelle"] == f"Provisions {Y} — T1 (1/4)"


# ---------------------------------------------------------------- 8. validation
def test_151_validation_422(client, db, copro_a, token_a):
    assert _drapeau(client, token_a, appel_jour_echeance=29).status_code == 422
    assert _drapeau(client, token_a, appel_jour_echeance=0).status_code == 422
    assert _drapeau(client, token_a, appel_mois_avance=-1).status_code == 422
    assert _drapeau(client, token_a, appel_mois_avance=4).status_code == 422
    assert _drapeau(client, token_a, appel_nb_defaut=3).status_code == 422
    c = client.get("/api/copro", headers=auth(token_a)).json()
    assert (c["appel_jour_echeance"], c["appel_mois_avance"], c["appel_nb_defaut"]) == (5, 1, 4)


# ---------------------------------------------------------------- 9. PDF et e-mail
def test_151_pdf_et_email_affichent_emission_et_echeance(client, db, copro_a, token_a):
    _lot(client, token_a, "1", 1000)
    ex = _exercice(client, token_a, Y)
    _budget(client, token_a, ex["id"], 1200.0)
    _generer(client, token_a, ex["id"], 12)
    db.expire_all()
    ex_db = db.get(Exercice, ex["id"])
    lot = db.query(Lot).filter(Lot.copropriete_id == copro_a.id).first()
    e = service.echeancier(db, copro_a, ex_db, lot, aujourd_hui=date(2026, 12, 1))
    assert e["lignes"][0]["emission"] == date(2026, 12, 1)
    assert e["lignes"][0]["echeance"] == date(2027, 1, 5)

    sujet, corps = service.texte_email(copro_a, e)
    assert "émis le 01/12/2026" in corps and "échéance du 05/01/2027" in corps
    assert "01/12/2026 → 05/01/2027" in corps and "janvier (1/12)" in corps

    pdf = echeancier_pdf.echeancier_pdf(copro_a, e)
    lecteur = PdfReader(BytesIO(pdf.getvalue()))
    assert len(lecteur.pages) == 1
    texte = " ".join(" ".join((p.extract_text() or "") for p in lecteur.pages).split())
    assert "Émission" in texte and "Échéance" in texte
    assert "01/12/2026" in texte and "05/01/2027" in texte
    assert "janvier (1/12)" in texte


# ---------------------------------------------------------------- 10. FIFO et lettrage
def test_151_fifo_recouvrement_par_echeance_et_lettrage(client, db, copro_a, token_a):
    _lot(client, token_a, "1", 1000)
    ex = _exercice(client, token_a, Y)
    _budget(client, token_a, ex["id"], 1200.0)
    appels = _generer(client, token_a, ex["id"], 4)
    db.expire_all()
    lot = db.query(Lot).filter(Lot.copropriete_id == copro_a.id).first()
    # Un appel dont l'émission est la plus ancienne mais l'échéance la plus tardive reste en dernier.
    db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=ex["id"], date=date(Y, 1, 2),
                     libelle="Virement", type="encaissement", categorie="charges",
                     montant=Decimal("315.00"), lot_id=lot.id))      # 300 € + 15 € de fonds = T1
    db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=ex["id"], date=date(Y, 1, 3),
                     libelle="Virement lettré", type="encaissement", categorie="charges",
                     montant=Decimal("315.00"), lot_id=lot.id, appel_id=appels[2]["id"]))
    db.commit()
    v = recouvrement.ventilation_lot(db, copro_a, lot)
    assert [l["echeance"] for l in v["lignes"]] == [date(Y, 1, 5), date(Y, 4, 5), date(Y, 7, 5),
                                                    date(Y, 10, 5)]
    restes = {l["appel_id"]: l["restant_du"] for l in v["lignes"]}
    assert restes[appels[0]["id"]] == Decimal("0.00")
    assert restes[appels[2]["id"]] == Decimal("0.00")      # lettré : soldé avant T2
    assert restes[appels[1]["id"]] == Decimal("315.00")
    assert restes[appels[3]["id"]] == Decimal("315.00")


def test_151_libelles_par_periode():
    assert appels_provisions.libelle_appel(2027, 0, 12) == "Provisions 2027 — janvier (1/12)"
    assert appels_provisions.libelle_appel(2027, 11, 12) == "Provisions 2027 — décembre (12/12)"
    assert appels_provisions.libelle_appel(2027, 0, 4) == "Provisions 2027 — T1 (1/4)"
    assert appels_provisions.libelle_appel(2027, 3, 4) == "Provisions 2027 — T4 (4/4)"
    assert appels_provisions.libelle_appel(2027, 1, 2) == "Provisions 2027 — S2 (2/2)"
    assert appels_provisions.dates_appel(2027, 0, 12) == (date(2026, 12, 1), date(2027, 1, 5))
    assert appels_provisions.dates_appel(2027, 0, 4, mois_avance=3) == (date(2026, 10, 1), date(2027, 1, 5))
    assert appels_provisions.dates_appel(2027, 0, 4, jour_echeance=1, mois_avance=0) == \
        (date(2027, 1, 1), date(2027, 1, 1))
