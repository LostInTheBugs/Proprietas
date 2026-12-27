"""Tâche 159 — garde unique « exercice ouvert » sur toutes les écritures comptables.

- Un exercice clôturé ou dont les comptes sont approuvés ($AG) ne reçoit plus aucune écriture :
  mouvement (création, modification, suppression, reclassement, lettrage, paiement copropriétaire,
  transfert vers le fonds de travaux, avoir, facture à payer), appel (création, modification,
  suppression, génération, régénération, arriérés).
- La date d'une opération doit appartenir à l'année de son exercice ; seule exception, les appels
  de provisions émis en N−1 pour l'exercice N (émission au 1er du mois précédent, tâche 151).
- Le transfert ne se rabat plus sur le dernier exercice quand celui de l'année n'existe pas : 422
  « Créez l'exercice AAAA ».
- Un exercice ouvert fonctionne comme avant (non-régression).
"""
from datetime import date

from app.models.appel import AppelFonds, AppelLot
from app.models.exercice import BudgetLine, Exercice
from app.models.lot import Lot
from app.models.mouvement import Mouvement
from tests.conftest import _make_membre, auth

Y = date.today().year
URL_PLANS = "/api/plans-reglement"


def _lot(db, copro, numero="1", tantiemes=1000, proprio=None):
    lot = Lot(copropriete_id=copro.id, numero=numero, tantiemes=tantiemes,
              proprietaire_id=proprio.id if proprio else None)
    db.add(lot)
    db.commit()
    return lot


def _ex(db, copro, annee, cloture=False, approuve=None):
    ex = Exercice(copropriete_id=copro.id, annee=annee, cloture=cloture,
                  comptes_approuves_le=approuve)
    db.add(ex)
    db.commit()
    return ex


def _verrous(db, copro):
    """Un exercice clôturé (Y−1) et un exercice clôturé dont les comptes sont approuvés (Y−2)."""
    return [
        (_ex(db, copro, Y - 1, cloture=True), "clôturé"),
        (_ex(db, copro, Y - 2, cloture=True, approuve=date(Y - 1, 6, 15)), "approuvés"),
    ]


def test_mouvement_creation_modification_suppression_lettrage_refuses(client, db, copro_a, token_a):
    lot = _lot(db, copro_a)
    ex_ouvert = _ex(db, copro_a, Y)
    appel = AppelFonds(exercice_id=ex_ouvert.id, libelle="Provisions", date_emission=date(Y, 1, 5),
                       date_echeance=date(Y, 1, 5), montant_total=100)
    db.add(appel)
    db.flush()
    db.add(AppelLot(appel_id=appel.id, lot_id=lot.id, montant_charges=100, montant_fonds_travaux=0))
    db.commit()
    for ex, mot in _verrous(db, copro_a):
        corps = {"date": f"{ex.annee}-06-01", "libelle": "EDF", "type": "depense",
                 "categorie": "energie", "montant": 100}
        r = client.post(f"/api/exercices/{ex.id}/mouvements", json=corps, headers=auth(token_a))
        assert r.status_code == 422, r.text
        assert f"L'exercice {ex.annee}" in r.json()["detail"] and mot in r.json()["detail"]
        m = Mouvement(copropriete_id=copro_a.id, exercice_id=ex.id, date=date(ex.annee, 3, 1),
                      libelle="Existant", type="depense", categorie="charges", montant=50, lot_id=lot.id)
        db.add(m)
        db.commit()
        modif = {"date": f"{ex.annee}-03-01", "libelle": "Modifié", "type": "depense",
                 "categorie": "charges", "montant": 50}
        r = client.put(f"/api/mouvements/{m.id}", json=modif, headers=auth(token_a))
        assert r.status_code == 422 and mot in r.json()["detail"], r.text
        # Lettrage vers un appel d'un exercice ouvert : refusé (l'exercice du mouvement est verrouillé).
        r = client.put(f"/api/mouvements/{m.id}", json={**modif, "appel_id": appel.id}, headers=auth(token_a))
        assert r.status_code == 422 and mot in r.json()["detail"], r.text
        r = client.delete(f"/api/mouvements/{m.id}", headers=auth(token_a))
        assert r.status_code == 422 and mot in r.json()["detail"], r.text
        db.expire_all()
        encore = db.get(Mouvement, m.id)
        assert encore is not None and encore.libelle == "Existant"


def test_transfert_refuse_sur_exercice_cloture_ou_approuve(client, db, copro_a, token_a):
    for ex, mot in _verrous(db, copro_a):
        for corps in ({"date": f"{ex.annee}-06-01", "montant": "125.00"},
                      {"date": f"{ex.annee}-06-01", "montant": "125.00", "exercice_id": ex.id}):
            r = client.post("/api/copro/transfert-fonds-travaux", json=corps, headers=auth(token_a))
            assert r.status_code == 422 and mot in r.json()["detail"], r.text
    assert db.query(Mouvement).filter(Mouvement.type == "transfert").count() == 0


def test_transfert_sans_exercice_de_l_annee_refuse_sans_rabattement(client, db, copro_a, token_a):
    _ex(db, copro_a, Y - 1, cloture=True)
    r = client.post("/api/copro/transfert-fonds-travaux",
                    json={"date": f"{Y}-01-03", "montant": "125.00"}, headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert f"Créez l'exercice {Y}" in r.json()["detail"]
    assert db.query(Mouvement).filter(Mouvement.type == "transfert").count() == 0
    ex_ouvert = _ex(db, copro_a, Y)
    r = client.post("/api/copro/transfert-fonds-travaux",
                    json={"date": f"{Y}-01-03", "montant": "125.00"}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["exercice_id"] == ex_ouvert.id


def test_paiement_refuse_sur_exercice_clos_ou_approuve(client, db, copro_a, token_a):
    proprio = _make_membre(db, "paye159@test.fr", copro_a)
    lot = _lot(db, copro_a, proprio=proprio)
    for ex, mot in _verrous(db, copro_a):
        corps = {"proprietaire_id": proprio.id, "date": f"{ex.annee}-05-02", "montant": 50,
                 "libelle": "Virement", "repartition": [{"lot_id": lot.id, "montant": 50}]}
        r = client.post("/api/paiements", json=corps, headers=auth(token_a))
        assert r.status_code == 422 and mot in r.json()["detail"], r.text
    assert db.query(Mouvement).count() == 0


def test_paiement_annee_passee_sans_exercice_refuse(client, db, copro_a, token_a):
    proprio = _make_membre(db, "passe159@test.fr", copro_a)
    lot = _lot(db, copro_a, proprio=proprio)
    corps = {"proprietaire_id": proprio.id, "date": f"{Y - 1}-12-30", "montant": 10, "libelle": "Virement",
             "repartition": [{"lot_id": lot.id, "montant": 10}]}
    r = client.post("/api/paiements", json=corps, headers=auth(token_a))
    assert r.status_code == 422 and "clôturé" in r.json()["detail"], r.text
    assert db.query(Mouvement).count() == 0


def test_appels_ecritures_refusees_sur_exercice_verrouille(client, db, copro_a, token_a):
    lot = _lot(db, copro_a)
    for ex, mot in _verrous(db, copro_a):
        r = client.post(f"/api/exercices/{ex.id}/appels", headers=auth(token_a), json={
            "libelle": "Provisions", "date_emission": f"{ex.annee}-01-10",
            "date_echeance": f"{ex.annee}-01-15", "montant_total": 100})
        assert r.status_code == 422 and mot in r.json()["detail"], r.text
        appel = AppelFonds(exercice_id=ex.id, libelle="Provisions", date_emission=date(ex.annee, 1, 10),
                           date_echeance=date(ex.annee, 1, 15), montant_total=100)
        db.add(appel)
        db.flush()
        db.add(AppelLot(appel_id=appel.id, lot_id=lot.id, montant_charges=100, montant_fonds_travaux=0))
        db.add(BudgetLine(exercice_id=ex.id, libelle="Budget", montant=1200))
        db.commit()
        r = client.put(f"/api/appels/{appel.id}", headers=auth(token_a), json={
            "libelle": "Modifié", "date_emission": f"{ex.annee}-01-10",
            "date_echeance": f"{ex.annee}-01-15", "montant_total": 100})
        assert r.status_code == 422 and mot in r.json()["detail"], r.text
        r = client.delete(f"/api/appels/{appel.id}", headers=auth(token_a))
        assert r.status_code == 422 and mot in r.json()["detail"], r.text
        r = client.post(f"/api/exercices/{ex.id}/appels/generer", json={"nb_appels": 4}, headers=auth(token_a))
        assert r.status_code == 422 and mot in r.json()["detail"], r.text
        r = client.post(f"/api/exercices/{ex.id}/appels/regenerer", json={"nb_appels": 4}, headers=auth(token_a))
        assert r.status_code == 422 and mot in r.json()["detail"], r.text


def test_reclassement_refuse_si_source_ou_cible_verrouillee(client, db, copro_a, token_a):
    _lot(db, copro_a)
    ex_clos = _ex(db, copro_a, Y - 1, cloture=True)
    ex_ouvert = _ex(db, copro_a, Y)
    # Source clôturée : le reclassement lui-même est refusé.
    m_clos = Mouvement(copropriete_id=copro_a.id, exercice_id=ex_clos.id, date=date(Y, 2, 1),
                       libelle="Mauvais exercice", type="depense", categorie="charges", montant=10)
    db.add(m_clos)
    db.commit()
    r = client.post(f"/api/exercices/{ex_clos.id}/mouvements/reclasser", json={"simuler": False},
                    headers=auth(token_a))
    assert r.status_code == 422 and "clôturé" in r.json()["detail"], r.text
    db.expire_all()
    assert db.get(Mouvement, m_clos.id).exercice_id == ex_clos.id
    # Cible clôturée : un mouvement de l'exercice ouvert daté de Y−1 ne peut pas y être déplacé.
    m_ouvert = Mouvement(copropriete_id=copro_a.id, exercice_id=ex_ouvert.id, date=date(Y - 1, 11, 3),
                         libelle="Décalé", type="depense", categorie="charges", montant=20)
    db.add(m_ouvert)
    db.commit()
    r = client.post(f"/api/exercices/{ex_ouvert.id}/mouvements/reclasser", json={"simuler": False},
                    headers=auth(token_a))
    assert r.status_code == 422 and "clôturé" in r.json()["detail"], r.text
    db.expire_all()
    assert db.get(Mouvement, m_ouvert.id).exercice_id == ex_ouvert.id
    # Cible approuvée : même refus.
    _ex(db, copro_a, Y - 2, cloture=True, approuve=date(Y - 1, 6, 15))
    m_ouvert.date = date(Y - 2, 11, 3)
    db.commit()
    r = client.post(f"/api/exercices/{ex_ouvert.id}/mouvements/reclasser", json={"simuler": False},
                    headers=auth(token_a))
    assert r.status_code == 422 and "approuvés" in r.json()["detail"], r.text
    db.expire_all()
    assert db.get(Mouvement, m_ouvert.id).exercice_id == ex_ouvert.id


def test_date_hors_annee_de_l_exercice_refusee(client, db, copro_a, token_a):
    _lot(db, copro_a)
    ex = _ex(db, copro_a, Y)
    base = {"libelle": "EDF", "type": "depense", "categorie": "energie", "montant": 100}
    for jour in (f"{Y - 1}-12-31", f"{Y + 1}-01-01"):
        r = client.post(f"/api/exercices/{ex.id}/mouvements", json={**base, "date": jour},
                        headers=auth(token_a))
        assert r.status_code == 422 and "n'appartient pas à l'exercice" in r.json()["detail"], r.text
    m = client.post(f"/api/exercices/{ex.id}/mouvements", json={**base, "date": f"{Y}-02-01"},
                    headers=auth(token_a))
    assert m.status_code == 200, m.text
    r = client.put(f"/api/mouvements/{m.json()['id']}", json={**base, "date": f"{Y - 1}-12-31"},
                   headers=auth(token_a))
    assert r.status_code == 422 and "n'appartient pas à l'exercice" in r.json()["detail"], r.text
    # Appel manuel hors année : l'exception N−1 ne vaut que pour les provisions, pas pour les travaux.
    r = client.post(f"/api/exercices/{ex.id}/appels", headers=auth(token_a), json={
        "libelle": "Travaux", "date_emission": f"{Y - 1}-12-01",
        "date_echeance": f"{Y}-01-15", "montant_total": 100, "nature": "travaux"})
    assert r.status_code == 422 and "n'appartient pas à l'exercice" in r.json()["detail"], r.text
    # Provisions hors de l'année N−1 : refusé aussi.
    r = client.post(f"/api/exercices/{ex.id}/appels", headers=auth(token_a), json={
        "libelle": "Provisions", "date_emission": f"{Y - 2}-12-01",
        "date_echeance": f"{Y}-01-15", "montant_total": 100})
    assert r.status_code == 422 and "n'appartient pas à l'exercice" in r.json()["detail"], r.text
    # Transfert vers un exercice explicite dont l'année ne porte pas la date.
    r = client.post("/api/copro/transfert-fonds-travaux", headers=auth(token_a),
                    json={"date": f"{Y - 1}-12-15", "montant": "50.00", "exercice_id": ex.id})
    assert r.status_code == 422 and "n'appartient pas à l'exercice" in r.json()["detail"], r.text


def test_appel_provisions_emis_en_n_moins_1_accepte(client, db, copro_a, token_a):
    _lot(db, copro_a)
    ex = _ex(db, copro_a, Y + 1)
    r = client.post(f"/api/exercices/{ex.id}/appels", headers=auth(token_a), json={
        "libelle": "Provisions — janvier", "date_emission": f"{Y}-12-01",
        "date_echeance": f"{Y + 1}-01-05", "montant_total": 100})
    assert r.status_code == 200, r.text
    # La modification d'un appel de provisions garde la même exception.
    r = client.put(f"/api/appels/{r.json()['id']}", headers=auth(token_a), json={
        "libelle": "Provisions — janvier (modifié)", "date_emission": f"{Y}-12-01",
        "date_echeance": f"{Y + 1}-01-05", "montant_total": 120})
    assert r.status_code == 200, r.text
    # La génération de l'exercice N+2 émet le 01/12/N+1 : acceptée (provisions, N−1).
    ex2 = _ex(db, copro_a, Y + 2)
    db.add(BudgetLine(exercice_id=ex2.id, libelle="Budget", montant=1200))
    db.commit()
    r = client.post(f"/api/exercices/{ex2.id}/appels/generer", json={"nb_appels": 4}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert any(a["date_emission"] == f"{Y + 1}-12-01" for a in r.json())


def test_avoir_et_arrieres_refuses_sur_exercice_verrouille(client, db, copro_a, token_a):
    proprio = _make_membre(db, "credit159@test.fr", copro_a)
    lot = _lot(db, copro_a, proprio=proprio)
    for ex, mot in _verrous(db, copro_a):
        appel = AppelFonds(exercice_id=ex.id, libelle="Provisions", date_emission=date(ex.annee, 1, 10),
                           date_echeance=date(ex.annee, 1, 15), montant_total=200)
        db.add(appel)
        db.flush()
        db.add(AppelLot(appel_id=appel.id, lot_id=lot.id, montant_charges=200, montant_fonds_travaux=0))
        db.commit()
        plan = client.post(URL_PLANS, headers=auth(token_a), json={
            "libelle": f"Crédit {ex.annee}", "date_constat": f"{ex.annee}-12-12",
            "echeance": f"{Y}-07-01", "lignes": [{"lot_id": lot.id, "montant_du": "-50.00"}]})
        assert plan.status_code == 200, plan.text
        p = plan.json()
        r = client.post(f"{URL_PLANS}/{p['id']}/lignes/{p['lignes'][0]['id']}/imputer-credit",
                        json={"exercice_annee": ex.annee}, headers=auth(token_a))
        assert r.status_code == 422 and mot in r.json()["detail"], r.text
        plan2 = client.post(URL_PLANS, headers=auth(token_a), json={
            "libelle": f"Arriérés {ex.annee}", "date_constat": f"{ex.annee}-12-12",
            "echeance": f"{Y}-07-01", "lignes": [{"lot_id": lot.id, "montant_du": "50.00"}]})
        assert plan2.status_code == 200, plan2.text
        p2 = plan2.json()
        r = client.post(f"{URL_PLANS}/{p2['id']}/arrieres/appeler",
                        json={"date_emission": f"{ex.annee}-12-20"}, headers=auth(token_a))
        assert r.status_code == 422 and mot in r.json()["detail"], r.text


def test_exercice_ouvert_fonctionne_comme_avant(client, db, copro_a, token_a):
    proprio = _make_membre(db, "ouvert159@test.fr", copro_a)
    lot = _lot(db, copro_a, proprio=proprio)
    ex = _ex(db, copro_a, Y)
    corps = {"date": f"{Y}-02-01", "libelle": "EDF", "type": "depense", "categorie": "energie", "montant": 100}
    r = client.post(f"/api/exercices/{ex.id}/mouvements", json=corps, headers=auth(token_a))
    assert r.status_code == 200, r.text
    m = r.json()
    r = client.put(f"/api/mouvements/{m['id']}", json={**corps, "libelle": "EDF modifié"}, headers=auth(token_a))
    assert r.status_code == 200 and r.json()["libelle"] == "EDF modifié"
    r = client.post(f"/api/exercices/{ex.id}/appels", headers=auth(token_a), json={
        "libelle": "Provisions", "date_emission": f"{Y}-01-10",
        "date_echeance": f"{Y}-01-15", "montant_total": 100})
    assert r.status_code == 200, r.text
    r = client.delete(f"/api/appels/{r.json()['id']}", headers=auth(token_a))
    assert r.status_code == 200, r.text
    r = client.post("/api/copro/transfert-fonds-travaux", headers=auth(token_a),
                    json={"date": f"{Y}-02-02", "montant": "25.00"})
    assert r.status_code == 200 and r.json()["exercice_id"] == ex.id
    r = client.post("/api/paiements", headers=auth(token_a), json={
        "proprietaire_id": proprio.id, "date": f"{Y}-05-02", "montant": 30, "libelle": "Virement",
        "repartition": [{"lot_id": lot.id, "montant": 30}]})
    assert r.status_code == 200, r.text
    r = client.delete(f"/api/mouvements/{m['id']}", headers=auth(token_a))
    assert r.status_code == 200
