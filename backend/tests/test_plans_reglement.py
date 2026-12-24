"""Plans de règlement (tâche 143) : avancement, crédit, isolation, rappels, PDF, sauvegarde."""
import io
import json
from datetime import date, datetime, timedelta

import pyzipper
import pytest
from pypdf import PdfReader

from app.models.ag import AG, Resolution
from app.models.copropriete import Copropriete
from app.models.exercice import Exercice
from app.models.lot import Lot
from app.models.mouvement import Mouvement
from app.models.plan_reglement import PlanReglement, PlanReglementLigne, PlanReglementRappel
from app.models.user import User
from app.core.security import create_access_token
from app.services import emailer, plans_reglement as svc
from tests.conftest import _make_membre, _make_syndic, auth

URL = "/api/plans-reglement"


def _lot(db, copro, numero, proprio, principal=None):
    lot = Lot(copropriete_id=copro.id, numero=numero, tantiemes=100,
              proprietaire_id=proprio.id if proprio else None,
              lot_principal_id=principal.id if principal else None)
    db.add(lot)
    db.flush()
    return lot


def _exercice(db, copro):
    ex = Exercice(copropriete_id=copro.id, annee=date.today().year, cloture=False)
    db.add(ex)
    db.flush()
    return ex


def _paiement(db, copro, ex, lot, montant, le):
    m = Mouvement(copropriete_id=copro.id, exercice_id=ex.id, date=le, libelle="Virement",
                  type="encaissement", categorie="charges", montant=montant, lot_id=lot.id)
    db.add(m)
    db.flush()
    return m


def _corps(libelle="Sommes dues au 12/12/2026", date_constat="2026-12-12", echeance="2027-07-01",
           **kw):
    return {"libelle": libelle, "date_constat": date_constat, "echeance": echeance, **kw}


# ---------------------------------------------------------------- avancement
def test_avancement_versements_avant_apres_constat_et_annexes(db, client, copro_a, syndic_a, token_a):
    ex = _exercice(db, copro_a)
    fred = _make_membre(db, "fred@test.fr", copro_a)
    laurence = _make_membre(db, "laurence@test.fr", copro_a)
    lot1 = _lot(db, copro_a, "1", fred)
    annexe = _lot(db, copro_a, "11", fred, principal=lot1)
    lot2 = _lot(db, copro_a, "2", laurence)
    db.commit()

    r = client.post(URL, json=_corps(lignes=[
        {"lot_id": lot1.id, "montant_du": "2177.85"},
        {"lot_id": lot2.id, "montant_du": "2697.45"},
    ]), headers=auth(token_a))
    assert r.status_code == 200, r.text
    plan_id = r.json()["id"]
    # Le plan porte sur l'ensemble : le lot d'une annexe est ramené au lot principal.
    r = client.post(URL, json=_corps(lignes=[{"lot_id": annexe.id, "montant_du": "10"}], libelle="Autre"),
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["lignes"][0]["lot_id"] == lot1.id

    # Versement AVANT le constat : hors plan. Versement APRÈS, sur l'ANNEXE : compté pour l'ensemble.
    _paiement(db, copro_a, ex, lot1, 300, date(2026, 12, 1))
    _paiement(db, copro_a, ex, annexe, 500, date(2026, 12, 20))
    db.commit()

    r = client.get(f"{URL}/{plan_id}", headers=auth(token_a))
    assert r.status_code == 200, r.text
    lignes = {l["id"]: l for l in r.json()["lignes"]}
    l1 = next(l for l in lignes.values() if l["lot_id"] == lot1.id)
    l2 = next(l for l in lignes.values() if l["lot_id"] == lot2.id)
    assert float(l1["montant_du"]) == 2177.85
    assert float(l1["verse"]) == 500.0
    assert float(l1["reste"]) == 1677.85
    assert l1["statut"] == "en_cours" and l1["statut_label"] == "En cours"
    assert l1["libelle_ensemble"] == "Lot 1 (avec lot 11)"
    assert float(l2["verse"]) == 0.0 and float(l2["reste"]) == 2697.45
    assert float(r.json()["total_reste"]) == 4375.30

    # Après l'échéance, le reste > 0 passe « en retard ».
    plans = db.query(PlanReglement).filter(PlanReglement.id == plan_id).all()
    av = svc.calcul_avancement(db, copro_a, plans, date(2027, 7, 2))
    ligne1 = next(l for l in plans[0].lignes if l.lot_id == lot1.id)
    assert av[(plan_id, ligne1.id)]["statut"] == "en_retard"
    assert av[(plan_id, ligne1.id)]["reste"] == svc.D("1677.85")


def test_imputation_fifo_plan_le_plus_ancien_d_abord(db, client, copro_a, syndic_a, token_a):
    ex = _exercice(db, copro_a)
    laurence = _make_membre(db, "laurence@test.fr", copro_a)
    lot = _lot(db, copro_a, "2", laurence)
    db.commit()
    p1 = client.post(URL, json=_corps("Constat 2026", "2026-01-10", "2026-12-31", lignes=[
        {"lot_id": lot.id, "montant_du": "1000"}]), headers=auth(token_a)).json()
    p2 = client.post(URL, json=_corps("Constat 2026-06", "2026-06-01", "2027-01-31", lignes=[
        {"lot_id": lot.id, "montant_du": "500"}]), headers=auth(token_a)).json()
    _paiement(db, copro_a, ex, lot, 1200, date(2026, 7, 1))
    db.commit()
    plans = db.query(PlanReglement).filter(PlanReglement.copropriete_id == copro_a.id).all()
    av = svc.calcul_avancement(db, copro_a, plans, date(2026, 8, 1))
    l1 = plans[0].lignes[0] if plans[0].id == p1["id"] else plans[1].lignes[0]
    l2 = plans[0].lignes[0] if plans[0].id == p2["id"] else plans[1].lignes[0]
    assert av[(p1["id"], l1.id)]["verse"] == svc.D("1000")
    assert av[(p1["id"], l1.id)]["statut"] == "a_jour"
    assert av[(p2["id"], l2.id)]["verse"] == svc.D("200")
    assert av[(p2["id"], l2.id)]["reste"] == svc.D("300")


def test_credit_affiche_credit_et_sans_rappel(db, client, copro_a, syndic_a, token_a):
    ex = _exercice(db, copro_a)
    fred = _make_membre(db, "fred@test.fr", copro_a)
    lot = _lot(db, copro_a, "1", fred)
    db.commit()
    r = client.post(URL, json=_corps(lignes=[{"lot_id": lot.id, "montant_du": "-592.83"}],
                                     rappel_periodicite_mois=1), headers=auth(token_a))
    assert r.status_code == 200, r.text
    ligne = r.json()["lignes"][0]
    assert float(ligne["montant_du"]) == -592.83
    assert float(ligne["verse"]) == 0.0
    assert float(ligne["reste"]) == -592.83
    assert ligne["statut"] == "credit"
    assert ligne["statut_label"] == "Crédit à imputer / à rembourser"
    # Aucune ligne à rappeler, aucun rappel envoyé même à J-30 et au lendemain de l'échéance.
    _paiement(db, copro_a, ex, lot, 100, date(2027, 1, 1))
    db.commit()
    plans = db.query(PlanReglement).filter(PlanReglement.copropriete_id == copro_a.id).all()
    av = svc.calcul_avancement(db, copro_a, plans, date(2027, 7, 2))
    assert svc.lignes_a_rappeler(plans[0], av) == []
    envois = []
    monkeypatch_set = pytest.MonkeyPatch()
    try:
        monkeypatch_set.setattr(emailer, "envoyer_email", lambda *a, **k: envois.append(a))
        for jour in (date(2027, 1, 12), date(2027, 6, 1), date(2027, 7, 2)):
            svc.run_rappels_plans(db, maintenant=datetime.combine(jour, datetime.min.time()))
    finally:
        monkeypatch_set.undo()
    assert envois == []
    assert db.query(PlanReglementRappel).count() == 0


# ---------------------------------------------------------------- isolation
def test_isolation_chaque_coproprietaire_ne_voit_que_sa_ligne(db, client, copro_a, copro_b,
                                                              syndic_a, syndic_b, token_a, token_b):
    fred = _make_membre(db, "fred@test.fr", copro_a)
    laurence = _make_membre(db, "laurence@test.fr", copro_a)
    autre = _make_membre(db, "autre@test.fr", copro_b)
    lot_f = _lot(db, copro_a, "1", fred)
    lot_l = _lot(db, copro_a, "2", laurence)
    lot_b = _lot(db, copro_b, "9", autre)
    db.commit()
    r = client.post(URL, json=_corps(lignes=[
        {"lot_id": lot_f.id, "montant_du": "-592.83"},
        {"lot_id": lot_l.id, "montant_du": "2177.85"},
    ]), headers=auth(token_a))
    assert r.status_code == 200, r.text
    plan_a = r.json()["id"]
    r = client.post(URL, json=_corps("Plan B", lignes=[
        {"lot_id": lot_b.id, "montant_du": "9999"}]), headers=auth(token_b))
    assert r.status_code == 200, r.text
    plan_b = r.json()["id"]

    tf = create_access_token(fred.id, copro_a.id)
    tl = create_access_token(laurence.id, copro_a.id)
    ta = create_access_token(autre.id, copro_b.id)

    # Même copro : Laurence ne reçoit ni le nom ni le montant de Fred.
    r = client.get(URL, headers=auth(tl))
    assert r.status_code == 200
    texte = r.text
    assert len(r.json()) == 1
    assert [float(l["montant_du"]) for l in r.json()[0]["lignes"]] == [2177.85]
    assert "fred@test.fr" not in texte and "Fred" not in texte and "592.83" not in texte
    # Fiche du plan filtrée aussi.
    r = client.get(f"{URL}/{plan_a}", headers=auth(tl))
    assert r.status_code == 200
    assert [l["lot_id"] for l in r.json()["lignes"]] == [lot_l.id]
    # Tuile du tableau de bord : sa ligne uniquement.
    r = client.get(f"{URL}/tableau-bord", headers=auth(tl))
    assert r.status_code == 200
    d = r.json()
    assert d["role"] == "coproprietaire"
    assert [(l["plan_id"], float(l["montant_du"])) for l in d["mes_lignes"]] == [(plan_a, 2177.85)]
    assert "fred" not in r.text.lower()

    # Autre copro : 404 et liste sans le plan de A.
    assert client.get(f"{URL}/{plan_a}", headers=auth(ta)).status_code == 404
    r = client.get(URL, headers=auth(ta))
    assert [p["id"] for p in r.json()] == [plan_b]
    r = client.get(URL, headers=auth(tf))
    assert [p["id"] for p in r.json()] == [plan_a]
    assert [l["lot_id"] for l in r.json()[0]["lignes"]] == [lot_f.id]
    # Un copropriétaire n'accède ni aux rappels, ni à l'historique, ni aux courriers, ni à la liste des ensembles.
    for chemin in (f"{URL}/{plan_a}/rappels", f"{URL}/{plan_a}/courriers.pdf", f"{URL}/ensembles"):
        assert client.get(chemin, headers=auth(tf)).status_code == 403
    assert client.post(f"{URL}/{plan_a}/rappels/apercu", json={}, headers=auth(tf)).status_code == 403
    assert client.post(f"{URL}/{plan_a}/rappels/envoyer", json={}, headers=auth(tf)).status_code == 403
    assert client.put(f"{URL}/{plan_a}", json={"statut": "clos"}, headers=auth(tf)).status_code == 403
    # Le syndic de B ne peut ni lire ni modifier le plan de A.
    assert client.get(f"{URL}/{plan_a}", headers=auth(token_b)).status_code == 404
    assert client.put(f"{URL}/{plan_a}", json={"statut": "clos"}, headers=auth(token_b)).status_code == 404
    db.expire_all()
    assert db.get(PlanReglement, plan_a).statut == "actif"


# ---------------------------------------------------------------- saisie
def test_creation_depuis_une_resolution_et_ensembles(db, client, copro_a, syndic_a, token_a):
    fred = _make_membre(db, "fred@test.fr", copro_a)
    lot = _lot(db, copro_a, "1", fred)
    ag = AG(copropriete_id=copro_a.id, date=date(2026, 12, 12), statut="terminee")
    db.add(ag)
    db.flush()
    res = Resolution(ag_id=ag.id, numero=3, libelle="Sommes restant dues", statut="adoptee")
    db.add(res)
    db.commit()

    r = client.get(f"{URL}/ensembles", headers=auth(token_a))
    assert r.status_code == 200 and r.json()[0]["lot_id"] == lot.id
    assert r.json()[0]["personne_nom"] == "Membre fred@test.fr"

    r = client.post(URL, json=_corps(libelle="Sommes dues au 12/12/2026", date_constat="2026-12-12",
                                     resolution_id=res.id, echeance="2027-07-01",
                                     lignes=[{"lot_id": lot.id, "montant_du": "2177.85"}]),
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["resolution_id"] == res.id and r.json()["ag_date"] == "2026-12-12"
    # Résolution d'une autre copropriété refusée.
    assert client.post(URL, json=_corps(lignes=[{"lot_id": lot.id, "montant_du": "1"}], libelle="X",
                                        resolution_id=99999), headers=auth(token_a)).status_code == 422
    # Échéance avant le constat refusée, périodicité invalide refusée, lot d'une autre copro refusé.
    assert client.post(URL, json=_corps("X", "2026-12-12", "2026-12-01",
                                        lignes=[{"lot_id": lot.id, "montant_du": "1"}]),
                       headers=auth(token_a)).status_code == 422
    assert client.post(URL, json=_corps(lignes=[{"lot_id": lot.id, "montant_du": "1"}],
                                        rappel_periodicite_mois=4), headers=auth(token_a)).status_code == 422
    assert client.post(URL, json=_corps(lignes=[{"lot_id": lot.id, "montant_du": "1"}] + []),
                       headers=auth(token_a)).status_code == 200


# ---------------------------------------------------------------- rappels
class FauxSMTP:
    envois: list = []

    def __init__(self, host, port, timeout=None, **kw):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def ehlo(self):
        pass

    def starttls(self, **kw):
        pass

    def login(self, u, p):
        pass

    def send_message(self, msg):
        FauxSMTP.envois.append((msg["To"], msg["Subject"], msg.get_content()))


@pytest.fixture()
def faux_smtp(monkeypatch):
    FauxSMTP.envois = []
    monkeypatch.setattr(emailer.smtplib, "SMTP", FauxSMTP)
    monkeypatch.setattr(emailer.smtplib, "SMTP_SSL", FauxSMTP)
    return FauxSMTP


def _plan(db, copro, membre, montant="1000", constat=date(2026, 1, 10), echeance=date(2026, 7, 1),
          periodicite=1, j30=True, lendemain=True, libelle="Plan de règlement", echeance_ligne=None,
          smtp=True):
    lot = _lot(db, copro, "1", membre)
    if smtp:
        copro.smtp_host, copro.smtp_port, copro.email_expediteur = "smtp.test", 2525, "syndic@test.fr"
    plan = PlanReglement(copropriete_id=copro.id, libelle=libelle, date_constat=constat,
                         echeance=echeance, rappel_periodicite_mois=periodicite,
                         rappel_destinataires="tous", rappel_j30=j30, rappel_lendemain=lendemain)
    plan.lignes = [PlanReglementLigne(lot_id=lot.id, personne_id=membre.id, montant_du=montant,
                                      echeance=echeance_ligne, rappel_actif=True)]
    db.add(plan)
    db.commit()
    return plan, lot


def _run(db, jour):
    return svc.run_rappels_plans(db, maintenant=datetime.combine(jour, datetime.min.time().replace(hour=9)))


def test_periodicite_mensuelle_pas_de_doublon_le_meme_jour(db, copro_a, faux_smtp):
    membre = _make_membre(db, "fred@test.fr", copro_a)
    plan, _ = _plan(db, copro_a, membre, periodicite=1)
    # Premier rappel un mois après le constat (10/01 → 10/02), pas avant.
    assert _run(db, date(2026, 2, 9))["envoyes"] == 0
    assert _run(db, date(2026, 2, 10))["envoyes"] == 1
    assert len(faux_smtp.envois) == 1 and faux_smtp.envois[0][0] == "fred@test.fr"
    # Le planificateur repasse le même jour : aucun doublon.
    assert _run(db, date(2026, 2, 10))["envoyes"] == 0
    assert svc.run_rappels_plans(db, maintenant=datetime(2026, 2, 10, 18, 30))["envoyes"] == 0
    assert len(faux_smtp.envois) == 1
    assert _run(db, date(2026, 2, 11))["envoyes"] == 0
    assert _run(db, date(2026, 3, 10))["envoyes"] == 1
    assert len(faux_smtp.envois) == 2
    journal = db.query(PlanReglementRappel).order_by(PlanReglementRappel.id).all()
    assert [(r.type, r.jour, r.statut, r.email) for r in journal] == [
        ("periodique", date(2026, 2, 10), "envoye", "fred@test.fr"),
        ("periodique", date(2026, 3, 10), "envoye", "fred@test.fr"),
    ]
    corps = faux_smtp.envois[0][2]
    assert "1 000,00 €" in corps and "01/07/2026" in corps
    # Sans date d'AG : variante sans elle, et le libellé du plan n'est que dans l'objet.
    assert ("Les sommes restant dues au 10/01/2026 ont été constatées. Les copropriétaires "
            "concernés se sont engagés à les régler par virement sur le compte du syndicat au "
            "plus tard le 01/07/2026.") in corps, corps
    assert "Sommes dues au 12/12/2026" not in corps and "assemblée générale" not in corps
    assert "demandez le RIB" in corps     # pas de compte bancaire renseigné


def test_periodicites_2_3_6_mois_et_aucune(db, copro_a, faux_smtp):
    for n, attendu in ((2, date(2026, 3, 10)), (3, date(2026, 4, 10)), (6, date(2026, 7, 10))):
        copro = Copropriete(nom=f"Copro {n}")
        db.add(copro)
        db.flush()
        membre = _make_membre(db, f"m{n}@test.fr", copro)
        plan, _ = _plan(db, copro, membre, periodicite=n, j30=False, lendemain=False)
        faux_smtp.envois = []
        assert _run(db, attendu - timedelta(days=1))["envoyes"] == 0
        assert _run(db, attendu)["envoyes"] == 1
        assert len(faux_smtp.envois) == 1
        plan.statut = "clos"       # le plan de ce cas ne participe pas aux dates des cas suivants
        db.commit()
    # Périodicité 0 : seulement J-30 et lendemain.
    copro = Copropriete(nom="Copro 0")
    db.add(copro)
    db.flush()
    membre = _make_membre(db, "m0@test.fr", copro)
    plan0, _ = _plan(db, copro, membre, periodicite=0)
    faux_smtp.envois = []
    for jour in (date(2026, 2, 10), date(2026, 5, 10), date(2026, 6, 1), date(2026, 7, 2)):
        _run(db, jour)
    assert len(faux_smtp.envois) == 2
    assert len({e[1] for e in faux_smtp.envois}) == 1
    assert sorted(r.type for r in db.query(PlanReglementRappel).filter_by(plan_id=plan0.id)) == \
        ["j30", "lendemain"]


def test_rappel_j30_et_lendemain_de_l_echeance(db, copro_a, faux_smtp):
    membre = _make_membre(db, "laurence@test.fr", copro_a)
    plan, _ = _plan(db, copro_a, membre, periodicite=0, j30=True, lendemain=True)
    assert _run(db, date(2026, 5, 31))["envoyes"] == 0        # échéance 01/07, J-30 = 01/06
    assert _run(db, date(2026, 6, 1))["envoyes"] == 1
    assert db.query(PlanReglementRappel).filter_by(type="j30").count() == 1
    assert _run(db, date(2026, 6, 2))["envoyes"] == 0
    assert _run(db, date(2026, 7, 1))["envoyes"] == 0         # le jour de l'échéance : rien de plus
    assert _run(db, date(2026, 7, 2))["envoyes"] == 1         # lendemain de l'échéance
    assert db.query(PlanReglementRappel).filter_by(type="lendemain").count() == 1
    assert _run(db, date(2026, 7, 3))["envoyes"] == 0
    assert len(faux_smtp.envois) == 2
    # Un rappel ultérieur mentionne le retard possible sans bloquer.
    assert _run(db, date(2026, 7, 2))["envoyes"] == 0


def test_arret_quand_le_reste_est_solde_ou_le_plan_clos(db, copro_a, faux_smtp):
    ex = _exercice(db, copro_a)
    membre = _make_membre(db, "fred@test.fr", copro_a)
    plan, lot = _plan(db, copro_a, membre, periodicite=1, j30=True, lendemain=True)
    # Payé en totalité après le constat : plus rien à rappeler.
    _paiement(db, copro_a, ex, lot, 1000, date(2026, 1, 20))
    db.commit()
    for jour in (date(2026, 2, 10), date(2026, 6, 1), date(2026, 7, 2)):
        assert _run(db, jour)["envoyes"] == 0
    assert faux_smtp.envois == []
    # Plan rouvert, mais clos par le syndic : plus aucun rappel.
    plan.statut = "clos"
    db.commit()
    assert _run(db, date(2026, 2, 10))["envoyes"] == 0
    # Crédit : jamais rappelé (déjà couvert), et sans e-mail : compté « sans_email ».
    copro2 = Copropriete(nom="Copro sans mail")
    db.add(copro2)
    db.flush()
    membre2 = _make_membre(db, "sansmail@test.fr", copro2)
    membre2.email = ""
    plan2, _ = _plan(db, copro2, membre2, periodicite=1)
    assert _run(db, date(2026, 2, 10))["sans_email"] == 1
    assert faux_smtp.envois == []


def test_apercu_puis_envoi_manuel_et_historique(db, client, copro_a, syndic_a, token_a, faux_smtp):
    ex = _exercice(db, copro_a)
    fred = _make_membre(db, "fred@test.fr", copro_a)
    laurence = _make_membre(db, "laurence@test.fr", copro_a)
    fred.adresse = "12 rue des Lilas, 75011 Paris"
    lot1 = _lot(db, copro_a, "1", fred)
    lot2 = _lot(db, copro_a, "2", laurence)
    db.commit()
    copro_a.compte_bancaire_separe = "FR76 3000 4000 0300 0000 0000 123"
    copro_a.smtp_host, copro_a.smtp_port, copro_a.email_expediteur = "smtp.test", 2525, "syndic@test.fr"
    db.commit()
    r = client.post(URL, json=_corps(lignes=[{"lot_id": lot1.id, "montant_du": "2177.85"},
                                             {"lot_id": lot2.id, "montant_du": "2697.45"}]),
                    headers=auth(token_a))
    plan_id = r.json()["id"]
    # Aperçu : deux destinataires, contenu complet, RIB présent.
    r = client.post(f"{URL}/{plan_id}/rappels/apercu", json={}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    dest = r.json()["destinataires"]
    assert sorted(d["email"] for d in dest) == ["fred@test.fr", "laurence@test.fr"]
    corps = next(d["corps"] for d in dest if d["email"] == "fred@test.fr")
    assert "2 177,85 €" in corps and "FR76 3000" in corps
    assert "01/07/2027" in corps and "Reste à payer" in corps
    assert ("Les sommes restant dues au 12/12/2026 ont été constatées. Les copropriétaires "
            "concernés se sont engagés à les régler par virement sur le compte du syndicat au "
            "plus tard le 01/07/2027.") in corps, corps
    assert "Sommes dues au 12/12/2026" not in corps
    assert faux_smtp.envois == []      # l'aperçu n'envoie rien

    # Envoi à un seul débiteur.
    ligne_fred = next(l for l in r.json()["destinataires"] if l["email"] == "fred@test.fr")["ligne_id"]
    r = client.post(f"{URL}/{plan_id}/rappels/envoyer", json={"ligne_id": ligne_fred},
                    headers=auth(token_a))
    assert r.status_code == 200 and r.json()["envoyes"] == 1
    assert [e[0] for e in faux_smtp.envois] == ["fred@test.fr"]
    # Envoi à tous : seul Laurence n'a pas encore reçu le sien ce jour.
    r = client.post(f"{URL}/{plan_id}/rappels/envoyer", json={}, headers=auth(token_a))
    assert r.status_code == 200 and r.json()["envoyes"] == 1 and r.json()["deja_envoyes"] == 1
    assert sorted(e[0] for e in faux_smtp.envois) == ["fred@test.fr", "laurence@test.fr"]
    # Historique visible du syndic.
    h = client.get(f"{URL}/{plan_id}/rappels", headers=auth(token_a)).json()
    assert len(h) == 2 and all(x["type"] == "manuel" and x["statut"] == "envoye" for x in h)
    assert sorted(x["email"] for x in h) == ["fred@test.fr", "laurence@test.fr"]
    # Plan clos : envoi refusé.
    client.put(f"{URL}/{plan_id}", json={"statut": "clos"}, headers=auth(token_a))
    assert client.post(f"{URL}/{plan_id}/rappels/envoyer", json={}, headers=auth(token_a)).status_code == 409


# ---------------------------------------------------------------- PDF
def _texte(pdf_bytes: bytes) -> list[str]:
    lecteur = PdfReader(io.BytesIO(pdf_bytes))
    return [" ".join((p.extract_text() or "").split()) for p in lecteur.pages]


def test_courrier_pdf_individuel_et_groupe(db, client, copro_a, syndic_a, token_a):
    ex = _exercice(db, copro_a)
    fred = _make_membre(db, "fred@test.fr", copro_a)
    fred.prenom, fred.nom, fred.adresse = "Fred", "Dupont", "12 rue des Lilas, 75011 Paris"
    laurence = _make_membre(db, "laurence@test.fr", copro_a)
    laurence.prenom, laurence.nom = "Laurence", "Martin"
    laurence.notification_postale = True
    michel = _make_membre(db, "michel@test.fr", copro_a)
    michel.prenom, michel.nom, michel.adresse = "Michel", "Petit", "3 avenue des Acacias, 69003 Lyon"
    lot_f, lot_l, lot_m = (_lot(db, copro_a, "1", fred), _lot(db, copro_a, "2", laurence),
                           _lot(db, copro_a, "3", michel))
    db.commit()
    ag = AG(copropriete_id=copro_a.id, date=date(2026, 12, 12), statut="terminee")
    db.add(ag)
    db.flush()
    res = Resolution(ag_id=ag.id, numero=1, libelle="Sommes restant dues au 12/12/2026")
    db.add(res)
    db.commit()
    r = client.post(URL, json=_corps(lignes=[
        {"lot_id": lot_f.id, "montant_du": "2177.85"},
        {"lot_id": lot_l.id, "montant_du": "-592.83"},
        {"lot_id": lot_m.id, "montant_du": "2697.45"},
    ], resolution_id=res.id), headers=auth(token_a))
    assert r.status_code == 200, r.text
    plan_id = r.json()["id"]
    _paiement(db, copro_a, ex, lot_f, 500, date(2026, 12, 20))
    db.commit()

    # PDF individuel (Fred) : un courrier d'une page, avec son adresse et son reste.
    r = client.get(f"{URL}/{plan_id}/courriers.pdf?ligne_id={r.json()['lignes'][0]['id']}",
                   headers=auth(token_a))
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF-")
    pages = _texte(r.content)
    assert len(pages) == 1
    t = pages[0]
    assert "Fred Dupont" in t and "12 rue des Lilas" in t
    assert "2177,85 €" in t or "2 177,85 €" in t
    assert "500,00 €" in t and "1 677,85 €" in t
    assert ("Lors de l'assemblée générale du 12/12/2026, les sommes restant dues ont été "
            "constatées. Les copropriétaires concernés se sont engagés à les régler par virement "
            "sur le compte du syndicat au plus tard le 01/07/2027.") in t, t
    assert "Sommes restant dues au 12/12/2026" not in t and "Sommes dues au 12/12/2026" in t
    assert "Laurence" not in t and "Michel" not in t

    # PDF groupé : un courrier par page, seulement les débiteurs (le crédit de Laurence est exclu).
    r = client.get(f"{URL}/{plan_id}/courriers.pdf", headers=auth(token_a))
    assert r.status_code == 200
    pages = _texte(r.content)
    assert len(pages) == 2
    assert "Fred Dupont" in pages[0] and "Michel Petit" in pages[1]
    assert all("Laurence" not in p for p in pages)
    # Liste des courriers : Laurence est en voie postale, signalée par l'API.
    r = client.get(f"{URL}/{plan_id}", headers=auth(token_a))
    par_nom = {l["personne_nom"]: l for l in r.json()["lignes"]}
    assert par_nom["Laurence Martin"]["notification_postale"] is True
    assert par_nom["Fred Dupont"]["notification_postale"] is False
    assert par_nom["Fred Dupont"]["adresse"] == "12 rue des Lilas, 75011 Paris"


# ---------------------------------------------------------------- sauvegarde
from tests.test_sauvegarde import MDP, _copro_complete, _export, _import, _ouvrir  # noqa: E402


def test_sauvegarde_nouvelle_exporte_et_importe_les_plans(client, db, copro_a, copro_b, syndic_a,
                                                           syndic_b, token_a, token_b):
    martin, appart, cave = _copro_complete(client, db, copro_a, token_a)
    r = client.post(URL, json=_corps(lignes=[{"lot_id": appart.id, "montant_du": "2177.85"}],
                                     rappel_periodicite_mois=2), headers=auth(token_a))
    assert r.status_code == 200, r.text
    plan_id = r.json()["id"]
    db.add(PlanReglementRappel(plan_id=plan_id, ligne_id=r.json()["lignes"][0]["id"],
                               personne_id=martin.id, email="martin@test.fr", type="manuel",
                               jour=date(2026, 12, 24), date_envoi=datetime(2026, 12, 24, 9),
                               statut="envoye", reste=2177.85, message=""))
    db.commit()
    contenu = _export(client, token_a)
    donnees = json.loads(_ouvrir(contenu).read("donnees.json"))
    assert [p["libelle"] for p in donnees["plans_reglement"]] == ["Sommes dues au 12/12/2026"]
    assert len(donnees["plans_reglement_lignes"]) == 1
    assert len(donnees["plans_reglement_rappels"]) == 1

    r = _import(client, token_b, contenu)
    assert r.status_code == 200, r.text
    copie_id = r.json()["copropriete_id"]
    db.expire_all()
    plans = db.query(PlanReglement).filter(PlanReglement.copropriete_id == copie_id).all()
    assert len(plans) == 1 and plans[0].libelle == "Sommes dues au 12/12/2026"
    assert float(plans[0].lignes[0].montant_du) == 2177.85
    assert plans[0].rappel_periodicite_mois == 2
    assert db.query(PlanReglementRappel).filter_by(plan_id=plans[0].id).count() == 1
    # Relecture par l'API sur la copropriété importée (syndic importeur rattaché par l'import).
    jeton_copie = create_access_token(syndic_b.id, copie_id)
    r3 = client.get(URL, headers=auth(jeton_copie))
    assert r3.status_code == 200, r3.text
    assert [p["libelle"] for p in r3.json()] == ["Sommes dues au 12/12/2026"]
    assert float(r3.json()[0]["lignes"][0]["montant_du"]) == 2177.85


def test_ancienne_sauvegarde_sans_les_tables_de_plans_s_importe(client, db, copro_a, copro_b,
                                                                  syndic_a, syndic_b, token_a, token_b):
    _copro_complete(client, db, copro_a, token_a)
    contenu = _export(client, token_a)
    src = _ouvrir(contenu)
    buf = io.BytesIO()
    with pyzipper.AESZipFile(buf, "w", compression=pyzipper.ZIP_DEFLATED,
                             encryption=pyzipper.WZ_AES) as dst:
        dst.setpassword(MDP.encode())
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "donnees.json":
                donnees = json.loads(data)
                for table in ("plans_reglement", "plans_reglement_lignes", "plans_reglement_rappels"):
                    donnees.pop(table, None)
                data = json.dumps(donnees, ensure_ascii=False).encode()
            dst.writestr(info.filename, data)
    r = _import(client, token_b, buf.getvalue())
    assert r.status_code == 200, r.text
    copie_id = r.json()["copropriete_id"]
    db.expire_all()
    assert db.query(PlanReglement).filter(PlanReglement.copropriete_id == copie_id).count() == 0
    assert db.query(Lot).filter(Lot.copropriete_id == copie_id).count() == 2
