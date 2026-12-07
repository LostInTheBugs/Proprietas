"""Sommes pas encore appelées aux lots : signalées, et cumulées dans un solde estimé (demandes de Fred, 07/12/2026).

Sur copro-9republique, aucune somme n'avait été appelée depuis 2022 (ni budget, ni régularisation, ni appel de
travaux, ni cotisation au fonds de travaux) : la « Situation par lot » montrait tout le monde en crédit.

Par exercice postérieur à la base de la reprise de l'historique :
- charges et travaux : dû = charges courantes + travaux (répartis par leur clé, ou imputés à un lot) ; appelé =
  toutes les parts « charges » des appels de l'exercice, appel de régularisation compris. Écart = dû − appelé.
  Les travaux ne passent pas par la régularisation (appel distinct) : sans appel de travaux, ils restent dus même
  après la régularisation de l'exercice.
- fonds de travaux (s'il est actif) : cotisation = taux × budget voté de l'exercice ; sans budget voté, taux ×
  charges courantes réelles (choix de Fred). Manquant = cotisation − parts « fonds de travaux » appelées, aux
  tantièmes généraux.
- un exercice est listé si l'un des deux n'est pas nul. Solde estimé = solde + écarts + fonds de travaux manquant.
  C'est une estimation : ces sommes ne deviennent dues qu'une fois appelées (régularisation après approbation des
  comptes, appel de travaux, cotisation votée).
"""
from datetime import date, timedelta

from app.models.exercice import BudgetLine, Exercice
from app.models.mouvement import Mouvement
from tests.conftest import auth
from tests.test_regularisation_charges import AUJOURDHUI, _exercice, _url


def _recap(client, token):
    r = client.get("/api/recap", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _estimes(d):
    return {e["lot"]["numero"]: (e["solde"], e["solde_estime"]) for e in d["ensembles"]}


def _exercice_vide(db, copro):
    ex = Exercice(copropriete_id=copro.id, annee=AUJOURDHUI.year, cloture=False)
    db.add(ex)
    db.flush()
    return ex


def test_charges_et_travaux_non_appeles(client, db, copro_a, syndic_a, token_a):
    """Fixture : charges courantes 540 / 410, travaux 5 000 communs (3 000 / 2 000), appelé 600 / 400 ;
    fonds de travaux : 5 % de 950 = 47,50, appelé 50 → rien ne manque."""
    ex, l1, l2 = _exercice(db, copro_a)
    d = _recap(client, token_a)
    assert len(d["a_regulariser"]) == 1
    a = d["a_regulariser"][0]
    assert (a["exercice_id"], a["annee"], a["approuve"], a["cloture"], a["regularise"]) == (ex.id, ex.annee, True, True,
                                                                                             False)
    assert (a["charges_reelles"], a["travaux"], a["provisions"], a["ecart"]) == (950, 5000, 1000, 4950)
    assert (a["fonds_travaux_du"], a["fonds_travaux_appele"], a["fonds_travaux_manquant"]) == (47.5, 50, 0)
    # Lot 1 : solde 630 + (540 + 3 000 − 600) = 3 570. Lot 2 : 420 + (410 + 2 000 − 400) = 2 430.
    assert _estimes(d) == {"1": (630, 3570), "2": (420, 2430)}


def test_travaux_toujours_dus_apres_regularisation(client, db, copro_a, syndic_a, token_a):
    ex, *_ = _exercice(db, copro_a)
    r = client.post(_url(ex), json={"date_echeance": (AUJOURDHUI + timedelta(days=30)).isoformat()},
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    d = _recap(client, token_a)
    a = d["a_regulariser"][0]
    assert (a["regularise"], a["provisions"], a["ecart"]) == (True, 950, 5000)
    # La régularisation (−60 / +10) passe dans le solde ; les travaux restent dans l'estimé.
    assert _estimes(d) == {"1": (570, 3570), "2": (430, 2430)}


def test_sans_budget_fonds_de_travaux_sur_les_charges(client, db, copro_a, syndic_a, token_a):
    """Le cas de copro-9republique : des dépenses, aucun appel, pas de budget."""
    ex, l1, l2 = _exercice(db, copro_a)
    vide = _exercice_vide(db, copro_a)
    db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=vide.id, date=date(vide.annee, 1, 2), libelle="EDF",
                     type="depense", categorie="energie", montant=100))
    db.commit()
    d = _recap(client, token_a)
    a = {x["annee"]: x for x in d["a_regulariser"]}
    assert sorted(a) == [ex.annee, vide.annee]
    en_cours = a[vide.annee]
    assert (en_cours["approuve"], en_cours["cloture"]) == (False, False)
    assert (en_cours["charges_reelles"], en_cours["provisions"], en_cours["ecart"]) == (100, 0, 100)
    assert (en_cours["fonds_travaux_du"], en_cours["fonds_travaux_appele"], en_cours["fonds_travaux_manquant"]) == (5, 0, 5)
    # Lot 1 : 3 570 + 60 + 3 (fonds de travaux) = 3 633. Lot 2 : 2 430 + 40 + 2 = 2 472.
    assert _estimes(d) == {"1": (630, 3633), "2": (420, 2472)}


def test_fonds_de_travaux_sur_le_budget_vote(client, db, copro_a, syndic_a, token_a):
    _, l1, l2 = _exercice(db, copro_a)
    vide = _exercice_vide(db, copro_a)
    db.add(BudgetLine(exercice_id=vide.id, libelle="Charges", montant=1000))
    db.commit()
    a = {x["annee"]: x for x in _recap(client, token_a)["a_regulariser"]}[vide.annee]
    assert (a["ecart"], a["fonds_travaux_du"], a["fonds_travaux_manquant"]) == (0, 50, 50)
    # 50 € aux tantièmes (600 / 400) : 30 / 20.
    assert _estimes(_recap(client, token_a)) == {"1": (630, 3600), "2": (420, 2450)}


def test_fonds_de_travaux_inactif(client, db, copro_a, syndic_a, token_a):
    _exercice(db, copro_a)
    vide = _exercice_vide(db, copro_a)
    db.add(BudgetLine(exercice_id=vide.id, libelle="Charges", montant=1000))
    copro_a.fonds_travaux_actif = False
    db.commit()
    assert [x["annee"] for x in _recap(client, token_a)["a_regulariser"]] == [AUJOURDHUI.year - 1]


def test_exercice_sans_rien_non_liste(client, db, copro_a, syndic_a, token_a):
    _exercice_vide(db, copro_a)
    db.commit()
    assert _recap(client, token_a)["a_regulariser"] == []
