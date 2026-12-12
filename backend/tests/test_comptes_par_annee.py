"""Compte de chaque copropriétaire, année par année (demande de Fred, 08/12/2026).

Pour chaque copropriétaire (ses lots et leurs annexes) et chaque exercice :
- appelé (débit) : parts « charges » + « fonds de travaux » des appels rattachés à l'exercice (reprise comprise,
  dans l'exercice d'origine) ;
- payé (crédit) : encaissements du lot rattachés à l'exercice ;
- solde = appelé − payé (> 0 : dette, < 0 : crédit) ;
- non appelé (estimé) : charges, travaux et fonds de travaux pas encore appelés de l'exercice
  (regularisation.en_attente) ; estimé = solde + non appelé.
Mêmes règles que les soldes du tableau de bord (services/soldes.py) : la somme des années retombe exactement
sur le solde et le cumul estimé du récapitulatif. L'écran choisit « l'année seule » ou « cumul jusqu'à l'année ».
Le syndic voit tout le monde ; un copropriétaire ne voit que sa ligne.
"""
from datetime import date
from io import BytesIO

from pypdf import PdfReader

from app.core.security import create_access_token
from app.models.appel import AppelFonds, AppelLot
from app.models.exercice import Exercice
from app.models.mouvement import Mouvement
from tests.conftest import auth
from tests.test_regularisation_charges import AUJOURDHUI, _exercice


def _scenario(db, copro):
    """Exercice N-1 de la fixture (appels 630 / 420, rien payé) + 300 payés par le lot 1 en N-1 ;
    exercice N : appel de 100 au lot 1, 50 payés."""
    ex, l1, l2 = _exercice(db, copro)
    db.add(Mouvement(copropriete_id=copro.id, exercice_id=ex.id, date=date(ex.annee, 3, 1), libelle="Virement",
                     type="encaissement", categorie="charges", montant=300, lot_id=l1.id))
    n = Exercice(copropriete_id=copro.id, annee=AUJOURDHUI.year, cloture=False)
    db.add(n)
    db.flush()
    a = AppelFonds(exercice_id=n.id, libelle="T1", date_emission=date(n.annee, 1, 1),
                   date_echeance=date(n.annee, 1, 15), montant_total=100)
    db.add(a)
    db.flush()
    db.add(AppelLot(appel_id=a.id, lot_id=l1.id, montant_charges=100, montant_fonds_travaux=0))
    db.add(Mouvement(copropriete_id=copro.id, exercice_id=n.id, date=date(n.annee, 1, 20), libelle="Virement",
                     type="encaissement", categorie="charges", montant=50, lot_id=l1.id))
    db.commit()
    return ex, n, l1, l2


def _get(client, token):
    r = client.get("/api/comptes-par-annee", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _annees(ligne):
    return {a["annee"]: (a["appele"], a["paye"], a["solde"], a["non_appele"], a["estime"]) for a in ligne["annees"]}


def test_valeurs_par_annee(client, db, copro_a, syndic_a, token_a):
    ex, n, l1, l2 = _scenario(db, copro_a)
    d = _get(client, token_a)
    assert d["annees"] == [ex.annee, n.annee]
    lignes = {tuple(x["lots"]): x for x in d["lignes"]}
    # Lot 1, N-1 : appelé 630, payé 300 ; non appelé : charges −60, travaux 3 000 (fonds de travaux complet).
    # N : appelé 100, payé 50 ; non appelé −100 (appelé sans dépense : trop appelé).
    assert _annees(lignes[("1",)]) == {ex.annee: (630, 300, 330, 2940, 3270), n.annee: (100, 50, 50, -100, -50)}
    assert _annees(lignes[("2",)]) == {ex.annee: (420, 0, 420, 2010, 2430), n.annee: (0, 0, 0, 0, 0)}
    assert lignes[("1",)]["nom"].startswith("Membre un@test.fr")


def test_la_somme_des_annees_retombe_sur_le_tableau_de_bord(client, db, copro_a, syndic_a, token_a):
    _scenario(db, copro_a)
    d = _get(client, token_a)
    recap = client.get("/api/recap", headers=auth(token_a)).json()
    par_lot = {e["lot"]["numero"]: (e["solde"], e["solde_estime"]) for e in recap["ensembles"]}
    for ligne in d["lignes"]:
        total_solde = round(sum(a["solde"] for a in ligne["annees"]), 2)
        total_estime = round(sum(a["estime"] for a in ligne["annees"]), 2)
        assert (total_solde, total_estime) == par_lot[ligne["lots"][0]]


def test_un_coproprietaire_ne_voit_que_sa_ligne(client, db, copro_a, syndic_a, token_a):
    ex, n, l1, l2 = _scenario(db, copro_a)
    d = _get(client, create_access_token(l2.proprietaire_id, copro_a.id))
    assert [x["lots"] for x in d["lignes"]] == [["2"]]


# ---------- Export PDF : exactement ce qui est affiché ----------
def _pdf(client, token, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(f"/api/comptes-par-annee/pdf?{q}", headers=auth(token))


def _texte(r):
    return " ".join(" ".join((p.extract_text() or "") for p in PdfReader(BytesIO(r.content)).pages).split())


def test_pdf_annee_seule_puis_cumul(client, db, copro_a, syndic_a, token_a):
    ex, n, l1, l2 = _scenario(db, copro_a)
    r = _pdf(client, token_a, annee=ex.annee)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    t = _texte(r)
    assert "Comptes par année" in t and "Résidence A" in t
    assert f"Exercice {ex.annee} (année seule)" in t and "Édité le" in t
    assert "Membre un@test.fr" in t and "Membre deux@test.fr" in t
    assert "lot 1" in t and "lot 2" in t and "Total" in t
    # Année seule : lot 1 appelé 630, non appelé 2 940, aurait dû verser 3 570, versé 300, reste 3 270 ;
    # lot 2 : restes 2 430 ; total : 6 000 dus, 300 versés, 5 700 restants.
    assert "630,00 €" in t and "2 940,00 €" in t and "3 570,00 €" in t
    assert "doit 3 270,00 €" in t and "doit 2 430,00 €" in t and "doit 5 700,00 €" in t
    assert "3 220,00 €" not in t                      # le cumul ne doit pas fuiter dans l'année seule

    r = _pdf(client, token_a, annee=n.annee, cumul=1)
    t = _texte(r)
    assert "Cumul jusqu'à" in t and f"Cumul jusqu'à {n.annee}" in t and "toutes les années" in t
    # Cumul : lot 1 appelé 730, versé 350, reste 3 220 ; total : 6 000 dus, 350 versés, 5 650 restants.
    assert "730,00 €" in t and "3 220,00 €" in t and "5 650,00 €" in t
    assert "doit 3 220,00 €" in t and "doit 5 650,00 €" in t


def test_pdf_d_un_coproprietaire_ne_contient_que_sa_ligne(client, db, copro_a, syndic_a, token_a):
    ex, n, l1, l2 = _scenario(db, copro_a)
    t = _texte(_pdf(client, create_access_token(l2.proprietaire_id, copro_a.id), annee=ex.annee))
    assert "Membre deux@test.fr" in t and "Membre un@test.fr" not in t
    assert "2 430,00 €" in t and "3 570,00 €" not in t and "Total" not in t


def test_pdf_d_une_autre_copropriete_refuse(client, db, copro_a, syndic_a, token_a, token_b):
    ex, *_ = _scenario(db, copro_a)
    assert _pdf(client, token_b, annee=ex.annee).status_code == 404
