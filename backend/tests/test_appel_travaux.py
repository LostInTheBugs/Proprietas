"""Appel de travaux distinct du budget (loi n° 65-557, art. 14-2 ; demande de Fred, 07/12/2026).

Les dépenses de travaux ne sont pas des charges courantes : elles ne passent pas par la régularisation et se
financent par un appel distinct. Jusqu'ici, un appel de fonds était toujours compté comme une PROVISION par la
régularisation : un appel de travaux aurait donc été rendu en crédit aux copropriétaires.

- Un appel a une nature : « provisions » (défaut, sur le budget) ou « travaux » (hors budget).
- Un appel de travaux se répartit sur une clé ou, sans clé, aux tantièmes généraux (pas « comme le budget »),
  et ne porte jamais de cotisation au fonds de travaux (assise sur le budget prévisionnel, art. 14-2-1).
- La régularisation ne compte que les appels de provisions ; le cumul estimé compte tous les appels (les travaux
  appelés couvrent les dépenses de travaux).
"""
from datetime import date, timedelta

from tests.conftest import auth
from tests.test_regularisation_charges import AUJOURDHUI, _exercice, _url


def _appel(client, db, token, ex, **corps):
    # L'appel de travaux est créé pendant l'exercice, avant l'approbation des comptes : on rouvre
    # l'exercice le temps de la création (l'API refuse désormais d'écrire dans un exercice approuvé).
    approuve, cloture = ex.comptes_approuves_le, ex.cloture
    if approuve is not None or cloture:
        ex.comptes_approuves_le, ex.cloture = None, False
        db.commit()
    try:
        base = {"libelle": "Travaux toiture", "date_emission": date(ex.annee, 6, 15).isoformat(),
                "date_echeance": date(ex.annee, 7, 15).isoformat(), "montant_total": 5000,
                "inclut_fonds_travaux": True}
        r = client.post(f"/api/exercices/{ex.id}/appels", json={**base, **corps}, headers=auth(token))
    finally:
        if approuve is not None or cloture:
            ex.comptes_approuves_le, ex.cloture = approuve, cloture
            db.commit()
    return r


def test_appel_de_travaux_aux_tantiemes_sans_fonds(client, db, copro_a, syndic_a, token_a):
    ex, l1, l2 = _exercice(db, copro_a)
    r = _appel(client, db, token_a, ex, nature="travaux")
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["nature"] == "travaux"
    assert a["inclut_fonds_travaux"] is False and a["fonds_travaux_montant"] == 0
    parts = {p["lot_numero"]: (p["montant_charges"], p["montant_fonds_travaux"]) for p in a["parts"]}
    assert parts == {"1": (3000, 0), "2": (2000, 0)}


def test_nature_par_defaut_provisions(client, db, copro_a, syndic_a, token_a):
    ex, *_ = _exercice(db, copro_a)
    a = _appel(client, db, token_a, ex, libelle="Provisions T3", montant_total=100).json()
    assert a["nature"] == "provisions"
    lus = client.get(f"/api/exercices/{ex.id}/appels", headers=auth(token_a)).json()
    assert sorted(x["nature"] for x in lus) == ["provisions", "provisions"]


def test_nature_inconnue_refusee(client, db, copro_a, syndic_a, token_a):
    ex, *_ = _exercice(db, copro_a)
    assert _appel(client, db, token_a, ex, nature="divers").status_code == 422


def test_regularisation_ignore_l_appel_de_travaux(client, db, copro_a, syndic_a, token_a):
    ex, *_ = _exercice(db, copro_a)
    assert _appel(client, db, token_a, ex, nature="travaux").status_code == 200
    d = client.get(_url(ex), headers=auth(token_a)).json()
    # Comme sans appel de travaux : provisions 600 / 400, écarts −60 / +10 (et non −3 060 / −1 990).
    assert {l["lot_numero"]: (l["provisions"], l["ecart"]) for l in d["lignes"]} == {"1": (600, -60), "2": (400, 10)}
    r = client.post(_url(ex), json={"date_echeance": (AUJOURDHUI + timedelta(days=30)).isoformat()},
                    headers=auth(token_a))
    assert r.status_code == 200 and r.json()["total_ecart"] == -50


def test_travaux_appeles_ne_sont_plus_dans_le_cumul(client, db, copro_a, syndic_a, token_a):
    ex, *_ = _exercice(db, copro_a)
    assert _appel(client, db, token_a, ex, nature="travaux").status_code == 200
    d = client.get("/api/recap", headers=auth(token_a)).json()
    a = d["a_regulariser"][0]
    # Dû 950 + 5 000, appelé 1 000 + 5 000 : reste l'écart des charges (−50).
    assert (a["travaux"], a["provisions"], a["ecart"]) == (5000, 6000, -50)
    # Solde : 630 + 3 000 et 420 + 2 000 appelés ; estimé : − 60 et + 10.
    assert {e["lot"]["numero"]: (e["solde"], e["solde_estime"]) for e in d["ensembles"]} == {
        "1": (3630, 3570), "2": (2420, 2430)}
