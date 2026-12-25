"""Migration b153c0f1a2d3 : compte du fonds de travaux (tâche 153), IBAN existant repris sans perte.

L'IBAN unique existant (`coproprietes.compte_bancaire_separe`) reste en place comme IBAN du compte du
syndicat ; les colonnes du compte du fonds de travaux sont ajoutées vides, puis retirées au retour
arrière sans toucher à `compte_bancaire_separe`.
"""
from alembic import command
from sqlalchemy import create_engine, inspect, text

from app import demarrage

BASE = "a7c4d2e9f103"
IBAN = "FR76 3000 6000 0112 3456 7890 189"


def _colonnes(moteur, table):
    return [c["name"] for c in inspect(moteur).get_columns(table)]


def test_migration_reprend_l_iban_existant_comme_compte_du_syndicat(tmp_path):
    url = f"sqlite:///{tmp_path / 'm153.db'}"
    cfg = demarrage.config_alembic(url)
    command.upgrade(cfg, BASE)
    moteur = create_engine(url)
    with moteur.begin() as c:
        c.execute(text("insert into coproprietes (id, nom, compte_bancaire_separe) "
                       "values (1, 'Résidence Tilleuls', :iban)"), {"iban": IBAN})
    command.upgrade(cfg, "head")
    moteur = create_engine(url)
    cols = _colonnes(moteur, "coproprietes")
    for nom in ("compte_syndicat_titulaire", "compte_syndicat_banque", "compte_syndicat_bic",
                "fonds_travaux_titulaire", "fonds_travaux_banque", "fonds_travaux_iban",
                "fonds_travaux_bic", "fonds_travaux_type", "fonds_travaux_versement",
                "compte_bancaire_modifie_le"):
        assert nom in cols, nom
    with moteur.connect() as c:
        ligne = c.execute(text("select compte_bancaire_separe, fonds_travaux_iban, fonds_travaux_type, "
                               "fonds_travaux_versement, compte_bancaire_modifie_le from coproprietes "
                               "where id = 1")).one()
    assert ligne[0] == IBAN                       # IBAN existant intact, sans copie ni perte
    assert ligne[1] is None and ligne[2] is None and ligne[3] is None and ligne[4] is None
    command.downgrade(cfg, BASE)
    moteur = create_engine(url)
    cols = _colonnes(moteur, "coproprietes")
    assert "fonds_travaux_iban" not in cols and "fonds_travaux_type" not in cols
    assert "compte_bancaire_modifie_le" not in cols
    with moteur.connect() as c:
        assert c.execute(text("select compte_bancaire_separe from coproprietes where id = 1")).scalar() == IBAN
    command.upgrade(cfg, "head")
    assert "fonds_travaux_iban" in _colonnes(create_engine(url), "coproprietes")
