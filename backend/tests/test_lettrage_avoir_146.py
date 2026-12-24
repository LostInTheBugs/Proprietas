"""Lettrage des paiements et imputation du crédit constaté en AG (tâche 146, session 2)."""
from datetime import date

from app.core.money import D
from app.core.security import create_access_token
from app.models.appel import AppelFonds, AppelLot
from app.models.exercice import BudgetLine, Exercice
from app.models.lot import Lot
from app.models.mouvement import Mouvement
from app.models.plan_reglement import PlanReglement
from app.services import (comptes_par_annee, plans_reglement as svc, recouvrement, regularisation,
                          reprise)
from tests.conftest import _make_membre, auth

URL_PLANS = "/api/plans-reglement"


def _lot(db, copro, numero, proprio, tantiemes=1000, principal=None):
    lot = Lot(copropriete_id=copro.id, numero=numero, tantiemes=tantiemes,
              proprietaire_id=proprio.id if proprio else None,
              lot_principal_id=principal.id if principal else None)
    db.add(lot)
    db.flush()
    return lot


def _exercice(db, copro, annee, cloture=False, approuve=None):
    ex = Exercice(copropriete_id=copro.id, annee=annee, cloture=cloture, comptes_approuves_le=approuve)
    db.add(ex)
    db.flush()
    return ex


def _plan(client, token, lignes, date_constat="2026-12-12", echeance="2027-07-01"):
    r = client.post(URL_PLANS, json={"libelle": "Sommes dues au 12/12/2026", "date_constat": date_constat,
                                     "echeance": echeance, "lignes": lignes}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _appeler(client, token, plan_id, date_emission="2027-01-05"):
    r = client.post(f"{URL_PLANS}/{plan_id}/arrieres/appeler",
                    json={"date_emission": date_emission}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _mensualites_2027(db, copro, lot):
    ex = db.query(Exercice).filter(Exercice.copropriete_id == copro.id, Exercice.annee == 2027).first()
    if ex is None:
        ex = _exercice(db, copro, 2027)
    copro.fonds_travaux_actif = False
    db.add(BudgetLine(exercice_id=ex.id, libelle="Charges", montant=12000, categorie="charges"))
    db.commit()
    return ex


def _virement(db, copro, ex, lot, montant, le, appel_id=None, libelle="Virement"):
    m = Mouvement(copropriete_id=copro.id, exercice_id=ex.id, date=le, libelle=libelle,
                  type="encaissement", categorie="charges", montant=D(montant), lot_id=lot.id,
                  appel_id=appel_id)
    db.add(m)
    db.commit()
    return m


def _ligne_vent(vent, appel_id):
    return next(l for l in vent["lignes"] if l["appel_id"] == appel_id)


# --------------------------------------------------------------------------- lettrage
def test_lettrage_arrieres_solde_l_appel_et_laisse_les_mensualites_dues(db, client, copro_a, syndic_a, token_a):
    lau = _make_membre(db, "laurence@test.fr", copro_a)
    lot = _lot(db, copro_a, "1", lau)
    ex = _mensualites_2027(db, copro_a, lot)
    r = client.post(f"/api/exercices/{ex.id}/appels/generer", json={"nb_appels": 12}, headers=auth(token_a))
    assert r.status_code == 200 and len(r.json()) == 12
    plan = _plan(client, token_a, [{"lot_id": lot.id, "montant_du": "2177.85"}])
    r = _appeler(client, token_a, plan["id"])
    appel_arr = r["lignes"][0]["appel_id"]
    assert appel_arr

    # Virement de janvier, lettré « arriérés » : l'appel d'arriérés est soldé, les 12 mensualités restent dues.
    _virement(db, copro_a, ex, lot, "2177.85", date(2027, 1, 15), appel_id=appel_arr)
    db.expire_all()
    vent = recouvrement.ventilation_lot(db, copro_a, lot)
    assert _ligne_vent(vent, appel_arr)["restant_du"] == D(0)
    assert _ligne_vent(vent, appel_arr)["lettre"] is True
    mens = [l for l in vent["lignes"] if l["appel_id"] != appel_arr]
    assert len(mens) == 12 and all(l["restant_du"] == D(1000) for l in mens)
    plans = db.query(PlanReglement).filter(PlanReglement.copropriete_id == copro_a.id).all()
    info = svc.calcul_avancement(db, copro_a, plans, date(2027, 12, 31))[(plan["id"], plan["lignes"][0]["id"])]
    assert info["verse"] == D("2177.85") and info["reste"] == D(0)


def test_sans_lettrage_le_fifo_actuel_est_conserve(db, client, copro_a, syndic_a, token_a):
    lau = _make_membre(db, "laurence@test.fr", copro_a)
    lot = _lot(db, copro_a, "1", lau)
    ex = _mensualites_2027(db, copro_a, lot)
    r = client.post(f"/api/exercices/{ex.id}/appels/generer", json={"nb_appels": 12}, headers=auth(token_a))
    assert r.status_code == 200
    plan = _plan(client, token_a, [{"lot_id": lot.id, "montant_du": "2177.85"}])
    appel_arr = _appeler(client, token_a, plan["id"])["lignes"][0]["appel_id"]

    _virement(db, copro_a, ex, lot, "2177.85", date(2027, 1, 15))       # non lettré
    db.expire_all()
    vent = recouvrement.ventilation_lot(db, copro_a, lot)
    assert _ligne_vent(vent, appel_arr)["restant_du"] == D("2177.85")   # arriérés en dernier
    mens = [l for l in vent["lignes"] if l["appel_id"] != appel_arr]
    soldes = sorted(l["restant_du"] for l in mens)
    assert soldes[0] == D(0) and soldes[1] == D(0) and soldes[2] == D("822.15")


def test_lettrage_modifiable_retirable_et_refuse(db, client, copro_a, copro_b, syndic_a, syndic_b,
                                                 token_a, token_b):
    lau = _make_membre(db, "laurence@test.fr", copro_a)
    autre = _make_membre(db, "autre@test.fr", copro_b)
    lot = _lot(db, copro_a, "1", lau)
    lot2 = _lot(db, copro_a, "2", lau)
    lot_b = _lot(db, copro_b, "9", autre)
    ex = _exercice(db, copro_a, 2027)
    ex_b = _exercice(db, copro_b, 2027)
    a1 = AppelFonds(exercice_id=ex.id, libelle="Provisions", date_emission=date(2027, 1, 1),
                    date_echeance=date(2027, 1, 15), montant_total=500, nature="provisions")
    a2 = AppelFonds(exercice_id=ex.id, libelle="Autre lot", date_emission=date(2027, 1, 1),
                    date_echeance=date(2027, 1, 15), montant_total=400, nature="provisions")
    ab = AppelFonds(exercice_id=ex_b.id, libelle="B", date_emission=date(2027, 1, 1),
                    date_echeance=date(2027, 1, 15), montant_total=100, nature="provisions")
    db.add_all([a1, a2, ab])
    db.flush()
    db.add_all([
        AppelLot(appel_id=a1.id, lot_id=lot.id, montant_charges=500, montant_fonds_travaux=0),
        AppelLot(appel_id=a2.id, lot_id=lot2.id, montant_charges=400, montant_fonds_travaux=0),
        AppelLot(appel_id=ab.id, lot_id=lot_b.id, montant_charges=100, montant_fonds_travaux=0),
    ])
    db.commit()
    corps = {"date": "2027-02-01", "libelle": "Virement", "type": "encaissement",
             "categorie": "charges", "montant": 500, "lot_id": lot.id, "appel_id": a1.id}
    r = client.post(f"/api/exercices/{ex.id}/mouvements", json=corps, headers=auth(token_a))
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["appel_id"] == a1.id and m["appel_libelle"] == "Provisions"

    # Retirer le lettrage (modification d'un paiement existant) : 200, plus d'appel.
    r = client.put(f"/api/mouvements/{m['id']}",
                   json={**corps, "appel_id": None, "exercice_id": ex.id}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["appel_id"] is None

    # Appel d'une autre copropriété : 422.
    r = client.put(f"/api/mouvements/{m['id']}",
                   json={**corps, "appel_id": ab.id, "exercice_id": ex.id}, headers=auth(token_a))
    assert r.status_code == 422
    # Lot hors de l'ensemble de l'appel (appel porté par le lot 2 seulement) : 422.
    r = client.put(f"/api/mouvements/{m['id']}",
                   json={**corps, "appel_id": a2.id, "exercice_id": ex.id}, headers=auth(token_a))
    assert r.status_code == 422 and "ensemble" in r.json()["detail"]


def test_paiement_coproprietaire_lettre_sur_un_appel(db, client, copro_a, syndic_a, token_a):
    lau = _make_membre(db, "laurence@test.fr", copro_a)
    lot = _lot(db, copro_a, "1", lau)
    ex = _mensualites_2027(db, copro_a, lot)
    r = client.post(f"/api/exercices/{ex.id}/appels/generer", json={"nb_appels": 12}, headers=auth(token_a))
    assert r.status_code == 200
    plan = _plan(client, token_a, [{"lot_id": lot.id, "montant_du": "2177.85"}])
    appel_arr = _appeler(client, token_a, plan["id"])["lignes"][0]["appel_id"]

    r = client.get(f"/api/paiements/appels?proprietaire_id={lau.id}", headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert any(a["id"] == appel_arr and float(a["restant_du"]) == 2177.85 for a in r.json())
    r = client.get(f"/api/paiements/repartition?proprietaire_id={lau.id}&montant=2177.85&appel_id={appel_arr}",
                   headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert float(r.json()["lots"][0]["propose_charges"]) == 2177.85

    r = client.post("/api/paiements", json={
        "proprietaire_id": lau.id, "date": "2027-01-20", "montant": 2177.85, "libelle": "Virement",
        "appel_id": appel_arr, "repartition": [{"lot_id": lot.id, "montant": 2177.85, "montant_travaux": 0}],
    }, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert all(x["appel_id"] == appel_arr for x in r.json())
    db.expire_all()
    vent = recouvrement.ventilation_lot(db, copro_a, lot)
    assert _ligne_vent(vent, appel_arr)["restant_du"] == D(0)
    assert all(l["restant_du"] == D(1000) for l in vent["lignes"] if l["appel_id"] != appel_arr)


# --------------------------------------------------------------------------- crédit (option 1)
def test_credit_592_83_impute_sur_provisions_sans_toucher_la_tresorerie(db, client, copro_a, syndic_a,
                                                                         token_a):
    fre = _make_membre(db, "fred@test.fr", copro_a)
    lot = _lot(db, copro_a, "1", fre)
    ex = _exercice(db, copro_a, 2027)
    copro_a.fonds_travaux_actif = False
    db.add(BudgetLine(exercice_id=ex.id, libelle="Charges", montant=3938.04, categorie="charges"))
    db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=ex.id, date=date(2027, 6, 1),
                     libelle="Charges", type="depense", categorie="charges", montant=D("3938.04")))
    db.commit()
    r = client.post(f"/api/exercices/{ex.id}/appels/generer", json={"nb_appels": 12}, headers=auth(token_a))
    assert r.status_code == 200 and len(r.json()) == 12
    plan = _plan(client, token_a, [{"lot_id": lot.id, "montant_du": "-592.83"}])
    ligne = plan["lignes"][0]
    tres_avant = dict(reprise.tresorerie(db, copro_a.id))

    r = client.post(f"{URL_PLANS}/{plan['id']}/lignes/{ligne['id']}/imputer-credit",
                    json={"exercice_annee": 2027}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["exercice_annee"] == 2027 and float(res["impute"]) == 592.83
    assert [float(a["montant"]) for a in res["avoirs"]] == [328.17, 264.66]

    db.expire_all()
    avoirs = db.query(Mouvement).filter(Mouvement.categorie == "avoir").order_by(Mouvement.id).all()
    assert len(avoirs) == 2
    assert all(m.hors_banque and m.type == "encaissement" and m.appel_id for m in avoirs)
    assert all("Avoir — crédit constaté en AG" in m.libelle for m in avoirs)

    vent = recouvrement.ventilation_lot(db, copro_a, lot)
    appels = sorted(vent["lignes"], key=lambda l: (l["echeance"], l["appel_id"]))
    assert appels[0]["restant_du"] == D(0) and appels[0]["lettre"] is True
    assert appels[1]["restant_du"] == D("63.51") and appels[1]["lettre"] is True
    assert all(a["restant_du"] == D("328.17") for a in appels[2:])
    assert D(vent["du_charges"]) + D(vent["du_travaux"]) == D("3345.21")

    # Le plan passe la ligne à « crédit imputé », et on ne peut pas l'imputer deux fois.
    r = client.get(f"{URL_PLANS}/{plan['id']}", headers=auth(token_a))
    l = r.json()["lignes"][0]
    assert l["statut"] == "credit_impute" and l["credit_impute"] is True
    assert l["statut_label"] == "Crédit imputé"
    r = client.post(f"{URL_PLANS}/{plan['id']}/lignes/{ligne['id']}/imputer-credit",
                    json={"exercice_annee": 2027}, headers=auth(token_a))
    assert r.status_code == 409

    # Trésorerie bancaire inchangée (aucun mouvement de banque fictif).
    assert dict(reprise.tresorerie(db, copro_a.id)) == tres_avant

    # Comptes par année : le crédit est payé une seule fois (592,83 €), pas deux.
    cpa = comptes_par_annee.calcul(db, copro_a.id)
    ligne_fred = next(x for x in cpa["lignes"] if x["personne_id"] == fre.id)
    annee = next(a for a in ligne_fred["annees"] if a["annee"] == 2027)
    assert annee["appele"] == D("3938.04")
    assert annee["paye"] == D("592.83")
    assert annee["solde"] == D("3345.21")
    assert annee["estime"] == D("3345.21")

    # Régularisation non faussée : les provisions appelées restent 3 938,04 €, écart nul.
    reg = regularisation.calcul(db, db.get(Exercice, ex.id))
    assert reg["total_provisions"] == D("3938.04")
    assert reg["lignes"][0]["ecart"] == D(0)
