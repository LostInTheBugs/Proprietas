"""Appel des arriérés constatés en AG depuis un plan de règlement (tâche 146).

Risques couverts :
- R1 : un appel d'arriérés n'est pas une provision de son exercice (régularisation des charges) ;
- R2 : l'estimé « non appelé » ne compte pas deux fois les arriérés une fois appelés ;
- R3 : après l'appel, l'avancement d'une ligne se lit sur les paiements imputés à SON appel (FIFO) ;
- pas de doublon, pas d'appel pour un crédit, isolation entre copropriétés, suppression de l'appel.
"""
import io
from datetime import date

from pypdf import PdfReader

from app.core.money import D
from app.core.security import create_access_token
from app.models.appel import AppelFonds, AppelLot
from app.models.exercice import BudgetLine, Exercice
from app.models.lot import Lot
from app.models.mouvement import Mouvement
from app.models.plan_reglement import PlanReglement, PlanReglementLigne
from app.services import comptes_par_annee, plans_reglement as svc, recouvrement, regularisation
from tests.conftest import _make_membre, auth

URL = "/api/plans-reglement"


def _lot(db, copro, numero, proprio, tantiemes=100, principal=None):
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


def _depense(db, copro, ex, montant, lot=None, categorie="charges"):
    m = Mouvement(copropriete_id=copro.id, exercice_id=ex.id, date=date(ex.annee, 6, 1),
                  libelle="Charges", type="depense", categorie=categorie, montant=montant,
                  lot_id=lot.id if lot else None)
    db.add(m)
    db.flush()
    return m


def _encaissement(db, copro, ex, lot, montant, le):
    m = Mouvement(copropriete_id=copro.id, exercice_id=ex.id, date=le, libelle="Virement",
                  type="encaissement", categorie="charges", montant=montant, lot_id=lot.id)
    db.add(m)
    db.flush()
    return m


def _plan(client, token, lignes, date_constat="2026-12-12", echeance="2027-07-01",
          libelle="Sommes dues au 12/12/2026"):
    r = client.post(URL, json={"libelle": libelle, "date_constat": date_constat, "echeance": echeance,
                               "lignes": lignes}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _appeler(client, token, plan_id, date_emission):
    return client.post(f"{URL}/{plan_id}/arrieres/appeler",
                       json={"date_emission": str(date_emission)}, headers=auth(token))


# ---------------------------------------------------------------- R1
def test_r1_appel_arrieres_non_rembourse_a_la_regularisation(db, client, copro_a, syndic_a, token_a):
    annee = date.today().year
    p = _make_membre(db, "laurence@test.fr", copro_a)
    lot = _lot(db, copro_a, "1", p, tantiemes=1000)
    ex = _exercice(db, copro_a, annee)
    # Provisions 1000 = charges réelles 1000 : écart nul, sauf si l'appel d'arriérés était compté en provisions.
    prov = AppelFonds(exercice_id=ex.id, libelle="Provisions", date_emission=date(annee, 1, 15),
                      date_echeance=date(annee, 1, 15), montant_total=1000, nature="provisions")
    db.add(prov)
    db.flush()
    db.add(AppelLot(appel_id=prov.id, lot_id=lot.id, montant_charges=1000, montant_fonds_travaux=0))
    _depense(db, copro_a, ex, 1000, categorie="charges")
    db.commit()

    plan = _plan(client, token_a, [{"lot_id": lot.id, "montant_du": "500"}])
    r = _appeler(client, token_a, plan["id"], f"{annee}-12-20")
    assert r.status_code == 200, r.text
    assert r.json()["appels_crees"] == 1

    db.expire_all()
    ex_db = db.get(Exercice, ex.id)
    c = regularisation.calcul(db, ex_db)
    assert float(c["total_provisions"]) == 1000.0          # l'appel d'arriérés (500) n'est pas une provision
    assert float(c["lignes"][0]["ecart"]) == 0.0
    # Comptes approuvés : la régularisation ne rend pas 500 € de crédit et refuse de créer un appel.
    ex_db.cloture = True
    ex_db.comptes_approuves_le = date.today()
    db.commit()
    assert float(regularisation.calcul(db, ex_db)["lignes"][0]["ecart"]) == 0.0
    r = client.post(f"/api/exercices/{ex.id}/regularisation", json={"date_echeance": str(date.today())},
                    headers=auth(token_a))
    assert r.status_code == 422, r.text
    assert "Aucun écart" in r.json()["detail"]


# ---------------------------------------------------------------- R2
def test_r2_estime_total_inchange_seul_le_partage_bouge(db, client, copro_a, syndic_a, token_a):
    p1 = _make_membre(db, "laurence@test.fr", copro_a)
    p2 = _make_membre(db, "michelle@test.fr", copro_a)
    l1 = _lot(db, copro_a, "1", p1, tantiemes=600)
    l2 = _lot(db, copro_a, "2", p2, tantiemes=400)
    copro_a.fonds_travaux_actif = False        # cas d'école : seuls les écarts de charges sont estimés
    db.commit()
    ex25 = _exercice(db, copro_a, 2025)
    _depense(db, copro_a, ex25, 1000, categorie="charges")     # 600 / 400 non appelés
    _exercice(db, copro_a, 2027)
    db.commit()

    avant = client.get("/api/recap", headers=auth(token_a)).json()
    est_avant = {e["lot"]["id"]: float(e["solde_estime"]) for e in avant["ensembles"]}
    assert {e["lot"]["id"]: float(e["estime_charges"]) for e in avant["ensembles"]} == {l1.id: 600.0, l2.id: 400.0}
    assert est_avant == {l1.id: 600.0, l2.id: 400.0}
    attente = regularisation.en_attente(db, copro_a.id)
    assert sum(float(v) for a in attente for v in a["ecarts"].values()) == 1000.0
    estime_par_personne = sum(float(a["estime"]) for l in comptes_par_annee.calcul(db, copro_a.id)["lignes"]
                              for a in l["annees"])
    assert estime_par_personne == 1000.0

    plan = _plan(client, token_a, [{"lot_id": l1.id, "montant_du": "600"},
                                   {"lot_id": l2.id, "montant_du": "400"}])
    r = _appeler(client, token_a, plan["id"], "2027-01-05")
    assert r.status_code == 200, r.text
    assert r.json()["appels_crees"] == 2 and float(r.json()["total"]) == 1000.0

    db.expire_all()
    assert regularisation.en_attente(db, copro_a.id) == []     # plus rien de non appelé
    apres = client.get("/api/recap", headers=auth(token_a)).json()
    est_apres = {e["lot"]["id"]: float(e["solde_estime"]) for e in apres["ensembles"]}
    assert est_apres == est_avant                              # l'estimé total par ensemble ne change pas
    for e in apres["ensembles"]:
        assert float(e["estime_charges"]) == 0.0               # le « non appelé » a disparu
        assert float(e["solde"]) == (600.0 if e["lot"]["id"] == l1.id else 400.0)   # il est devenu appelé
    # Comptes par année : cumul estimé inchangé, seul le partage appelé / non appelé bouge.
    d = comptes_par_annee.calcul(db, copro_a.id)
    assert sum(float(a["appele"]) for l in d["lignes"] for a in l["annees"]) == 1000.0
    assert sum(float(a["non_appele"]) for l in d["lignes"] for a in l["annees"]) == 0.0
    assert sum(float(a["estime"]) for l in d["lignes"] for a in l["annees"]) == estime_par_personne


# ---------------------------------------------------------------- R3
def test_r3_provisions_seules_le_reste_d_arrieres_ne_bouge_pas(db, client, copro_a, syndic_a, token_a):
    lau = _make_membre(db, "laurence@test.fr", copro_a)
    lot = _lot(db, copro_a, "1", lau, tantiemes=1000)
    ex = _exercice(db, copro_a, 2027)
    db.add(BudgetLine(exercice_id=ex.id, libelle="Charges", montant=12000, categorie="charges"))
    db.commit()
    r = client.post(f"/api/exercices/{ex.id}/appels/generer", json={"nb_appels": 12}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert len(r.json()) == 12

    plan = _plan(client, token_a, [{"lot_id": lot.id, "montant_du": "2177.85"}])
    r = _appeler(client, token_a, plan["id"], "2027-01-05")
    assert r.status_code == 200, r.text
    assert r.json()["appels_crees"] == 1

    db.expire_all()
    # Le copropriétaire paie ses 12 mensualités de provisions, exactement, une à une.
    parts = (db.query(AppelLot).join(AppelFonds, AppelLot.appel_id == AppelFonds.id)
             .filter(AppelFonds.exercice_id == ex.id, AppelFonds.nature == "provisions",
                     AppelLot.lot_id == lot.id).order_by(AppelFonds.id).all())
    assert len(parts) == 12
    for part in parts:
        montant = D(part.montant_charges or 0) + D(part.montant_fonds_travaux or 0)
        appel = db.get(AppelFonds, part.appel_id)
        _encaissement(db, copro_a, ex, lot, montant, appel.date_echeance)
    db.commit()

    plans = db.query(PlanReglement).filter(PlanReglement.copropriete_id == copro_a.id).all()
    ligne = plans[0].lignes[0]
    av = svc.calcul_avancement(db, copro_a, plans, date(2027, 12, 31))
    info = av[(plan["id"], ligne.id)]
    assert info["appele"] is True
    assert info["verse"] == D(0)
    assert info["reste"] == D("2177.85")        # les provisions seules ne réduisent pas les arriérés
    vent = recouvrement.ventilation_lot(db, copro_a, lot)
    ligne_arr = next(l for l in vent["lignes"] if l["appel_id"] == info["appel_id"])
    assert ligne_arr["restant_du"] == D("2177.85")

    # Un versement EN PLUS des provisions s'impute sur l'appel d'arriérés.
    _encaissement(db, copro_a, ex, lot, 500, date(2027, 12, 31))
    db.commit()
    av = svc.calcul_avancement(db, copro_a, plans, date(2027, 12, 31))
    assert av[(plan["id"], ligne.id)]["verse"] == D("500")
    assert av[(plan["id"], ligne.id)]["reste"] == D("1677.85")


# ---------------------------------------------------------------- pas de doublon, crédit, aperçu
def test_apercu_pas_de_doublon_et_pas_d_appel_pour_un_credit(db, client, copro_a, syndic_a, token_a):
    fre = _make_membre(db, "fred@test.fr", copro_a)
    lau = _make_membre(db, "laurence@test.fr", copro_a)
    lf = _lot(db, copro_a, "1", fre, tantiemes=500)
    ll = _lot(db, copro_a, "2", lau, tantiemes=500)
    ex = _exercice(db, copro_a, 2027)
    db.commit()
    plan = _plan(client, token_a, [{"lot_id": lf.id, "montant_du": "-592.83"},
                                   {"lot_id": ll.id, "montant_du": "2177.85"}])
    r = client.get(f"{URL}/{plan['id']}/arrieres/apercu", params={"date_emission": "2027-01-05"},
                   headers=auth(token_a))
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["exercice_annee"] == 2027 and a["nb_crees"] == 1 and float(a["total"]) == 2177.85
    assert {x["lot_id"]: x["action"] for x in a["lignes"]} == {lf.id: "credit", ll.id: "creer"}

    r = _appeler(client, token_a, plan["id"], "2027-01-05")
    assert r.status_code == 200 and r.json()["appels_crees"] == 1
    assert float(r.json()["total"]) == 2177.85
    r = _appeler(client, token_a, plan["id"], "2027-01-05")
    assert r.status_code == 200 and r.json()["appels_crees"] == 0       # aucun doublon

    db.expire_all()
    appels = db.query(AppelFonds).filter(AppelFonds.exercice_id == ex.id).all()
    assert len(appels) == 1
    appel = appels[0]
    assert appel.nature == "arrieres" and "Arriérés constatés en AG" in appel.libelle
    assert float(appel.montant_total) == 2177.85
    assert float(appel.fonds_travaux_montant or 0) == 0 and appel.inclut_fonds_travaux is False
    assert appel.cle_id is None and appel.date_echeance == date(2027, 7, 1)
    parts = db.query(AppelLot).filter(AppelLot.appel_id == appel.id).all()
    assert len(parts) == 1
    assert parts[0].lot_id == ll.id and float(parts[0].montant_charges) == 2177.85
    assert float(parts[0].montant_fonds_travaux or 0) == 0
    lignes = {l.lot_id: l for l in db.query(PlanReglementLigne)
              .filter(PlanReglementLigne.plan_id == plan["id"]).all()}
    assert lignes[lf.id].appel_id is None            # crédit : aucun appel
    assert lignes[ll.id].appel_id == appel.id
    r = client.get(f"{URL}/{plan['id']}", headers=auth(token_a))
    d = {l["lot_id"]: l for l in r.json()["lignes"]}
    assert d[lf.id]["appel_id"] is None and d[lf.id]["appele"] is False
    assert d[ll.id]["appel_id"] == appel.id and d[ll.id]["appele"] is True
    assert d[ll.id]["appel_exercice_annee"] == 2027
    # La liste du plan : chaque ligne annonce son appel ou son statut.
    assert [l["appele"] for l in r.json()["lignes"]].count(True) == 1


# ---------------------------------------------------------------- exercice et plan
def test_refus_exercice_absent_clos_ou_plan_clos(db, client, copro_a, syndic_a, token_a):
    p = _make_membre(db, "laurence@test.fr", copro_a)
    lot = _lot(db, copro_a, "1", p)
    _exercice(db, copro_a, 2027, cloture=True)
    db.commit()
    plan = _plan(client, token_a, [{"lot_id": lot.id, "montant_du": "100"}])
    r = _appeler(client, token_a, plan["id"], "2027-01-05")
    assert r.status_code == 422 and "clôturé" in r.json()["detail"]

    plan2 = _plan(client, token_a, [{"lot_id": lot.id, "montant_du": "100"}], libelle="Autre")
    r = _appeler(client, token_a, plan2["id"], "2031-01-05")
    assert r.status_code == 422 and "Aucun exercice 2031" in r.json()["detail"]

    _exercice(db, copro_a, 2028)
    db.commit()
    client.put(f"{URL}/{plan2['id']}", json={"statut": "clos"}, headers=auth(token_a))
    r = _appeler(client, token_a, plan2["id"], "2028-01-05")
    assert r.status_code == 409 and "Plan clos" in r.json()["detail"]


# ---------------------------------------------------------------- suppression (tâche 144)
def test_supprimer_l_appel_libere_la_ligne_du_plan(db, client, copro_a, syndic_a, token_a):
    p = _make_membre(db, "laurence@test.fr", copro_a)
    lot = _lot(db, copro_a, "1", p)
    ex = _exercice(db, copro_a, 2027)
    db.commit()
    plan = _plan(client, token_a, [{"lot_id": lot.id, "montant_du": "2177.85"}])
    r = _appeler(client, token_a, plan["id"], "2027-01-05")
    assert r.status_code == 200 and r.json()["appels_crees"] == 1
    appel_id = r.json()["lignes"][0]["appel_id"]
    ligne_id = plan["lignes"][0]["id"]

    # Un appel d'arriérés ne se modifie pas (il vient du plan) : 422.
    r = client.put(f"/api/appels/{appel_id}",
                   json={"libelle": "x", "date_emission": "2027-01-05", "montant_total": "2177.85"},
                   headers=auth(token_a))
    assert r.status_code == 422 and "arriérés" in r.json()["detail"]

    r = client.delete(f"/api/appels/{appel_id}", headers=auth(token_a))
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(AppelFonds, appel_id) is None
    assert db.get(PlanReglementLigne, ligne_id).appel_id is None
    r = client.get(f"{URL}/{plan['id']}", headers=auth(token_a))
    ligne = r.json()["lignes"][0]
    assert ligne["appel_id"] is None and ligne["appele"] is False
    # La ligne redevient « non appelée » : l'avancement reprend le calcul estimé (tous encaissements).
    _encaissement(db, copro_a, ex, lot, 300, date(2027, 6, 1))
    db.commit()
    plans = db.query(PlanReglement).filter(PlanReglement.copropriete_id == copro_a.id).all()
    av = svc.calcul_avancement(db, copro_a, plans, date(2027, 6, 2))
    assert av[(plan["id"], ligne_id)]["appele"] is False
    assert av[(plan["id"], ligne_id)]["verse"] == D("300")
    assert av[(plan["id"], ligne_id)]["reste"] == D("1877.85")


# ---------------------------------------------------------------- isolation
def test_isolation_entre_coproprietes_et_droits(db, client, copro_a, copro_b, syndic_a, syndic_b,
                                                 token_a, token_b):
    lau = _make_membre(db, "laurence@test.fr", copro_a)
    autre = _make_membre(db, "autre@test.fr", copro_b)
    la = _lot(db, copro_a, "1", lau)
    _lot(db, copro_b, "9", autre)
    exa = _exercice(db, copro_a, 2027)
    exb = _exercice(db, copro_b, 2027)
    db.commit()
    plan = _plan(client, token_a, [{"lot_id": la.id, "montant_du": "2177.85"}])

    r = client.get(f"{URL}/{plan['id']}/arrieres/apercu", params={"date_emission": "2027-01-05"},
                   headers=auth(token_b))
    assert r.status_code == 404
    assert _appeler(client, token_b, plan["id"], "2027-01-05").status_code == 404

    tl = create_access_token(lau.id, copro_a.id)
    r = client.get(f"{URL}/{plan['id']}/arrieres/apercu", params={"date_emission": "2027-01-05"},
                   headers=auth(tl))
    assert r.status_code == 403
    assert _appeler(client, tl, plan["id"], "2027-01-05").status_code == 403

    db.expire_all()
    assert db.query(AppelFonds).filter(AppelFonds.exercice_id == exb.id).count() == 0
    assert db.query(AppelFonds).filter(AppelFonds.exercice_id == exa.id).count() == 0
    # Le syndic de la copropriété crée bien son appel, isolé dans sa copropriété.
    r = _appeler(client, token_a, plan["id"], "2027-01-05")
    assert r.status_code == 200 and r.json()["appels_crees"] == 1
    db.expire_all()
    assert db.query(AppelFonds).filter(AppelFonds.exercice_id == exb.id).count() == 0
    assert db.query(AppelFonds).filter(AppelFonds.exercice_id == exa.id).count() == 1


# ---------------------------------------------------------------- rappels et courrier PDF
def test_rappel_et_courrier_pdf_reprennent_le_reste_de_l_appel(db, client, copro_a, syndic_a, token_a):
    lau = _make_membre(db, "laurence@test.fr", copro_a)
    lau.prenom, lau.nom, lau.adresse = "Laurence", "Martin", "2 rue des Acacias, 69003 Lyon"
    lot = _lot(db, copro_a, "1", lau)
    ex = _exercice(db, copro_a, 2027)
    db.commit()
    plan = _plan(client, token_a, [{"lot_id": lot.id, "montant_du": "2177.85"}])
    r = _appeler(client, token_a, plan["id"], "2027-01-05")
    assert r.status_code == 200 and r.json()["appels_crees"] == 1
    _encaissement(db, copro_a, ex, lot, 500, date(2027, 2, 10))
    db.commit()

    r = client.get(f"{URL}/{plan['id']}", headers=auth(token_a))
    ligne = r.json()["lignes"][0]
    assert float(ligne["verse"]) == 500.0 and float(ligne["reste"]) == 1677.85

    r = client.post(f"{URL}/{plan['id']}/rappels/apercu", json={}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    corps = r.json()["destinataires"][0]["corps"]
    assert "1 677,85 €" in corps and "500,00 €" in corps

    r = client.get(f"{URL}/{plan['id']}/courriers.pdf?ligne_id={ligne['id']}", headers=auth(token_a))
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    texte = " ".join((PdfReader(io.BytesIO(r.content)).pages[0].extract_text() or "").split())
    assert "Laurence Martin" in texte and "1 677,85 €" in texte and "500,00 €" in texte
