"""Tâche 156 — page Réglages vide en production : GET /api/copro répondait 500.

La migration b153c0f1a2d3 (comptes bancaires, tâche 153) a ajouté dix colonnes NULLABLE sans
server_default : restées NULL sur les lignes existantes, neuf d'entre elles (`str` dans CoproOut)
faisaient échouer la validation de la réponse (ResponseValidationError → 500 sur /api/copro), et
Settings.tsx, qui attend la copropriété avant de rendre la page, restait sur `return null`.
La lecture est tolérante aux NULL ; l'écriture reste stricte (IBAN clé mod 97, BIC → 422).
"""
from sqlalchemy import text

from tests.conftest import auth

IBAN_NON_CONFORME = "FR76 0000 0000 0000 0000 0000 109"   # même forme que la production, clé fausse


def _colonnes_nulles(db, copro):
    """État de la production après la migration 153 : colonnes ajoutées restées NULL."""
    db.execute(text(
        "UPDATE coproprietes SET compte_syndicat_titulaire = NULL, compte_syndicat_banque = NULL,"
        " compte_syndicat_bic = NULL, fonds_travaux_titulaire = NULL, fonds_travaux_banque = NULL,"
        " fonds_travaux_iban = NULL, fonds_travaux_bic = NULL, fonds_travaux_type = NULL,"
        " fonds_travaux_versement = NULL, compte_bancaire_modifie_le = NULL,"
        " compte_bancaire_separe = :iban, transparence_comptes = 'partage', appel_nb_defaut = 12"
        " WHERE id = :id"), {"iban": IBAN_NON_CONFORME, "id": copro.id})
    db.commit()
    db.expire_all()


def test_lecture_copro_champs_nuls_et_iban_non_conforme_sans_500(client, db, copro_a, token_a):
    """Le GET consommé par Réglages doit répondre 200, pas 500 (neuf champs NULL + IBAN libre)."""
    _colonnes_nulles(db, copro_a)
    r = client.get("/api/copro", headers=auth(token_a))
    assert r.status_code == 200, r.text
    d = r.json()
    for champ in ("compte_syndicat_titulaire", "compte_syndicat_banque", "compte_syndicat_bic",
                  "fonds_travaux_titulaire", "fonds_travaux_banque", "fonds_travaux_iban",
                  "fonds_travaux_bic", "fonds_travaux_type", "fonds_travaux_versement"):
        assert d[champ] == "", champ          # NULL lu comme chaîne vide
    assert d["compte_bancaire_separe"] == IBAN_NON_CONFORME   # texte existant renvoyé tel quel
    assert d["transparence_comptes"] == "partage"
    assert d["appel_nb_defaut"] == 12


def test_lecture_tresorerie_champs_nuls_sans_500(client, db, copro_a, token_a):
    """L'écran du copropriétaire (Trésorerie) ne doit pas tomber non plus."""
    _colonnes_nulles(db, copro_a)
    r = client.get("/api/copro/tresorerie", headers=auth(token_a))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["compte_syndicat_bic"] == ""
    assert d["fonds_travaux_iban"] == ""
    assert d["compte_bancaire_separe"] == IBAN_NON_CONFORME


def test_ecriture_reste_stricte(client, db, copro_a, token_a):
    """Lecture tolérante, écriture stricte : un IBAN non conforme envoyé au PUT est refusé 422.
    Tâche 158 : la validation ne porte que sur un IBAN MODIFIÉ — l'IBAN en base est donc conforme
    avant l'envoi de la valeur fautive."""
    IBAN_VALIDE = "FR76 3000 6000 0112 3456 7890 189"
    _colonnes_nulles(db, copro_a)
    db.execute(text("UPDATE coproprietes SET compte_bancaire_separe = :v WHERE id = :id"),
               {"v": IBAN_VALIDE, "id": copro_a.id})
    db.commit()
    db.expire_all()
    r = client.put("/api/copro", headers=auth(token_a), json={"compte_bancaire_separe": IBAN_NON_CONFORME})
    assert r.status_code == 422
    assert "clé de contrôle invalide" in r.json()["detail"]
    # Ancien IBAN non conforme en base (saisie antérieure) : un PUT qui ne le modifie pas passe
    # et relit les champs NULL (tâche 158, point 4).
    db.execute(text("UPDATE coproprietes SET compte_bancaire_separe = :v WHERE id = :id"),
               {"v": IBAN_NON_CONFORME, "id": copro_a.id})
    db.commit()
    db.expire_all()
    r2 = client.put("/api/copro", headers=auth(token_a), json={"appel_nb_defaut": 12})
    assert r2.status_code == 200, r2.text
    assert r2.json()["compte_syndicat_bic"] == ""
    assert r2.json()["compte_bancaire_separe"] == IBAN_NON_CONFORME
