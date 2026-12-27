"""Cotisation au fonds de travaux votée par exercice (exercices.fonds_travaux_montant).

L'AG vote un montant annuel global (ex. 4 800 €), réparti aux tantièmes généraux. Il prime sur le taux de la
copropriété pour l'exercice où il est saisi ; une année passée garde son propre montant. Sans montant, le
comportement précédent (taux × budget voté, ou à défaut × charges réelles) reste identique.
"""
import io
import json
from datetime import date

import pyzipper

from app.core.money import D, somme
from app.models.appel import AppelLot
from app.models.exercice import BudgetLine, Exercice
from app.services import appels_provisions, modele_ag, regularisation
from app.services.fonds_travaux import cotisation_fonds_travaux, parts_par_appel
from tests.conftest import auth
from tests.test_regularisation_charges import AUJOURDHUI, _exercice
from tests.test_sauvegarde import MDP, _export, _import, _ouvrir


def _ex(db, copro, annee, budget=1000, montant=None):
    ex = Exercice(copropriete_id=copro.id, annee=annee, cloture=False, fonds_travaux_montant=montant)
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


# ---------------------------------------------------------------- la fonction unique
def test_sans_montant_le_taux_s_applique(db, copro_a):
    ex, _, _ = _exercice(db, copro_a)                        # budget absent : base = charges réelles 950
    assert cotisation_fonds_travaux(copro_a, ex, base=D("950")) == D("47.50")
    ex.fonds_travaux_montant = D("4800")
    assert cotisation_fonds_travaux(copro_a, ex, base=D("950")) == D("4800.00")


def test_fonds_inactif_ou_avant_mise_en_place_donnent_zero(db, copro_a):
    ex, _, _ = _exercice(db, copro_a)
    ex.fonds_travaux_montant = D("4800")
    copro_a.fonds_travaux_depuis = 2026
    assert cotisation_fonds_travaux(copro_a, ex, base=D("1000")) == D(0)
    copro_a.fonds_travaux_depuis = None
    copro_a.fonds_travaux_actif = False
    assert cotisation_fonds_travaux(copro_a, ex, base=D("1000")) == D(0)


def test_parts_par_appel_somme_exacte():
    parts = parts_par_appel(D("4800"), 4)
    assert parts == [D("1200.00")] * 4
    parts = parts_par_appel(D("1000"), 3)
    assert sum(parts) == D("1000.00") and parts[-1] == D("333.34")
    assert parts_par_appel(D(0), 4) == [D(0)] * 4


# ---------------------------------------------------------------- régularisation et comptes
def test_montant_vote_2025_fonds_du_et_manquant(db, copro_a):
    """4 800 € votés sur 2025 : dû 4 800, appelé 50 (appel de la fixture) → manquant 4 750, réparti exactement."""
    _scenario(db, copro_a)
    d = _attente(db, copro_a)
    # Sans budget voté, l'assiette est les charges réelles 950 : 5 % = 47,50, déjà appelés 50.
    assert (d[2025]["fonds_travaux_du"], d[2025]["fonds_travaux_manquant"]) == (47.5, 0)
    ex = db.query(Exercice).filter(Exercice.copropriete_id == copro_a.id, Exercice.annee == 2025).one()
    ex.fonds_travaux_montant = D("4800")
    db.commit()
    d = _attente(db, copro_a)
    assert d[2025]["fonds_travaux_du"] == 4800
    assert d[2025]["fonds_travaux_appele"] == 50
    assert d[2025]["fonds_travaux_manquant"] == 4750
    assert sum(D(v) for v in d[2025]["ft"].values()) == D("4750.00")     # 2 850 + 1 900, au centime
    assert d[2026]["fonds_travaux_du"] == 50                              # l'année suivante garde le taux (budget 1 000)


def test_annee_anterieure_a_depuis_toujours_zero_meme_avec_montant(db, copro_a):
    _scenario(db, copro_a)
    ex = db.query(Exercice).filter(Exercice.copropriete_id == copro_a.id, Exercice.annee == 2024).one()
    ex.fonds_travaux_montant = D("4800")
    copro_a.fonds_travaux_depuis = 2025
    db.commit()
    d = _attente(db, copro_a)
    assert 2024 not in d
    assert d[2025]["fonds_travaux_du"] == 47.5


def test_comptes_par_annee_suivent_le_montant(client, db, copro_a, syndic_a, token_a):
    _scenario(db, copro_a)
    ex = db.query(Exercice).filter(Exercice.copropriete_id == copro_a.id, Exercice.annee == 2025).one()
    ex.fonds_travaux_montant = D("4800")
    db.commit()
    comptes = client.get("/api/comptes-par-annee", headers=auth(token_a)).json()
    non_appele = {l["numero"]: {a["annee"]: a["non_appele"] for a in ligne["annees"]}
                  for ligne in comptes["lignes"] for l in [{"numero": ligne["lots"][0]}]}
    # manquant 2025 : 4 750 réparti 60/40 → 2 850 et 1 900 ; plus les écarts de charges de l'exercice.
    d = _attente(db, copro_a)
    for ligne in comptes["lignes"]:
        lot = ligne["lots"][0]
        attendu = D(d[2025]["ecarts"].get({"1": 1, "2": 2}[lot], 0)) + D(d[2025]["ft"].get({"1": 1, "2": 2}[lot], 0))
        assert D({a["annee"]: a["non_appele"] for a in ligne["annees"]}[2025]) == attendu
    assert non_appele["1"][2025] > non_appele["2"][2025]


# ---------------------------------------------------------------- appels de provisions
def test_generation_quatre_appels_somme_fonds_exacte(db, copro_a):
    _exercice(db, copro_a)                                    # lots 600 / 400
    ex = _ex(db, copro_a, 2026, budget=1000, montant=D("4800"))
    db.commit()
    appels = appels_provisions.generer(db, copro_a, ex, 4)
    db.commit()
    assert [a.montant_total for a in appels] == [D("250.00")] * 4
    assert [a.fonds_travaux_montant for a in appels] == [D("1200.00")] * 4
    assert sum(a.fonds_travaux_montant for a in appels) == D("4800.00")
    parts = db.query(AppelLot).filter(AppelLot.appel_id.in_([a.id for a in appels])).all()
    assert sum(D(p.montant_fonds_travaux) for p in parts) == D("4800.00")
    assert sum(D(p.montant_charges) for p in parts) == D("1000.00")
    for a in appels:
        par_lot = {p.lot_id: D(p.montant_fonds_travaux) for p in parts if p.appel_id == a.id}
        assert sum(par_lot.values()) == D("1200.00")
        assert par_lot[1] == D("720.00") and par_lot[2] == D("480.00")


def test_generation_arrondis_le_dernier_recoit_le_reste(db, copro_a):
    _exercice(db, copro_a)
    ex = _ex(db, copro_a, 2026, budget=1000, montant=D("1000"))
    db.commit()
    appels = appels_provisions.generer(db, copro_a, ex, 3)
    db.commit()
    assert [a.fonds_travaux_montant for a in appels] == [D("333.33"), D("333.33"), D("333.34")]
    assert sum(a.fonds_travaux_montant for a in appels) == D("1000.00")


def test_generation_refuse_un_exercice_deja_appele(client, db, copro_a, syndic_a, token_a):
    ex, _, _ = _exercice(db, copro_a)                         # un appel de provisions existe déjà
    ex.cloture, ex.comptes_approuves_le = False, None         # ouvert : on atteint le refus « déjà appelé »
    db.commit()
    r = client.post(f"/api/exercices/{ex.id}/appels/generer", json={"nb_appels": 4}, headers=auth(token_a))
    assert r.status_code == 409
    assert "déjà 1 appel" in r.json()["detail"]


def test_generation_par_api(client, db, copro_a, syndic_a, token_a):
    _exercice(db, copro_a)
    ex = _ex(db, copro_a, 2026, budget=1000, montant=D("4800"))
    db.commit()
    r = client.post(f"/api/exercices/{ex.id}/appels/generer", json={"nb_appels": 4}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert sum(a["fonds_travaux_montant"] for a in r.json()) == 4800.0


# ---------------------------------------------------------------- appels manuels : au rythme des provisions
def _appel_manuel(client, token, ex, montant, nature="provisions"):
    r = client.post(f"/api/exercices/{ex.id}/appels", json={
        "libelle": f"Provisions {ex.annee}", "date_emission": f"{ex.annee}-01-01", "montant_total": montant,
        "inclut_fonds_travaux": True, "cle_id": None, "nature": nature}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def test_appel_manuel_suit_le_rythme_des_provisions(client, db, copro_a, syndic_a, token_a):
    """Budget 11 200, 4 800 votés, 4 appels manuels de 2 800 → 1 200 de fonds sur chacun, 4 800 exactement."""
    _exercice(db, copro_a)                                    # lots 600 / 400
    ex = _ex(db, copro_a, 2026, budget=11200, montant=D("4800"))
    db.commit()
    appels = [_appel_manuel(client, token_a, ex, 2800) for _ in range(4)]
    assert [D(str(a["fonds_travaux_montant"])) for a in appels] == [D("1200.00")] * 4
    db.expire_all()
    parts = db.query(AppelLot).filter(AppelLot.appel_id.in_([a["id"] for a in appels])).all()
    assert somme(D(p.montant_fonds_travaux) for p in parts) == D("4800.00")
    for a in appels:
        par_lot = {p.lot_id: D(p.montant_fonds_travaux) for p in parts if p.appel_id == a["id"]}
        assert sum(par_lot.values()) == D("1200.00")
        assert par_lot[1] == D("720.00") and par_lot[2] == D("480.00")
    # 5e appel : le montant voté est appelé en entier, le plafond le ramène à zéro.
    assert D(str(_appel_manuel(client, token_a, ex, 2800)["fonds_travaux_montant"])) == D(0)


def test_appel_manuel_plus_gros_que_sa_quote_part_suit_le_prorata(client, db, copro_a, syndic_a, token_a):
    """Un appel de 5 600 (moitié du budget) porte la moitié du montant voté : 2 400."""
    _exercice(db, copro_a)
    ex = _ex(db, copro_a, 2026, budget=11200, montant=D("4800"))
    db.commit()
    assert D(str(_appel_manuel(client, token_a, ex, 5600)["fonds_travaux_montant"])) == D("2400.00")


def test_appel_manuel_sans_budget_vote_porte_le_reste_a_appeler(client, db, copro_a, syndic_a, token_a):
    """Budget voté à 0 : comportement « reste à appeler » conservé (le premier appel prend tout)."""
    _exercice(db, copro_a)
    ex = _ex(db, copro_a, 2026, budget=0, montant=D("4800"))
    db.commit()
    assert D(str(_appel_manuel(client, token_a, ex, 2800)["fonds_travaux_montant"])) == D("4800.00")
    assert D(str(_appel_manuel(client, token_a, ex, 2800)["fonds_travaux_montant"])) == D(0)


def test_appel_de_travaux_sans_fonds_meme_avec_montant_vote(client, db, copro_a, syndic_a, token_a):
    _exercice(db, copro_a)
    ex = _ex(db, copro_a, 2026, budget=11200, montant=D("4800"))
    db.commit()
    a = _appel_manuel(client, token_a, ex, 2800, nature="travaux")
    assert a["inclut_fonds_travaux"] is False and D(str(a["fonds_travaux_montant"])) == D(0)


# ---------------------------------------------------------------- minimum légal : avertir, pas bloquer
def test_montant_sous_5_pct_est_accepte(client, db, copro_a, syndic_a, token_a):
    ex = _ex(db, copro_a, 2026, budget=1000)
    db.commit()
    r = client.put(f"/api/exercices/{ex.id}", json={"annee": 2026, "cloture": False,
                                                    "fonds_travaux_montant": 10}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["fonds_travaux_montant"] == 10.0
    assert r.json()["budget_total"] == 1000.0                    # le front compare les deux pour l'avertissement
    db.expire_all()
    assert db.get(Exercice, ex.id).fonds_travaux_montant == D("10.00")


def test_resolution_propose_le_montant_vote(db, copro_a):
    """AG tenue en 2026 : l'exercice 2027 porte 4 800 € → la résolution le reprend, sans passer par le taux."""
    ex = _ex(db, copro_a, 2027, budget=1000, montant=D("4800"))
    db.commit()
    reso = {m["code"]: m for m in modele_ag.modeles(db, copro_a, date(2026, 6, 1))}["fonds_travaux"]
    assert "à 4 800,00 €" in reso["texte"]
    assert "soit" not in reso["texte"]
    ex.fonds_travaux_montant = None
    db.commit()
    reso = {m["code"]: m for m in modele_ag.modeles(db, copro_a, date(2026, 6, 1))}["fonds_travaux"]
    assert "5 % du budget" in reso["texte"] and "50,00" in reso["texte"]


# ---------------------------------------------------------------- sauvegarde
def _sans_colonne(contenu):
    """Même sauvegarde, donnees.json privé de fonds_travaux_montant (archive d'une version antérieure)."""
    src = _ouvrir(contenu)
    buf = io.BytesIO()
    with pyzipper.AESZipFile(buf, "w", compression=pyzipper.ZIP_DEFLATED,
                             encryption=pyzipper.WZ_AES) as dst:
        dst.setpassword(MDP.encode())
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "donnees.json":
                donnees = json.loads(data)
                for ligne in donnees["exercices"]:
                    ligne.pop("fonds_travaux_montant", None)
                data = json.dumps(donnees, ensure_ascii=False).encode()
            dst.writestr(info.filename, data)
    return buf.getvalue()


def test_sauvegarde_aller_retour_conserve_le_montant(client, db, copro_a, syndic_a, token_a):
    ex = _ex(db, copro_a, 2025, budget=1000, montant=D("4800"))
    db.commit()
    r = _import(client, token_a, _export(client, token_a))
    assert r.status_code == 200, r.text
    nouveaux = db.query(Exercice).filter(Exercice.copropriete_id == r.json()["copropriete_id"]).all()
    assert [x.fonds_travaux_montant for x in nouveaux] == [D("4800.00")]
    assert nouveaux[0].id != ex.id


def test_ancienne_sauvegarde_sans_la_colonne_s_importe(client, db, copro_a, syndic_a, token_a):
    _ex(db, copro_a, 2025, budget=1000, montant=D("4800"))
    db.commit()
    r = _import(client, token_a, _sans_colonne(_export(client, token_a)))
    assert r.status_code == 200, r.text
    nouveaux = db.query(Exercice).filter(Exercice.copropriete_id == r.json()["copropriete_id"]).all()
    assert [x.fonds_travaux_montant for x in nouveaux] == [None]
