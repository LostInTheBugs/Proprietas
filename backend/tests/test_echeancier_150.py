"""Tâche 150 — échéanciers par copropriétaire, envoi, transparence des comptes, corrections.

Scénario de copro-9republique en 2027 : 12 appels mensuels de provisions générés depuis le budget
de 2 200 €, fonds de travaux de 1 738 €, un appel « arriérés » par débiteur (échéance 01/07/2027),
avoirs (crédit constaté en AG), un paiement lettré et un paiement partiel.
"""
import email as email_mod
import email.policy
from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from pypdf import PdfReader

from app.core.security import create_access_token
from app.models.appel import AppelFonds, AppelLot
from app.models.audit import AuditLog
from app.models.copropriete import Copropriete
from app.models.echeancier import EcheancierEnvoi
from app.models.exercice import BudgetLine, Exercice
from app.models.lot import Lot
from app.models.mouvement import Mouvement
from app.services import echeancier as service
from app.services import emailer
from tests.conftest import _make_membre, auth
from tests.test_matrice_droits import _matrice_donnees

Y = 2027
IBAN = "FR76 3000 4000 0300 0000 0000 123"
RAPPEL = "Vous pouvez régler par avance plusieurs mois ; le minimum est l'appel du mois."


class _FauxSMTP:
    envois: list = []

    def __init__(self, host, port, timeout=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def ehlo(self):
        pass

    def send_message(self, msg):
        _FauxSMTP.envois.append(msg.as_bytes())


@pytest.fixture()
def smtp(monkeypatch):
    _FauxSMTP.envois = []
    monkeypatch.setattr(emailer.smtplib, "SMTP", _FauxSMTP)
    return _FauxSMTP.envois


def _pdf_texte(contenu: bytes) -> str:
    lecteur = PdfReader(BytesIO(contenu))
    return " ".join(" ".join((p.extract_text() or "") for p in lecteur.pages).split())


def _copro_150(db, copro, syndic):
    """Alice (lot 1 + annexe 12), Bob (lot 2). Budget 2027 = 2 200 €, FT de l'exercice = 1 738 €."""
    alice = _make_membre(db, "alice@test.fr", copro)
    alice.prenom, alice.nom, alice.adresse, alice.telephone = "Alice", "Aaa", "1 rue A", "0601020304"
    bob = _make_membre(db, "bob@test.fr", copro)
    bob.prenom, bob.nom, bob.adresse = "Bob", "Bbb", "2 rue B"
    db.commit()
    lot1 = Lot(copropriete_id=copro.id, numero="1", designation="Appartement", type="appartement",
               tantiemes=500, proprietaire_id=alice.id)
    lot12 = Lot(copropriete_id=copro.id, numero="12", designation="Cave", type="cave",
                tantiemes=100, proprietaire_id=alice.id)
    lot2 = Lot(copropriete_id=copro.id, numero="2", designation="Appartement", type="appartement",
               tantiemes=400, proprietaire_id=bob.id)
    db.add_all([lot1, lot12, lot2])
    ex = Exercice(copropriete_id=copro.id, annee=Y, fonds_travaux_montant=1738.0)
    db.add(ex)
    db.flush()
    lot12.lot_principal_id = lot1.id
    db.add(BudgetLine(exercice_id=ex.id, libelle="Charges prévisionnelles", montant=2200))
    copro.compte_bancaire_separe = IBAN
    copro.smtp_host, copro.smtp_port, copro.smtp_user, copro.smtp_password = "127.0.0.1", 2525, "", ""
    copro.email_expediteur = "syndic@exemple.fr"
    db.commit()
    return alice, bob, lot1, lot12, lot2, ex


def _generer(client, token, ex, nb=12):
    r = client.post(f"/api/exercices/{ex.id}/appels/generer", json={"nb_appels": nb}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _arrieres(db, copro, ex, lot1, lot12, lot2, montant=500):
    """Un appel « arriérés » par débiteur (échéance 01/07/2027) : 300 € à l'ensemble d'Alice, 200 € à Bob."""
    a = AppelFonds(exercice_id=ex.id, libelle="Arriérés constatés en AG", date_emission=date(Y, 1, 2),
                   date_echeance=date(Y, 7, 1), montant_total=montant, nature="arrieres")
    db.add(a)
    db.flush()
    db.add_all([AppelLot(appel_id=a.id, lot_id=lot1.id, montant_charges=280, montant_fonds_travaux=0),
                AppelLot(appel_id=a.id, lot_id=lot12.id, montant_charges=20, montant_fonds_travaux=0),
                AppelLot(appel_id=a.id, lot_id=lot2.id, montant_charges=200, montant_fonds_travaux=0)])
    db.commit()
    return a


# ------------------------------------------------------------------ A.1 échéancier
def test_150_echeancier_totaux_exacts_au_centime(client, db, copro_a, syndic_a, token_a):
    alice, bob, lot1, lot12, lot2, ex = _copro_150(db, copro_a, syndic_a)
    appels = _generer(client, token_a, ex)
    assert len(appels) == 12
    arrieres = _arrieres(db, copro_a, ex, lot1, lot12, lot2)
    # Avoir (crédit constaté en AG) sur le lot principal d'Alice.
    db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=ex.id, date=date(Y, 2, 1),
                     libelle="Avoir — crédit constaté en AG", type="encaissement", categorie="avoir",
                     hors_banque=True, montant=150, lot_id=lot1.id))
    # Paiement LETTRÉ sur le 3e appel, part de Bob (ensemble d'un seul lot : le lettrage porte
    # sur l'appel entier de l'ensemble).
    troisieme = appels[2]
    part_bob = db.query(AppelLot).filter(AppelLot.appel_id == troisieme["id"],
                                        AppelLot.lot_id == lot2.id).one()
    montant_part = Decimal(part_bob.montant_charges) + Decimal(part_bob.montant_fonds_travaux)
    db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=ex.id, date=date(Y, 3, 1),
                     libelle="Virement lettré", type="encaissement", categorie="charges",
                     montant=montant_part, lot_id=lot2.id, appel_id=troisieme["id"]))
    # Paiement PARTIEL d'Alice : 20 € sans lettrage (FIFO sur son premier appel, déjà entamé par l'avoir).
    db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=ex.id, date=date(Y, 1, 10),
                     libelle="Virement partiel", type="encaissement", categorie="charges",
                     montant=20, lot_id=lot1.id))
    db.commit()

    e_alice = service.echeancier(db, copro_a, ex, lot1)
    e_bob = service.echeancier(db, copro_a, ex, lot2)

    # Total appelé de l'année, les deux ensembles : 2 200 (budget) + 1 738 (FT) + 500 (arriérés).
    total_appele = Decimal(e_alice["totaux"]["appele"]) + Decimal(e_bob["totaux"]["appele"])
    assert total_appele == Decimal("4438.00")
    # Déjà réglé : avoir 150 + paiement partiel 20 + paiement lettré (part de Bob au 3e appel).
    total_regle = Decimal(e_alice["totaux"]["regle"]) + Decimal(e_bob["totaux"]["regle"])
    assert total_regle == Decimal("170.00") + montant_part
    total_reste = Decimal(e_alice["totaux"]["reste"]) + Decimal(e_bob["totaux"]["reste"])
    assert total_appele - total_regle == total_reste == Decimal("4268.00") - montant_part
    for e in (e_alice, e_bob):
        assert (Decimal(e["totaux"]["appele"]) - Decimal(e["totaux"]["regle"])
                == Decimal(e["totaux"]["reste"]))
        assert Decimal(e["totaux"]["reste"]) == sum(Decimal(l["reste"]) for l in e["lignes"])

    # 12 provisions, l'appel d'arriérés à part, l'avoir listé.
    assert len(e_alice["provisions"]) == 12
    assert [l["appel_id"] for l in e_alice["arrieres"]] == [arrieres.id]
    assert e_alice["arrieres"][0]["echeance"] == date(Y, 7, 1)
    assert Decimal(e_alice["arrieres"][0]["appele"]) == Decimal("300.00")
    assert Decimal(e_alice["reste_arrieres"]) == Decimal("300.00")
    assert Decimal(e_bob["arrieres"][0]["appele"]) == Decimal("200.00")
    assert Decimal(e_alice["total_avoirs"]) == Decimal("150.00")
    assert [a["libelle"] for a in e_alice["avoirs"]] == ["Avoir — crédit constaté en AG"]

    # Le paiement lettré solde le 3e appel de Bob sans toucher à son 1er appel.
    lignes_bob = {l["appel_id"]: l for l in e_bob["lignes"]}
    lettree = lignes_bob[troisieme["id"]]
    assert lettree["statut"] == "paye" and Decimal(lettree["reste"]) == Decimal("0.00")
    janvier_bob = lignes_bob[appels[0]["id"]]
    assert janvier_bob["statut"] == "a_venir" and Decimal(janvier_bob["regle"]) == Decimal("0.00")
    # Alice : l'avoir (150 €, FIFO) et le paiement partiel (20 €) entament le 1er appel.
    janvier_alice = {l["appel_id"]: l for l in e_alice["lignes"]}[appels[0]["id"]]
    assert Decimal(janvier_alice["regle"]) == Decimal("170.00")
    assert janvier_alice["statut"] == "partiel", janvier_alice


def test_150_echeancier_statut_en_retard(client, db, copro_a, syndic_a, token_a):
    """Une échéance dépassée non payée est « en retard »."""
    alice = _make_membre(db, "alice@test.fr", copro_a)
    alice.prenom, alice.nom = "Alice", "Aaa"
    db.add(Lot(copropriete_id=copro_a.id, numero="1", tantiemes=1000, proprietaire_id=alice.id))
    ex = Exercice(copropriete_id=copro_a.id, annee=date.today().year)
    db.add(ex)
    db.commit()
    from datetime import timedelta
    a = AppelFonds(exercice_id=ex.id, libelle="Appel échu", date_emission=date.today() - timedelta(days=40),
                   date_echeance=date.today() - timedelta(days=5), montant_total=100)
    db.add(a)
    db.flush()
    db.add(AppelLot(appel_id=a.id, lot_id=1 if False else db.query(Lot).first().id,
                    montant_charges=100, montant_fonds_travaux=0))
    db.commit()
    e = service.echeancier(db, copro_a, ex, db.query(Lot).first())
    assert e["lignes"][0]["statut"] == "en_retard" and e["lignes"][0]["statut_label"] == "En retard"
    assert service.statut_ensemble(e) == ("en_retard", "En retard")


def test_150_statut_au_25_12_2026_appels_2027_a_venir(client, db, copro_a, syndic_a, token_a):
    """Au 25/12/2026, tous les appels de 2027 (provisions et arriérés) sont à échéance future :
    « À venir », jamais « En retard », dans l'échéancier, le tableau partagé et l'e-mail."""
    alice, bob, lot1, lot12, lot2, ex = _copro_150(db, copro_a, syndic_a)
    _generer(client, token_a, ex)
    _arrieres(db, copro_a, ex, lot1, lot12, lot2)
    db.commit()
    jour = date(2026, 12, 25)
    for lot in (lot1, lot2):
        e = service.echeancier(db, copro_a, ex, lot, aujourd_hui=jour)
        assert all(l["statut"] != "en_retard" for l in e["lignes"])
        assert all(l["statut"] == "a_venir" for l in e["lignes"])
        assert service.statut_ensemble(e) == ("a_venir", "À venir")
    e_alice = service.echeancier(db, copro_a, ex, lot1, aujourd_hui=jour)
    _sujet, corps = service.texte_email(copro_a, e_alice)
    assert "Situation : À venir" in corps and "En retard" not in corps
    assert "arriérés à échoir" in corps
    # Sans reste : « À jour ». Avec une échéance passée impayée : « En retard ».
    assert service.statut_ensemble({"lignes": [], "totaux": {"reste": 0}, "reste_arrieres": 0}) == ("a_jour", "À jour")
    e_echu = service.echeancier(db, copro_a, ex, lot1, aujourd_hui=date(2028, 1, 1))
    assert any(l["statut"] == "en_retard" for l in e_echu["lignes"])
    assert service.statut_ensemble(e_echu) == ("en_retard", "En retard")
    _sujet, corps_echu = service.texte_email(copro_a, e_echu)
    assert "Situation : En retard" in corps_echu and "arriérés échus" in corps_echu


# ------------------------------------------------------------------ A.2 PDF
def test_150_pdf_echeancier(client, db, copro_a, syndic_a, token_a):
    alice, bob, lot1, lot12, lot2, ex = _copro_150(db, copro_a, syndic_a)
    _generer(client, token_a, ex)
    _arrieres(db, copro_a, ex, lot1, lot12, lot2)
    db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=ex.id, date=date(Y, 2, 1),
                     libelle="Avoir — crédit constaté en AG", type="encaissement", categorie="avoir",
                     hors_banque=True, montant=150, lot_id=lot1.id))
    db.commit()

    r = client.get(f"/api/echeanciers/pdf?exercice_id={ex.id}&lot_id={lot1.id}", headers=auth(token_a))
    assert r.status_code == 200, r.text[:300]
    assert r.headers["content-type"] == "application/pdf"
    texte = _pdf_texte(r.content)
    for attendu in ("ÉCHÉANCIER", "2027", "Alice Aaa", "1 rue A", "Lot 1", "Cave", "ARRIÉRÉS",
                    "01/07/2027", "Vous pouvez régler par avance plusieurs mois ; le minimum est "
                    "l'appel du mois.", IBAN, "Avoir — crédit constaté en AG", "Total de l'année"):
        assert attendu in texte, attendu
    assert "Bob" not in texte and "Bbb" not in texte
    assert len(PdfReader(BytesIO(r.content)).pages) == 1

    # PDF groupé (voie postale) : une page par ensemble.
    r = client.get(f"/api/echeanciers/pdf-groupe?exercice_id={ex.id}", headers=auth(token_a))
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert len(PdfReader(BytesIO(r.content)).pages) == 2
    texte = _pdf_texte(r.content)
    assert "Alice Aaa" in texte and "Bob Bbb" in texte

    # « Mon échéancier (PDF) » : le copropriétaire ne voit que ses ensembles.
    t_alice = create_access_token(alice.id, copro_a.id)
    r = client.get(f"/api/echeanciers/mon-pdf?exercice_id={ex.id}", headers=auth(t_alice))
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    texte = _pdf_texte(r.content)
    assert "Alice Aaa" in texte and "Bob Bbb" not in texte


# ------------------------------------------------------------------ A.3 envoi
def test_150_envoi_faux_smtp_bonne_piece_jointe_par_destinataire(client, db, copro_a, syndic_a, token_a, smtp):
    alice, bob, lot1, lot12, lot2, ex = _copro_150(db, copro_a, syndic_a)
    _generer(client, token_a, ex)
    _arrieres(db, copro_a, ex, lot1, lot12, lot2)
    db.commit()
    r = client.post("/api/echeanciers/envoyer", json={"exercice_id": ex.id}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["nb_envoyes"] == 2 and out["nb_erreurs"] == 0 and out["postaux"] == []
    assert len(smtp) == 2

    par_dest = {}
    for brut in smtp:
        msg = email_mod.message_from_bytes(brut, policy=email.policy.default)
        pieces = [(p.get_filename(), p.get_payload(decode=True)) for p in msg.iter_attachments()]
        corps = msg.get_body(preferencelist=("plain",)).get_content()
        par_dest[msg["To"]] = (msg["Subject"], corps, pieces)
    assert set(par_dest) == {"alice@test.fr", "bob@test.fr"}
    for dest, autre in (("alice@test.fr", "Bbb"), ("bob@test.fr", "Aaa")):
        sujet, corps, pieces = par_dest[dest]
        assert "Votre échéancier 2027" in sujet, sujet
        assert len(pieces) == 1, dest
        nom, contenu = pieces[0]
        assert nom.startswith("echeancier-2027-lot-") and nom.endswith(".pdf"), nom
        texte = _pdf_texte(contenu)
        assert autre not in texte, f"PDF d'autrui joint dans l'e-mail de {dest}"
        assert "Montant du mois" in corps and "Reste à payer" in corps and "arriérés" in corps
        assert RAPPEL in corps
    assert par_dest["alice@test.fr"][2][0][0] == "echeancier-2027-lot-1.pdf"
    assert par_dest["bob@test.fr"][2][0][0] == "echeancier-2027-lot-2.pdf"

    # Journal des envois : date, destinataire, exercice.
    h = client.get(f"/api/echeanciers/historique?exercice_id={ex.id}", headers=auth(token_a))
    assert h.status_code == 200
    hist = h.json()
    assert {(x["destinataire"], x["exercice"], x["statut"], x["voie"]) for x in hist} == {
        ("alice@test.fr", Y, "envoye", "email"), ("bob@test.fr", Y, "envoye", "email")}
    assert all(x["date"] for x in hist)
    assert db.query(EcheancierEnvoi).filter(EcheancierEnvoi.exercice == Y).count() == 2


def test_150_envoi_voie_postale_et_pdf_groupe(client, db, copro_a, syndic_a, token_a, smtp):
    alice, bob, lot1, lot12, lot2, ex = _copro_150(db, copro_a, syndic_a)
    _generer(client, token_a, ex)
    db.commit()
    bob.notification_postale = True
    db.commit()
    r = client.post("/api/echeanciers/envoyer", json={"exercice_id": ex.id}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["nb_envoyes"] == 1 and len(smtp) == 1
    assert [p["nom"] for p in out["postaux"]] == ["Bob Bbb"]
    assert out["pdf_groupe"] == f"/api/echeanciers/pdf-groupe?exercice_id={ex.id}"
    r2 = client.get(out["pdf_groupe"], headers=auth(token_a))
    assert r2.status_code == 200 and len(PdfReader(BytesIO(r2.content)).pages) == 2
    hist = client.get(f"/api/echeanciers/historique?exercice_id={ex.id}", headers=auth(token_a)).json()
    postaux = [x for x in hist if x["voie"] == "postale"]
    assert len(postaux) == 1 and postaux[0]["nom"] == "Bob Bbb" and postaux[0]["statut"] == "postale"


def test_150_envoi_situation_refusee_en_prive_puis_jointe_en_partage(client, db, copro_a, syndic_a, token_a, smtp):
    alice, bob, lot1, lot12, lot2, ex = _copro_150(db, copro_a, syndic_a)
    _generer(client, token_a, ex)
    db.commit()
    r = client.post("/api/echeanciers/envoyer", json={"exercice_id": ex.id, "joindre_situation": True},
                    headers=auth(token_a))
    assert r.status_code == 422 and "Partagé" in r.json()["detail"]
    assert len(smtp) == 0

    copro_a.transparence_comptes = "partage"
    db.commit()
    r = client.post("/api/echeanciers/envoyer", json={"exercice_id": ex.id, "joindre_situation": True},
                    headers=auth(token_a))
    assert r.status_code == 200 and r.json()["nb_envoyes"] == 2
    msg = email_mod.message_from_bytes(smtp[0], policy=email.policy.default)
    pieces = {p.get_filename(): p.get_payload(decode=True) for p in msg.iter_attachments()}
    assert f"situation-coproprietaires-{Y}.pdf" in pieces
    texte = _pdf_texte(pieces[f"situation-coproprietaires-{Y}.pdf"])
    assert "SITUATION DE TOUS LES COPROPRIÉTAIRES" in texte and "Alice Aaa" in texte
    assert "alice@test.fr" not in texte and "0601020304" not in texte


# ------------------------------------------------------------------ B. transparence
def test_150_transparence_prive_par_defaut(db):
    c = Copropriete(nom="Résidence Neuve")
    db.add(c)
    db.commit()
    db.refresh(c)
    assert c.transparence_comptes == "prive"


def test_150_situation_generale_403_en_prive(client, db, copro_a, copro_b, syndic_a, token_a):
    d = _matrice_donnees(db, copro_a, copro_b, syndic_a)
    r = client.get(f"/api/situation-generale?exercice_id={d['ex_a'].id}", headers=auth(d["token_alice"]))
    assert r.status_code == 403
    assert "pas partagée" in r.json()["detail"]
    # Le syndic garde la vue complète.
    r = client.get(f"/api/situation-generale?exercice_id={d['ex_a'].id}", headers=auth(token_a))
    assert r.status_code == 200 and "Zzz" in r.text


def test_150_situation_generale_partage_montants_seuls(client, db, copro_a, copro_b, syndic_a):
    d = _matrice_donnees(db, copro_a, copro_b, syndic_a)
    d["bertrand"].telephone = "0612345678"
    d["bertrand"].adresse = "9 rue des Lilas"
    d["alice"].telephone = "0699999999"
    copro_a.transparence_comptes = "partage"
    db.commit()
    r = client.get(f"/api/situation-generale?exercice_id={d['ex_a'].id}", headers=auth(d["token_alice"]))
    assert r.status_code == 200, r.text
    texte = r.text
    assert "Zzz" in texte and "Alice Aaa" in texte
    for interdit in ("alice.a@test.fr", "bertrand.z@test.fr", "0612345678", "0699999999",
                     "9 rue des Lilas", "Corinne", "Yyy"):
        assert interdit not in texte, interdit
    lignes = {l["nom"]: l for l in r.json()["lignes"]}
    assert set(lignes) == {"Alice Aaa", "Bertrand Zzz"}
    # Bertrand : appelé 300,44 + 30,00 ; réglé 222,22 ; reste 108,22 ; aucun arriéré.
    assert lignes["Bertrand Zzz"]["appele"] == 330.44
    assert lignes["Bertrand Zzz"]["regle"] == 222.22
    assert lignes["Bertrand Zzz"]["reste"] == 108.22
    assert lignes["Bertrand Zzz"]["arrieres"] == 0.0
    # Échéance 15/02/2026 dépassée : le retard est signalé (aucun arriéré « constaté en AG »).
    assert lignes["Bertrand Zzz"]["lots"] == ["B2"]
    assert lignes["Bertrand Zzz"]["statut"] == "en_retard"
    assert lignes["Bertrand Zzz"]["statut_label"] == "En retard"
    assert lignes["Alice Aaa"]["appele"] == 220.11 and lignes["Alice Aaa"]["reste"] == 109.0


@pytest.mark.parametrize("mode", ["prive", "partage"])
def test_150_routes_filtrees_restent_filtrees_dans_les_deux_modes(client, db, copro_a, copro_b, syndic_a,
                                                                   mode):
    d = _matrice_donnees(db, copro_a, copro_b, syndic_a)
    copro_a.transparence_comptes = mode
    db.commit()
    urls = ["/api/lots", "/api/lots/soldes", f"/api/exercices/{d['ex_a'].id}/appels", "/api/recap"]
    for url in urls:
        r = client.get(url, headers=auth(d["token_alice"]))
        assert r.status_code == 200, (mode, url, r.text[:200])
        assert "Zzz" not in r.text and "B2" not in r.text, (mode, url)
        assert "222.22" not in r.text, (mode, url)


def test_150_audit_changement_transparence(client, db, copro_a, syndic_a, token_a):
    membre = _make_membre(db, "membre@test.fr", copro_a)
    t_membre = create_access_token(membre.id, copro_a.id)
    r = client.put("/api/copro", json={"transparence_comptes": "partage"}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["transparence_comptes"] == "partage"
    r = client.put("/api/copro", json={"transparence_comptes": "prive"}, headers=auth(token_a))
    assert r.status_code == 200 and r.json()["transparence_comptes"] == "prive"
    db.rollback()
    lignes = (db.query(AuditLog).filter(AuditLog.action == "transparence_comptes")
              .order_by(AuditLog.id).all())
    assert [(l.detail, l.user_id, l.copro_id) for l in lignes] == [
        ("prive → partage", syndic_a.id, copro_a.id),
        ("partage → prive", syndic_a.id, copro_a.id),
    ]
    assert all(l.created_at is not None for l in lignes)
    # Valeur inconnue refusée, copropriétaire refusé.
    assert client.put("/api/copro", json={"transparence_comptes": "public"},
                      headers=auth(token_a)).status_code == 422
    assert client.put("/api/copro", json={"transparence_comptes": "partage"},
                      headers=auth(t_membre)).status_code == 403


# ------------------------------------------------------------------ C.1 corrections
def test_150_regeneration_sans_ligne_de_budget(client, db, copro_a, syndic_a, token_a):
    db.add(Lot(copropriete_id=copro_a.id, numero="1", tantiemes=1000, proprietaire_id=syndic_a.id))
    ex = Exercice(copropriete_id=copro_a.id, annee=Y)
    db.add(ex)
    db.commit()
    r = client.post(f"/api/exercices/{ex.id}/appels/generer", json={"nb_appels": 12}, headers=auth(token_a))
    assert r.status_code == 422
    assert r.json()["detail"] == (f"Aucune ligne de budget pour {Y} : ajoutez le budget avec "
                                  '"+ Ligne budget". Un appel de fonds saisi à la main ne compte pas comme budget.')


def test_150_appel_manuel_libelle_budget_avertissement(client, db, copro_a, syndic_a, token_a):
    db.add(Lot(copropriete_id=copro_a.id, numero="1", tantiemes=1000, proprietaire_id=syndic_a.id))
    ex = Exercice(copropriete_id=copro_a.id, annee=Y)
    db.add(ex)
    db.commit()
    r = client.post(f"/api/exercices/{ex.id}/appels",
                    json={"libelle": "Budget 2027 - 1er appel", "date_emission": f"{Y}-01-15",
                          "montant_total": 500}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    assert r.json()["avertissement"] and "budget" in r.json()["avertissement"]
    r = client.post(f"/api/exercices/{ex.id}/appels",
                    json={"libelle": "Appel provisions T2", "date_emission": f"{Y}-04-15",
                          "montant_total": 500}, headers=auth(token_a))
    assert r.status_code == 200 and r.json()["avertissement"] is None


# ------------------------------------------------------------------ isolation entre copropriétés
def test_150_isolation_entre_coproprietes(client, db, copro_a, copro_b, syndic_a, syndic_b, token_a,
                                           token_b, smtp):
    alice, bob, lot1, lot12, lot2, ex = _copro_150(db, copro_a, syndic_a)
    _generer(client, token_a, ex)
    lot_b = Lot(copropriete_id=copro_b.id, numero="9", tantiemes=1000, proprietaire_id=syndic_b.id)
    ex_b = Exercice(copropriete_id=copro_b.id, annee=Y)
    db.add_all([lot_b, ex_b])
    db.commit()
    assert client.get(f"/api/echeanciers/pdf?exercice_id={ex.id}&lot_id={lot1.id}",
                      headers=auth(token_b)).status_code == 404
    assert client.get(f"/api/echeanciers/apercu?exercice_id={ex.id}&lot_id={lot1.id}",
                      headers=auth(token_b)).status_code == 404
    assert client.get(f"/api/echeanciers/destinataires?exercice_id={ex.id}",
                      headers=auth(token_b)).status_code == 404
    assert client.get(f"/api/echeanciers/mon-pdf?exercice_id={ex.id}", headers=auth(token_b)).status_code == 404
    assert client.get(f"/api/echeanciers/historique?exercice_id={ex.id}",
                      headers=auth(token_b)).status_code == 404
    assert client.get(f"/api/situation-generale?exercice_id={ex_b.id}", headers=auth(token_a)).status_code == 404
    r = client.post("/api/echeanciers/envoyer", json={"exercice_id": ex.id}, headers=auth(token_b))
    assert r.status_code == 404 and len(smtp) == 0
    # Le syndic B n'obtient que son ensemble dans le PDF groupé de sa copropriété.
    db.add(AppelFonds(exercice_id=ex_b.id, libelle="Appel B", date_emission=date(Y, 1, 15),
                      date_echeance=date(Y, 2, 15), montant_total=100))
    db.commit()
    r = client.get(f"/api/echeanciers/pdf-groupe?exercice_id={ex_b.id}", headers=auth(token_b))
    assert r.status_code == 200
    texte = _pdf_texte(r.content)
    assert "Zzz" not in texte and "Aaa" not in texte and "Bbb" not in texte
    # Envoi légitime de A : aucune ligne de journal pour la copropriété B.
    assert client.post("/api/echeanciers/envoyer", json={"exercice_id": ex.id},
                       headers=auth(token_a)).status_code == 200
    assert db.query(EcheancierEnvoi).filter(EcheancierEnvoi.copropriete_id == copro_b.id).count() == 0
    assert db.query(EcheancierEnvoi).filter(EcheancierEnvoi.copropriete_id == copro_a.id).count() == 2
