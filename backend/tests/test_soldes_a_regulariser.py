"""Soldes incomplets tant que des charges ne sont pas régularisées (demande de Fred, 07/12/2026).

Sur copro-9republique, aucune charge n'avait été appelée depuis 2022 (ni budget, ni régularisation) : la
« Situation par lot » ne comptait que la reprise de 2021 et les virements, et montrait tout le monde en crédit.

- Le récapitulatif liste les exercices dont les charges réelles ne sont pas couvertes : écart non nul entre
  charges réelles et provisions, et pas encore de « Régularisation des charges ». Pour chacun : approuvé ou
  non, clos ou non (le syndic sait quoi faire : saisir l'approbation, puis régulariser).
- Chaque ensemble a un « solde estimé » : son solde plus ses écarts en attente. C'est une estimation : la
  somme ne devient exigible qu'à la régularisation, après l'approbation des comptes (décret de 1967, art. 6-2).
- Les exercices couverts par la base de la reprise de l'historique ne sont pas listés (déjà dans la reprise).
"""
from datetime import date, timedelta

from app.models.exercice import Exercice
from app.models.mouvement import Mouvement
from tests.conftest import auth
from tests.test_regularisation_charges import AUJOURDHUI, _exercice, _url


def _recap(client, token):
    r = client.get("/api/recap", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _estimes(d):
    return {e["lot"]["numero"]: (e["solde"], e["solde_estime"]) for e in d["ensembles"]}


def test_exercice_non_regularise_liste_et_solde_estime(client, db, copro_a, syndic_a, token_a):
    ex, l1, l2 = _exercice(db, copro_a)
    d = _recap(client, token_a)
    assert len(d["a_regulariser"]) == 1
    a = d["a_regulariser"][0]
    assert (a["exercice_id"], a["annee"], a["approuve"], a["cloture"]) == (ex.id, ex.annee, True, True)
    assert (a["charges_reelles"], a["provisions"], a["ecart"]) == (950, 1000, -50)
    # Lot 1 : appels 630, rien payé → solde 630 ; écart -60 → estimé 570. Lot 2 : 420 + 10 → 430.
    assert _estimes(d) == {"1": (630, 570), "2": (420, 430)}


def test_apres_regularisation_plus_rien_en_attente(client, db, copro_a, syndic_a, token_a):
    ex, *_ = _exercice(db, copro_a)
    r = client.post(_url(ex), json={"date_echeance": (AUJOURDHUI + timedelta(days=30)).isoformat()},
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    d = _recap(client, token_a)
    assert d["a_regulariser"] == []
    assert _estimes(d) == {"1": (570, 570), "2": (430, 430)}


def test_sans_provisions_ni_approbation(client, db, copro_a, syndic_a, token_a):
    """Le cas de copro-9republique : des dépenses, aucun appel, comptes pas approuvés."""
    ex, l1, l2 = _exercice(db, copro_a)
    vide = Exercice(copropriete_id=copro_a.id, annee=AUJOURDHUI.year, cloture=False)
    db.add(vide)
    db.flush()
    db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=vide.id, date=date(vide.annee, 1, 2), libelle="EDF",
                     type="depense", categorie="energie", montant=100))
    db.commit()
    d = _recap(client, token_a)
    a = {x["annee"]: x for x in d["a_regulariser"]}
    assert sorted(a) == [ex.annee, vide.annee]
    en_cours = a[vide.annee]
    assert (en_cours["approuve"], en_cours["cloture"]) == (False, False)
    assert (en_cours["charges_reelles"], en_cours["provisions"], en_cours["ecart"]) == (100, 0, 100)
    # 100 € aux tantièmes (600 / 400) en plus des écarts de l'exercice précédent.
    assert _estimes(d) == {"1": (630, 630), "2": (420, 470)}


def test_exercice_sans_ecart_non_liste(client, db, copro_a, syndic_a, token_a):
    vide = Exercice(copropriete_id=copro_a.id, annee=AUJOURDHUI.year, cloture=False)
    db.add(vide)
    db.commit()
    assert _recap(client, token_a)["a_regulariser"] == []
