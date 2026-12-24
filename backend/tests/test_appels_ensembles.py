"""API des appels de fonds : chaque part porte le rattachement à son ensemble (lot principal +
annexes, services/ensembles.py) et le nom du propriétaire de l'ensemble, sans fuite entre
copropriétés.
"""
from app.models.exercice import Exercice
from app.models.appel import AppelFonds
from app.models.lot import Lot
from tests.conftest import _make_membre, auth
from tests.test_ensembles_lots import _copro, _ensemble


def _nom(u) -> str:
    return f"{u.prenom or ''} {u.nom or ''}".strip()


def test_parts_d_un_appel_portent_l_ensemble(client, db, copro_a, syndic_a, token_a):
    martin, petit, lots, ex = _copro(db, copro_a)
    _ensemble(client, token_a, lots)
    appels = client.get(f"/api/exercices/{ex.id}/appels", headers=auth(token_a)).json()
    assert len(appels) == 1
    parts = {p["lot_numero"]: p for p in appels[0]["parts"]}
    assert set(parts) == {"1", "12", "25", "2"}
    # Annexes : lot principal de rattachement et son numéro ; principal et lot seul : null.
    for numero in ("12", "25"):
        assert parts[numero]["lot_principal_id"] == lots["1"].id
        assert parts[numero]["lot_principal_numero"] == "1"
    assert parts["1"]["lot_principal_id"] is None and parts["1"]["lot_principal_numero"] == ""
    assert parts["2"]["lot_principal_id"] is None
    # Propriétaire de l'ensemble (celui du lot principal), sur chaque part de l'ensemble.
    for numero in ("1", "12", "25"):
        assert parts[numero]["proprietaire_nom"] == _nom(martin)
    assert parts["2"]["proprietaire_nom"] == _nom(petit)
    # Le regroupement ne change pas les parts : sommes de l'ensemble et total de l'appel.
    ensemble = [parts[n] for n in ("1", "12", "25")]
    assert round(sum(p["montant_charges"] for p in ensemble), 2) == 350.0
    assert round(sum(p["montant_charges"] for p in parts.values()), 2) == appels[0]["montant_total"] == 550.0


def test_plusieurs_encaissements_imputes_appel_paye(client, db, copro_a, syndic_a, token_a):
    """`_etat_mouvements` rend un NOMBRE d'encaissements : `paye` reste un booléen (avant, deux
    encaissements imputés sur un appel faisaient échouer la sérialisation en 500)."""
    from datetime import date
    from app.models.mouvement import Mouvement
    from tests.test_ensembles_lots import Y

    martin, _, lots, ex = _copro(db, copro_a)
    appel = db.query(AppelFonds).filter(AppelFonds.exercice_id == ex.id).one()
    for jour in (20, 21):
        db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=ex.id, date=date(Y, 1, jour),
                         libelle="Virement", type="encaissement", categorie="charges", montant=100,
                         lot_id=lots["1"].id, appel_id=appel.id))
    db.commit()
    r = client.get(f"/api/exercices/{ex.id}/appels", headers=auth(token_a))
    assert r.status_code == 200, r.text
    [out] = r.json()
    assert out["paye"] is True and out["nb_mouvements"] == 2


def test_rattachement_hors_copropriete_jamais_expose(client, db, copro_a, copro_b, syndic_a, token_a):
    martin, _, lots, ex = _copro(db, copro_a)
    autre = _make_membre(db, "autre@test.fr", copro_b)
    etranger = Lot(copropriete_id=copro_b.id, numero="99", tantiemes=10, proprietaire_id=autre.id)
    db.add(etranger)
    db.commit()
    # Donnée incohérente (hors API, qui refuse le rattachement entre copropriétés) : le lot
    # principal appartient à une autre copropriété.
    lots["12"].lot_principal_id = etranger.id
    db.commit()
    parts = {p["lot_numero"]: p for p in
             client.get(f"/api/exercices/{ex.id}/appels", headers=auth(token_a)).json()[0]["parts"]}
    # Le rattachement étranger est ignoré : ni l'id ni le nom de l'autre copropriété ne sortent.
    assert parts["12"]["lot_principal_id"] is None
    assert parts["12"]["lot_principal_numero"] == ""
    assert parts["12"]["proprietaire_nom"] == _nom(martin)
    assert etranger.id != parts["12"]["lot_principal_id"]
    assert _nom(autre) not in str(parts)
    # Et l'exercice d'une autre copropriété reste hors de portée (404).
    ex_b = Exercice(copropriete_id=copro_b.id, annee=2026, cloture=False)
    db.add(ex_b)
    db.commit()
    assert client.get(f"/api/exercices/{ex_b.id}/appels", headers=auth(token_a)).status_code == 404
