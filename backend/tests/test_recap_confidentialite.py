"""Confidentialité de /api/recap (« Situation par lot » du tableau de bord).

Le syndic garde la vue complète ; un copropriétaire ne reçoit que ses lots et ses ensembles
(lot principal + annexes), et les totaux des paiements de tous les lots (encaissé de l'exercice,
cotisations au fonds de travaux) lui sont masqués (`None`) : avec deux copropriétaires, ils
permettraient de déduire ce que l'autre a payé. Les agrégats collectifs (budget, dépenses,
trésorerie, exercices à régulariser, nombre de lots) restent visibles.
"""
from datetime import date

from app.core.security import create_access_token
from app.models.exercice import Exercice
from app.models.lot import Lot
from tests.conftest import _make_membre, auth
from tests.test_ensembles_lots import _copro, _ensemble

Y = date.today().year


def _tok(user, copro):
    return create_access_token(user.id, copro.id)


def _recap(client, token):
    r = client.get("/api/recap", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def test_coproprietaire_ne_voit_que_ses_ensembles_annexe_comprise(client, db, copro_a, syndic_a, token_a):
    martin, petit, lots, ex = _copro(db, copro_a)
    _ensemble(client, token_a, lots)          # lot 12 (cave) et lot 25 (garage) rattachés au lot 1
    d = _recap(client, _tok(martin, copro_a))
    assert [e["lot"]["numero"] for e in d["ensembles"]] == ["1"]
    ens = d["ensembles"][0]
    assert [a["numero"] for a in ens["annexes"]] == ["12", "25"]
    assert sorted(l["lot"]["numero"] for l in d["lots"]) == ["1", "12", "25"]
    assert ens["solde"] == 30                  # 300 + 30 + 20 appelés, 320 payés
    assert ens["encaisse"] == 320
    # Totaux de tous les lots : masqués pour un copropriétaire.
    assert d["encaisse"] is None
    assert d["fonds_travaux_encaisse"] is None
    # Agrégats collectifs de la copropriété : conservés.
    assert d["budget_previsionnel"] == 0
    assert d["depense"] == 0
    assert d["solde_caisse"] == 320
    assert d["tresorerie_syndicat"] == 320
    assert d["nb_lots"] == 4
    assert d["appels_en_cours"] == 1
    assert d["exercice_id"] == ex.id and d["annee"] == ex.annee


def test_autre_coproprietaire_ne_voit_que_son_lot(client, db, copro_a, syndic_a, token_a):
    martin, petit, lots, ex = _copro(db, copro_a)
    _ensemble(client, token_a, lots)
    d = _recap(client, _tok(petit, copro_a))
    assert [(e["lot"]["numero"], [a["numero"] for a in e["annexes"]]) for e in d["ensembles"]] == [("2", [])]
    assert [l["lot"]["numero"] for l in d["lots"]] == ["2"]
    assert d["ensembles"][0]["solde"] == 200
    assert d["encaisse"] is None
    assert d["tresorerie_syndicat"] == 320     # agrégat collectif, identique pour tous


def test_syndic_recoit_toute_la_copropriete(client, db, copro_a, syndic_a, token_a):
    martin, petit, lots, ex = _copro(db, copro_a)
    _ensemble(client, token_a, lots)
    d = _recap(client, token_a)
    assert [(e["lot"]["numero"], [a["numero"] for a in e["annexes"]]) for e in d["ensembles"]] == [
        ("1", ["12", "25"]), ("2", [])]
    assert sorted(l["lot"]["numero"] for l in d["lots"]) == ["1", "12", "2", "25"]
    assert d["encaisse"] == 320
    assert d["fonds_travaux_encaisse"] == 0
    assert d["tresorerie_syndicat"] == 320
    assert d["depense"] == 0 and d["solde_caisse"] == 320
    assert d["budget_previsionnel"] == 0
    assert d["nb_lots"] == 4
    assert d["appels_en_cours"] == 1
    assert d["exercice_id"] == ex.id and d["annee"] == ex.annee
    assert d["ensembles"][0]["solde"] == 30 and d["ensembles"][1]["solde"] == 200


def test_isolation_entre_coproprietes(client, db, copro_a, copro_b, syndic_a, token_a):
    martin, petit, lots, ex = _copro(db, copro_a)
    _ensemble(client, token_a, lots)
    autre = _make_membre(db, "autre.b@test.fr", copro_b)
    lot_b = Lot(copropriete_id=copro_b.id, numero="9", designation="Studio", type="appartement",
                tantiemes=100, proprietaire_id=autre.id)
    db.add(lot_b)
    db.add(Exercice(copropriete_id=copro_b.id, annee=Y, cloture=False))
    db.commit()
    d = _recap(client, _tok(martin, copro_a))
    ids_b = {lot_b.id}
    assert {l["lot"]["id"] for l in d["lots"]} == {lots["1"].id, lots["12"].id, lots["25"].id}
    assert not ({l["lot"]["id"] for l in d["lots"]} & ids_b)
    assert not ({e["lot"]["id"] for e in d["ensembles"]} & ids_b)
    # Le copropriétaire de la copropriété B ne voit que son lot, jamais ceux de A.
    d_b = _recap(client, _tok(autre, copro_b))
    assert [l["lot"]["id"] for l in d_b["lots"]] == [lot_b.id]
    assert [e["lot"]["numero"] for e in d_b["ensembles"]] == ["9"]
