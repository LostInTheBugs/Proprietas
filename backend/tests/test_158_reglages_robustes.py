"""Tâche 158 — Réglages robustes (audit 157, points 3 et 4).

Point 3 : un PUT /api/copro avec `ville: null` (ou tout autre champ texte à null) enregistrait
NULL puis faisait répondre 500 au GET suivant ; ici, l'écriture convertit None en "" (422 clair
pour un champ obligatoire comme `nom`), la validation se fait AVANT le commit et la lecture
tolère None sur tous les champs texte de CoproOut (validateur générique).
Point 4 : l'IBAN et le BIC ne sont validés que s'ils sont MODIFIÉS (valeur normalisée différente
de celle en base) : un ancien IBAN non conforme en base ne bloque plus l'enregistrement de la
ville, même quand le formulaire renvoie tous les champs.
"""
from sqlalchemy import text

from tests.conftest import auth

IBAN_INVALIDE = "FR76 0000 0000 0000 0000 0000 109"   # clé modulo 97 fausse
IBAN_SYND = "FR76 3000 6000 0112 3456 7890 189"
IBAN_AUTRE = "FR14 2004 1010 0505 0001 3M02 606"


def _iban_en_base(db, copro, iban):
    db.execute(text("UPDATE coproprietes SET compte_bancaire_separe = :i WHERE id = :id"),
               {"i": iban, "id": copro.id})
    db.commit()
    db.expire_all()


def _colonne(db, copro, colonne):
    db.expire_all()
    return db.execute(text(f"SELECT {colonne} FROM coproprietes WHERE id = :id"),
                      {"id": copro.id}).scalar()


def test_put_ville_null_puis_get(client, db, copro_a, token_a):
    """PUT ville:null → 200 (chaîne vide), GET suivant 200 (pas de 500)."""
    r = client.put("/api/copro", headers=auth(token_a), json={"ville": None})
    assert r.status_code == 200, r.text
    assert r.json()["ville"] == ""
    assert _colonne(db, copro_a, "ville") == ""
    g = client.get("/api/copro", headers=auth(token_a))
    assert g.status_code == 200, g.text
    assert g.json()["ville"] == ""


def test_put_tous_les_champs_texte_a_null(client, db, copro_a, token_a):
    """Tous les champs texte libres de Copropriete à null : 200, et la lecture reste 200."""
    champs = ["adresse", "ville", "code_postal", "fonds_travaux_compte", "compte_bancaire_separe",
              "compte_syndicat_titulaire", "compte_syndicat_banque", "compte_syndicat_bic",
              "fonds_travaux_titulaire", "fonds_travaux_banque", "fonds_travaux_iban",
              "fonds_travaux_bic", "fonds_travaux_type", "fonds_travaux_versement",
              "smtp_host", "smtp_user", "email_expediteur", "frontend_url",
              "relance_frequence", "relance_heure", "notes"]
    r = client.put("/api/copro", headers=auth(token_a), json={c: None for c in champs})
    assert r.status_code == 200, r.text
    d = r.json()
    for c in champs:
        assert d[c] == "", c
    g = client.get("/api/copro", headers=auth(token_a))
    assert g.status_code == 200, g.text
    for c in champs:
        assert g.json()[c] == "", c
    # Relance : un champ à valeur contrainte passé à null répond 422 clair, jamais 500.
    r2 = client.put("/api/copro", headers=auth(token_a), json={"transparence_comptes": None})
    assert r2.status_code == 422, r2.text
    assert "Transparence" in r2.json()["detail"]


def test_put_nom_null_422_et_rien_enregistre(client, db, copro_a, token_a):
    """`nom` est obligatoire : null → 422 clair, et la ville envoyée dans le même corps ne l'est pas."""
    _iban_en_base(db, copro_a, IBAN_SYND)
    avant_ville = _colonne(db, copro_a, "ville")
    avant_nom = _colonne(db, copro_a, "nom")
    r = client.put("/api/copro", headers=auth(token_a), json={"nom": None, "ville": "Lyon 7e"})
    assert r.status_code == 422, r.text
    assert "nom" in r.json()["detail"].lower()
    assert _colonne(db, copro_a, "ville") == avant_ville
    assert _colonne(db, copro_a, "nom") == avant_nom


def test_put_invalide_n_enregistre_rien(client, db, copro_a, token_a):
    """Validation avant le commit : un PUT refusé (IBAN modifié non conforme) ne touche pas la ville."""
    _iban_en_base(db, copro_a, IBAN_SYND)
    avant_ville = _colonne(db, copro_a, "ville")
    r = client.put("/api/copro", headers=auth(token_a),
                   json={"ville": "Lyon 7e", "compte_bancaire_separe": "FR76 3000 6000 0112 3456 7890 188"})
    assert r.status_code == 422, r.text
    assert "clé de contrôle invalide" in r.json()["detail"]
    assert _colonne(db, copro_a, "ville") == avant_ville
    assert _colonne(db, copro_a, "compte_bancaire_separe") == IBAN_SYND


def test_ville_seule_avec_ancien_iban_non_conforme(client, db, copro_a, token_a):
    """Ancien IBAN non conforme en base : modifier la ville seule répond 200, l'IBAN reste tel quel."""
    _iban_en_base(db, copro_a, IBAN_INVALIDE)
    r = client.put("/api/copro", headers=auth(token_a), json={"ville": "Paris 11e"})
    assert r.status_code == 200, r.text
    assert r.json()["ville"] == "Paris 11e"
    assert r.json()["compte_bancaire_separe"] == IBAN_INVALIDE
    g = client.get("/api/copro", headers=auth(token_a))
    assert g.status_code == 200, g.text
    assert g.json()["compte_bancaire_separe"] == IBAN_INVALIDE
    assert _colonne(db, copro_a, "compte_bancaire_modifie_le") is None


def test_formulaire_complet_avec_ancien_iban_inchange_200(client, db, copro_a, token_a):
    """Le formulaire envoie tous les champs, IBAN/BIC inchangés compris : la ville passe quand même."""
    _iban_en_base(db, copro_a, IBAN_INVALIDE)
    complet = {
        "nom": "Résidence A", "adresse": "1 rue A", "ville": "Lyon 7e", "code_postal": "75011",
        "annee_construction": 1970, "fonds_travaux_actif": True, "fonds_travaux_taux_pct": 5,
        "fonds_travaux_depuis": None, "fonds_travaux_compte": "",
        "compte_bancaire_separe": IBAN_INVALIDE,
        "compte_syndicat_titulaire": "", "compte_syndicat_banque": "", "compte_syndicat_bic": "",
        "fonds_travaux_titulaire": "", "fonds_travaux_banque": "", "fonds_travaux_iban": "",
        "fonds_travaux_bic": "", "fonds_travaux_type": "", "fonds_travaux_versement": "",
        "notes": "",
        "transparence_comptes": "prive", "jitsi_url": "",
    }
    r = client.put("/api/copro", headers=auth(token_a), json=complet)
    assert r.status_code == 200, r.text
    assert r.json()["ville"] == "Lyon 7e"
    assert r.json()["compte_bancaire_separe"] == IBAN_INVALIDE
    # Même IBAN sans espaces dans le corps (valeur normalisée identique) : inchangé, pas revalidé.
    r2 = client.put("/api/copro", headers=auth(token_a),
                    json={"ville": "Lyon 8e", "compte_bancaire_separe": IBAN_INVALIDE.replace(" ", "")})
    assert r2.status_code == 200, r2.text
    assert r2.json()["ville"] == "Lyon 8e"
    assert r2.json()["compte_bancaire_separe"] == IBAN_INVALIDE
    assert _colonne(db, copro_a, "compte_bancaire_modifie_le") is None


def test_iban_bic_modifies_valides_et_invalides(client, db, copro_a, token_a):
    """Un IBAN MODIFIÉ reste validé (422 si non conforme, 200 + formaté si conforme) ; idem BIC."""
    _iban_en_base(db, copro_a, IBAN_INVALIDE)
    r = client.put("/api/copro", headers=auth(token_a), json={"compte_bancaire_separe": "FR76 3000 6000 0112 3456 7890 188"})
    assert r.status_code == 422, r.text
    assert _colonne(db, copro_a, "compte_bancaire_separe") == IBAN_INVALIDE
    r2 = client.put("/api/copro", headers=auth(token_a),
                    json={"compte_bancaire_separe": IBAN_AUTRE.replace(" ", ""), "compte_syndicat_bic": "bnpafrpp"})
    assert r2.status_code == 200, r2.text
    assert r2.json()["compte_bancaire_separe"] == IBAN_AUTRE
    assert r2.json()["compte_syndicat_bic"] == "BNPAFRPP"
    r3 = client.put("/api/copro", headers=auth(token_a), json={"compte_syndicat_bic": "BNPA"})
    assert r3.status_code == 422, r3.text
    assert _colonne(db, copro_a, "compte_syndicat_bic") == "BNPAFRPP"


def test_lecture_tolere_null_sur_tous_les_textes(client, db, copro_a, token_a):
    """CoproOut : validateur générique (plus de liste à la main) — NULL sur des champs texte non
    couverts par la tâche 156 (adresse, code_postal, notes, devise, regles_pays, smtp_*, relance_*)."""
    db.execute(text(
        "UPDATE coproprietes SET adresse = NULL, ville = NULL, code_postal = NULL, notes = NULL,"
        " devise = NULL, regles_pays = NULL, smtp_host = NULL, smtp_user = NULL,"
        " email_expediteur = NULL, frontend_url = NULL, relance_frequence = NULL,"
        " relance_heure = NULL, fonds_travaux_compte = NULL WHERE id = :id"), {"id": copro_a.id})
    db.commit()
    db.expire_all()
    g = client.get("/api/copro", headers=auth(token_a))
    assert g.status_code == 200, g.text
    d = g.json()
    for champ in ("adresse", "ville", "code_postal", "notes", "smtp_host", "smtp_user",
                  "email_expediteur", "frontend_url", "relance_frequence", "relance_heure",
                  "fonds_travaux_compte"):
        assert d[champ] == "", champ
    assert d["devise"] == "" and d["regles_pays"] == ""   # NULL lu tel quel, sans 500
