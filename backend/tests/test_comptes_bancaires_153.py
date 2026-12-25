"""Tâche 153 — deuxième compte bancaire (fonds de travaux) et les deux comptes dans les appels.

Loi 65-557, art. 14-2-1 : les cotisations au fonds de travaux sont versées sur un compte bancaire
séparé, rémunéré. Un livret n'accepte pas les virements de tiers : mode (b), les copropriétaires
versent sur le compte du syndicat et le syndic transfère ensuite (mouvement « transfert »).
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.security import create_access_token
from app.models.audit import AuditLog
from app.models.exercice import Exercice
from app.models.lot import Lot
from app.models.mouvement import Mouvement
from app.services import comptes_bancaires as cb
from app.services import echeancier as service_echeancier
from app.services import echeancier_pdf, emailer, plans_reglement, regularisation, recouvrement, soldes
from tests.conftest import _make_membre, auth
from tests.test_echeancier_150 import _copro_150, _generer, _pdf_texte

IBAN_SYND = "FR76 3000 6000 0112 3456 7890 189"
IBAN_FT = "FR50 3000 4000 0300 0000 0000 186"
IBAN_AUTRE = "FR14 2004 1010 0505 0001 3M02 606"


def _comptes(db, copro, **champs):
    defaut = dict(compte_bancaire_separe=IBAN_SYND, compte_syndicat_titulaire="Syndicat",
                  compte_syndicat_banque="Banque X", compte_syndicat_bic="BNPAFRPP",
                  fonds_travaux_iban=IBAN_FT, fonds_travaux_titulaire="Syndicat — FT",
                  fonds_travaux_banque="Banque X", fonds_travaux_bic="BNPAFRPPXXX",
                  fonds_travaux_type="courant", fonds_travaux_versement="",
                  compte_bancaire_modifie_le=None)
    defaut.update(champs)
    for k, v in defaut.items():
        setattr(copro, k, v)
    db.commit()
    return copro


# ---------------------------------------------------------------- validation IBAN / BIC
def test_iban_et_bic_valides_ou_refuses():
    assert cb.iban_valide(IBAN_SYND)
    assert cb.iban_valide("fr5030004000030000000000186")
    assert not cb.iban_valide("FR76 3000 6000 0112 3456 7890 188")     # clé fausse
    assert not cb.iban_valide("FR76 3000 6000 0112 3456 7890")         # format faux (trop court)
    assert not cb.iban_valide("7612 3456 7890 189")                    # pas de code pays
    assert cb.valider_iban("fr76 3000 6000 0112 3456 7890 189") == "FR7630006000011234567890189"
    assert cb.formater_iban("FR7630006000011234567890189") == IBAN_SYND
    assert cb.valider_iban("") == ""
    with pytest.raises(ValueError) as e:
        cb.valider_iban("FR76 3000 6000 0112 3456 7890 188", "IBAN du compte du syndicat")
    assert "clé de contrôle invalide" in str(e.value) and "IBAN du compte du syndicat" in str(e.value)
    with pytest.raises(ValueError) as e:
        cb.valider_iban("FR76 1234", "IBAN du compte du fonds de travaux")
    assert "format invalide" in str(e.value)
    assert cb.valider_bic("bnpafrppxxx") == "BNPAFRPPXXX"
    assert cb.valider_bic("BNPAFRPP") == "BNPAFRPP"
    assert cb.valider_bic("") == ""
    for mauvais in ("BNP", "BNPAFRP", "1234FRPP", "BNPAFRPPXXXX"):
        with pytest.raises(ValueError) as e:
            cb.valider_bic(mauvais)
        assert "format invalide" in str(e.value)


def test_put_valide_et_422_clairs(client, db, copro_a, token_a):
    put = lambda corps: client.put("/api/copro", headers=auth(token_a), json=corps)
    # Format, clé et BIC sont contrôlés côté serveur, le stockage est normalisé (groupes de 4).
    r = put({"compte_bancaire_separe": "fr7630006000011234567890189",
             "compte_syndicat_bic": "bnpafrpp", "fonds_travaux_iban": "FR5030004000030000000000186",
             "fonds_travaux_bic": "bnpafrppxxx", "fonds_travaux_type": "courant",
             "fonds_travaux_versement": "direct"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["compte_bancaire_separe"] == IBAN_SYND and d["compte_syndicat_bic"] == "BNPAFRPP"
    assert d["fonds_travaux_iban"] == IBAN_FT and d["fonds_travaux_bic"] == "BNPAFRPPXXX"
    # Clé fausse, format faux.
    r = put({"compte_bancaire_separe": "FR76 3000 6000 0112 3456 7890 188"})
    assert r.status_code == 422 and "clé de contrôle invalide" in r.json()["detail"]
    r = put({"fonds_travaux_iban": "FR76 1234"})
    assert r.status_code == 422 and "format invalide" in r.json()["detail"]
    r = put({"compte_syndicat_bic": "BNP"})
    assert r.status_code == 422 and "BIC du compte du syndicat" in r.json()["detail"]
    r = put({"fonds_travaux_bic": "1234FRPP"})
    assert r.status_code == 422 and "BIC du compte du fonds de travaux" in r.json()["detail"]
    r = put({"fonds_travaux_type": "pel"})
    assert r.status_code == 422 and "Type de compte du fonds de travaux inconnu" in r.json()["detail"]
    r = put({"fonds_travaux_versement": "virement"})
    assert r.status_code == 422 and "Versement du fonds de travaux" in r.json()["detail"]


# ---------------------------------------------------------------- audit, lecture, isolation
def test_audit_modification_iban_et_bic(client, db, copro_a, token_a):
    put = lambda corps: client.put("/api/copro", headers=auth(token_a), json=corps)
    _comptes(db, copro_a)
    assert db.query(AuditLog).filter(AuditLog.action == "coordonnees_bancaires").count() == 0
    r = put({"compte_bancaire_separe": IBAN_AUTRE, "compte_syndicat_bic": "SOGEFRPP"})
    assert r.status_code == 200, r.text
    db.expire_all()
    lignes = db.query(AuditLog).filter(AuditLog.action == "coordonnees_bancaires").all()
    assert len(lignes) == 1
    detail = lignes[0].detail
    assert IBAN_SYND in detail and IBAN_AUTRE in detail
    assert "BNPAFRPP" in detail and "SOGEFRPP" in detail
    assert "→" in detail
    assert db.get(type(copro_a), copro_a.id).compte_bancaire_modifie_le is not None
    # Même valeur renvoyée : pas un nouveau changement, pas de nouvelle entrée.
    assert put({"compte_bancaire_separe": IBAN_AUTRE}).status_code == 200
    assert db.query(AuditLog).filter(AuditLog.action == "coordonnees_bancaires").count() == 1
    # Le compte du fonds de travaux est audité de la même façon.
    assert put({"fonds_travaux_iban": IBAN_AUTRE}).status_code == 200
    db.expire_all()
    lignes = db.query(AuditLog).filter(AuditLog.action == "coordonnees_bancaires").order_by(AuditLog.id).all()
    assert len(lignes) == 2 and IBAN_FT in lignes[1].detail and IBAN_AUTRE in lignes[1].detail


def test_coproprietaire_lit_les_deux_ibans_sans_pouvoir_les_modifier(client, db, copro_a, token_a):
    _comptes(db, copro_a)
    membre = _make_membre(db, "membre153@test.fr", copro_a)
    db.commit()
    token = create_access_token(membre.id, copro_a.id)
    r = client.get("/api/copro/tresorerie", headers=auth(token))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["compte_bancaire_separe"] == IBAN_SYND and d["fonds_travaux_iban"] == IBAN_FT
    assert d["compte_syndicat_titulaire"] == "Syndicat" and d["fonds_travaux_titulaire"] == "Syndicat — FT"
    assert d["fonds_travaux_type"] == "courant" and d["fonds_travaux_versement"] == "direct"
    # Le copropriétaire voit les comptes dans GET /api/copro aussi, mais ne peut rien changer.
    assert client.get("/api/copro", headers=auth(token)).json()["fonds_travaux_iban"] == IBAN_FT
    r = client.put("/api/copro", headers=auth(token), json={"compte_bancaire_separe": IBAN_AUTRE})
    assert r.status_code == 403
    r = client.put("/api/copro", headers=auth(token), json={"fonds_travaux_iban": IBAN_AUTRE})
    assert r.status_code == 403
    db.expire_all()
    assert db.get(type(copro_a), copro_a.id).compte_bancaire_separe == IBAN_SYND
    assert db.query(AuditLog).filter(AuditLog.action == "coordonnees_bancaires").count() == 0


def test_isolation_entre_coproprietes(client, db, copro_a, copro_b, token_a, token_b):
    _comptes(db, copro_a)
    _comptes(db, copro_b, compte_bancaire_separe=IBAN_AUTRE, fonds_travaux_iban="", fonds_travaux_type="livret_a")
    # Le syndic B modifie ses comptes : ceux de A ne bougent pas.
    assert client.put("/api/copro", headers=auth(token_b),
                      json={"compte_bancaire_separe": IBAN_AUTRE}).status_code == 200
    db.expire_all()
    assert db.get(type(copro_a), copro_a.id).compte_bancaire_separe == IBAN_SYND
    assert db.get(type(copro_a), copro_a.id).fonds_travaux_iban == IBAN_FT
    # Chacun ne lit que ses comptes.
    b = client.get("/api/copro/tresorerie", headers=auth(token_b)).json()
    assert b["compte_bancaire_separe"] == IBAN_AUTRE and b["fonds_travaux_iban"] == ""
    assert b["fonds_travaux_versement"] == "syndicat"      # livret A → défaut (b)
    a = client.get("/api/copro/tresorerie", headers=auth(token_a)).json()
    assert a["compte_bancaire_separe"] == IBAN_SYND and a["fonds_travaux_iban"] == IBAN_FT
    # Transfert visant l'exercice d'une autre copropriété : refusé, rien n'est écrit.
    ex_b = Exercice(copropriete_id=copro_b.id, annee=2026)
    db.add(ex_b)
    db.commit()
    r = client.post("/api/copro/transfert-fonds-travaux", headers=auth(token_a),
                    json={"date": "2026-06-01", "montant": "100.00", "exercice_id": ex_b.id})
    assert r.status_code == 422 and "n'appartient pas à la copropriété" in r.json()["detail"]
    assert db.query(Mouvement).filter(Mouvement.type == "transfert").count() == 0


# ---------------------------------------------------------------- mode de versement
def test_mode_versement_defaut_selon_le_type_et_surcharge():
    from types import SimpleNamespace as NS
    assert cb.mode_versement(NS(fonds_travaux_type="courant", fonds_travaux_versement="")) == "direct"
    assert cb.mode_versement(NS(fonds_travaux_type="livret_a", fonds_travaux_versement="")) == "syndicat"
    assert cb.mode_versement(NS(fonds_travaux_type="livret_autre", fonds_travaux_versement="")) == "syndicat"
    assert cb.mode_versement(NS(fonds_travaux_type="terme", fonds_travaux_versement="")) == "direct"
    assert cb.mode_versement(NS(fonds_travaux_type="livret_a", fonds_travaux_versement="direct")) == "direct"
    assert cb.mode_versement(NS(fonds_travaux_type="courant", fonds_travaux_versement="syndicat")) == "syndicat"
    # Lignes : (a) deux montants et deux comptes ; (b) un compte + mention du fonds de travaux.
    copro = NS(compte_bancaire_separe=IBAN_SYND, fonds_travaux_iban=IBAN_FT, fonds_travaux_type="livret_a",
               fonds_travaux_versement="direct", compte_bancaire_modifie_le=None)
    lignes = cb.lignes_paiement(copro, Decimal("183.33"), Decimal("144.83"))
    assert lignes == [
        "Charges : 183,33 € → compte du syndicat — IBAN : FR76 3000 6000 0112 3456 7890 189",
        "Fonds de travaux : 144,83 € → compte du fonds de travaux (Livret A) — IBAN : FR50 3000 4000 0300 0000 0000 186",
    ]
    copro.fonds_travaux_versement = "syndicat"
    lignes = cb.lignes_paiement(copro, Decimal("183.33"), Decimal("144.83"))
    assert lignes[0] == "Règlement par virement à l'ordre du syndicat des copropriétaires :"
    assert lignes[1] == "  IBAN : FR76 3000 6000 0112 3456 7890 189"
    assert lignes[2] == ("  dont 144,83 € de fonds de travaux, reversés par le syndic sur le compte "
                         "dédié (Livret A).")
    assert IBAN_FT not in "".join(lignes)


# ---------------------------------------------------------------- échéancier et e-mail
def test_echeancier_email_et_pdf_deux_comptes_puis_un_seul(client, db, copro_a, syndic_a, token_a):
    alice, bob, lot1, lot12, lot2, ex = _copro_150(db, copro_a, syndic_a)
    _comptes(db, copro_a, fonds_travaux_type="courant")
    _generer(client, token_a, ex, nb=12)
    e = service_echeancier.echeancier(db, copro_a, ex, lot1)
    p = e["prochaine"]
    assert p["charges"] > 0 and p["fonds"] > 0
    attendu_charges = cb._fmt(p["charges"])
    attendu_fonds = cb._fmt(p["fonds"])
    assert Decimal(p["charges"]) + Decimal(p["fonds"]) == Decimal(p["appele"])

    # Choix (a) : versement direct, deux montants et deux comptes.
    _, corps = service_echeancier.texte_email(copro_a, e)
    assert f"Charges : {attendu_charges} → compte du syndicat — IBAN : {IBAN_SYND}" in corps
    assert f"Fonds de travaux : {attendu_fonds} → compte du fonds de travaux — IBAN : {IBAN_FT}" in corps
    pdf = _pdf_texte(echeancier_pdf.echeancier_pdf(copro_a, e).getvalue())
    assert f"Charges : {attendu_charges} → compte du syndicat — IBAN : {IBAN_SYND}" in pdf
    assert f"Fonds de travaux : {attendu_fonds} → compte du fonds de travaux — IBAN : {IBAN_FT}" in pdf

    # Choix (b) : livret A sans mode explicite → défaut « syndicat », un seul compte.
    copro_a.fonds_travaux_type = "livret_a"
    copro_a.fonds_travaux_versement = ""
    db.commit()
    _, corps = service_echeancier.texte_email(copro_a, e)
    assert "Règlement par virement à l'ordre du syndicat des copropriétaires :" in corps
    assert f"IBAN : {IBAN_SYND}" in corps
    assert f"dont {attendu_fonds} de fonds de travaux, reversés par le syndic sur le compte dédié (Livret A)." in corps
    assert IBAN_FT not in corps
    pdf = _pdf_texte(echeancier_pdf.echeancier_pdf(copro_a, e).getvalue())
    assert "Règlement par virement à l'ordre du syndicat des copropriétaires :" in pdf
    assert f"dont {attendu_fonds} de fonds de travaux, reversés par le syndic sur le compte dédié (Livret A)." in pdf
    assert IBAN_FT not in pdf

    # Surcharge explicite : livret A mais versement direct → les deux comptes.
    copro_a.fonds_travaux_versement = "direct"
    db.commit()
    _, corps = service_echeancier.texte_email(copro_a, e)
    assert IBAN_FT in corps and f"Fonds de travaux : {attendu_fonds}" in corps


def test_relance_et_arrieres_et_avertissement_changement_iban(db, copro_a):
    _comptes(db, copro_a, fonds_travaux_type="courant")
    corps = emailer.relance_texte(copro_a, "1", "Alice", 300.0, 200.0, 100.0, 0.0, "Syndic")
    assert "Charges : 200,00 € → compte du syndicat — IBAN : FR76 3000 6000 0112 3456 7890 189" in corps
    assert "Fonds de travaux : 100,00 € → compte du fonds de travaux — IBAN : FR50 3000 4000 0300 0000 0000 186" in corps
    # Arriérés d'un plan de règlement : compte du syndicat seul (pas de part fonds de travaux identifiable).
    phrase = plans_reglement._rib_phrase(copro_a, Decimal("300"))
    assert "Règlement par virement à l'ordre du syndicat des copropriétaires :" in phrase
    assert "IBAN : FR76 3000 6000 0112 3456 7890 189" in phrase
    assert "FR50 3000" not in phrase and "dont" not in phrase
    # Avertissement pendant 30 jours après un changement d'IBAN, dans l'e-mail suivant.
    copro_a.compte_bancaire_modifie_le = datetime.now() - timedelta(days=3)
    db.commit()
    corps = emailer.relance_texte(copro_a, "1", "Alice", 300.0, 200.0, 100.0, 0.0, "Syndic")
    attendu = (datetime.now() - timedelta(days=3)).strftime("%d/%m")
    assert f"Les coordonnées bancaires ont changé le {attendu}" in corps
    # Passé le délai : plus d'avertissement.
    copro_a.compte_bancaire_modifie_le = datetime.now() - timedelta(days=45)
    db.commit()
    corps = emailer.relance_texte(copro_a, "1", "Alice", 300.0, 200.0, 100.0, 0.0, "Syndic")
    assert "Les coordonnées bancaires ont changé" not in corps
    # Sans compte renseigné : l'ancien message de repli reste.
    copro_a.compte_bancaire_separe = ""
    copro_a.fonds_travaux_iban = ""
    db.commit()
    assert plans_reglement._rib_phrase(copro_a, Decimal("300")).startswith(
        "Le compte bancaire du syndicat n'est pas renseigné")


# ---------------------------------------------------------------- transfert interne
def test_transfert_interne_debite_syndicat_credite_ft_sans_toucher_aux_lots(client, db, copro_a, token_a):
    _comptes(db, copro_a, fonds_travaux_type="livret_a", fonds_travaux_versement="")   # choix (b)
    membre = _make_membre(db, "lot153@test.fr", copro_a)
    db.commit()
    lot = Lot(copropriete_id=copro_a.id, numero="9", designation="Appartement", type="appartement",
              tantiemes=1000, proprietaire_id=membre.id)
    ex = Exercice(copropriete_id=copro_a.id, annee=2026)
    db.add_all([lot, ex])
    db.flush()
    from app.models.appel import AppelFonds, AppelLot
    appel = AppelFonds(exercice_id=ex.id, libelle="Provisions 2026 — T1", date_emission=date(2026, 1, 1),
                       date_echeance=date(2026, 2, 5), montant_total=110.0, inclut_fonds_travaux=True,
                       fonds_travaux_montant=10.0)
    db.add(appel)
    db.flush()
    db.add(AppelLot(appel_id=appel.id, lot_id=lot.id, montant_charges=100.0, montant_fonds_travaux=10.0))
    for typ, cat, mnt, lid in [("encaissement", "charges", 1000.0, None),
                               ("encaissement", "charges", 60.0, lot.id),
                               ("encaissement", "fonds_travaux", 200.0, None)]:
        db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=ex.id, date=date(2026, 1, 15),
                         libelle="Test", type=typ, categorie=cat, montant=mnt, lot_id=lid))
    db.commit()

    t0 = client.get("/api/copro/tresorerie", headers=auth(token_a)).json()
    assert t0["solde_compte"] == 1060.0 and t0["fonds_travaux_solde"] == 200.0
    vent0 = recouvrement.ventilation_lot(db, copro_a, lot)
    attente0 = regularisation.en_attente(db, copro_a.id)
    tot0 = soldes.totaux_lot(db, lot)

    r = client.post("/api/copro/transfert-fonds-travaux", headers=auth(token_a),
                    json={"date": "2026-06-01", "montant": "150.00"})
    assert r.status_code == 200, r.text
    m = r.json()
    assert m["type"] == "transfert" and m["categorie"] == "transfert_fonds_travaux"
    assert m["libelle"] == "Transfert vers le compte du fonds de travaux"
    assert m["lot_id"] is None and m["appel_id"] is None and m["montant"] == 150.0
    assert m["exercice_id"] == ex.id          # exercice de l'année de la date

    t1 = client.get("/api/copro/tresorerie", headers=auth(token_a)).json()
    assert t1["solde_compte"] == 910.0        # 1060 − 150, débite le compte du syndicat
    assert t1["fonds_travaux_solde"] == 350.0  # 200 + 150, crédite le compte du fonds de travaux
    # Aucun compte de copropriétaire ni régularisation touchés.
    db.expire_all()
    assert recouvrement.ventilation_lot(db, copro_a, lot) == vent0
    assert regularisation.en_attente(db, copro_a.id) == attente0
    assert soldes.totaux_lot(db, lot) == tot0
    # Le mouvement figure dans la liste de l'exercice.
    liste = client.get(f"/api/exercices/{ex.id}/mouvements", headers=auth(token_a)).json()
    assert any(x["libelle"] == "Transfert vers le compte du fonds de travaux" and x["type"] == "transfert"
               for x in liste)
    # Refus : montant nul ou négatif, exercice d'une autre copropriété.
    assert client.post("/api/copro/transfert-fonds-travaux", headers=auth(token_a),
                       json={"date": "2026-06-01", "montant": "0"}).status_code == 422
    assert client.post("/api/copro/transfert-fonds-travaux", headers=auth(token_a),
                       json={"date": "2026-06-01", "montant": "-5"}).status_code == 422
    assert client.post("/api/copro/transfert-fonds-travaux", headers=auth(token_a),
                       json={"date": "2026-06-01", "montant": "10",
                             "exercice_id": 999999}).status_code == 422
    # Un copropriétaire ne peut pas déclencher de transfert.
    tok_membre = create_access_token(membre.id, copro_a.id)
    assert client.post("/api/copro/transfert-fonds-travaux", headers=auth(tok_membre),
                       json={"date": "2026-06-01", "montant": "10"}).status_code == 403
