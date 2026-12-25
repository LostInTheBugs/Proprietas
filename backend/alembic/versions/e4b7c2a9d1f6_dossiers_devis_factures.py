"""scission du dossier « Devis et factures » en « Devis » et « Factures »

Pour chaque copropriété : « Devis et factures » est renommé « Factures » (même identifiant : ses
sous-dossiers créés par l'utilisateur restent dessous), « Devis » est créé s'il manque. Seuls les
documents restés À LA RACINE de leur dossier par défaut sont déplacés : devis → « Devis »,
factures → « Factures », factures encore à la racine de « Contrats » → « Factures ». Un document
déplacé à la main dans un autre dossier ou dans un sous-dossier n'est pas touché. Les dossiers par
défaut reprennent l'ordre de DOSSIERS_DEFAUT, les dossiers de l'utilisateur passent après. Une
copropriété sans dossier à la racine n'est pas touchée. La catégorie des documents est conservée.

Downgrade documenté : « Factures » redevient « Devis et factures », le contenu de « Devis »
(documents et sous-dossiers) y est replacé et « Devis » est supprimé ; les factures sorties de
« Contrats » restent dans « Devis et factures » (leur provenance d'origine n'est pas enregistrée).

Revision ID: e4b7c2a9d1f6
Revises: a7c4d2e9f103
Create Date: 2026-12-25
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e4b7c2a9d1f6"
down_revision: Union[str, Sequence[str], None] = "b153c0f1a2d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DOSSIERS_DEFAUT = ("Assemblées", "Comptabilité", "Contrats", "Devis", "Factures",
                   "Diagnostics", "Règlement de copropriété", "Travaux", "Divers")
ANCIENS_DEFAUT = ("Assemblées", "Comptabilité", "Contrats", "Devis et factures",
                  "Diagnostics", "Règlement de copropriété", "Travaux", "Divers")
ANCIEN = "Devis et factures"

dossiers = sa.Table(
    "dossiers_documents", sa.MetaData(),
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("copropriete_id", sa.Integer),
    sa.Column("nom", sa.String),
    sa.Column("parent_id", sa.Integer),
    sa.Column("ordre", sa.Integer),
)


def _racines(bind, copro_id):
    return bind.execute(
        sa.text("select id, nom, ordre from dossiers_documents "
                "where copropriete_id = :c and parent_id is null order by ordre, id"),
        {"c": copro_id}).fetchall()


def _renumeroter(bind, copro_id, noms):
    racines = _racines(bind, copro_id)
    par_nom = {}
    for ident, nom, ordre in racines:
        par_nom.setdefault(nom, ident)
    perso = [ident for ident, nom, ordre in racines if nom not in noms]
    for i, nom in enumerate(noms, 1):
        if nom in par_nom:
            bind.execute(sa.text("update dossiers_documents set ordre = :o where id = :i"),
                         {"o": i, "i": par_nom[nom]})
    for j, ident in enumerate(perso, len(noms) + 1):
        bind.execute(sa.text("update dossiers_documents set ordre = :o where id = :i"),
                     {"o": j, "i": ident})


def _par_nom(bind, copro_id):
    par_nom = {}
    for ident, nom, ordre in _racines(bind, copro_id):
        par_nom.setdefault(nom, ident)
    return par_nom


def upgrade() -> None:
    bind = op.get_bind()
    for (copro_id,) in bind.execute(sa.text("select id from coproprietes order by id")).fetchall():
        racines = _racines(bind, copro_id)
        if not racines:
            continue
        par_nom = {nom: ident for ident, nom, ordre in racines}
        ancien_id = par_nom.get(ANCIEN)
        if ancien_id is not None and "Factures" not in par_nom:
            bind.execute(sa.text("update dossiers_documents set nom = 'Factures' where id = :i"),
                         {"i": ancien_id})
            par_nom["Factures"] = ancien_id
        for nom in ("Devis", "Factures"):
            if nom not in par_nom:
                res = bind.execute(dossiers.insert().values(copropriete_id=copro_id, nom=nom,
                                                            parent_id=None, ordre=0))
                par_nom[nom] = res.inserted_primary_key[0]
        _renumeroter(bind, copro_id, DOSSIERS_DEFAUT)
        factures_id = par_nom["Factures"]
        if ancien_id is not None:
            bind.execute(sa.text("update documents set dossier_id = :d where copropriete_id = :c "
                                 "and dossier_id = :s and categorie = 'devis'"),
                         {"d": par_nom["Devis"], "c": copro_id, "s": ancien_id})
        sources = set()
        if ancien_id is not None:
            sources.add(ancien_id)
        if "Contrats" in par_nom:
            sources.add(par_nom["Contrats"])
        for source in sources - {factures_id}:
            bind.execute(sa.text("update documents set dossier_id = :d where copropriete_id = :c "
                                 "and dossier_id = :s and categorie = 'facture'"),
                         {"d": factures_id, "c": copro_id, "s": source})


def downgrade() -> None:
    bind = op.get_bind()
    for (copro_id,) in bind.execute(sa.text("select id from coproprietes order by id")).fetchall():
        if not _racines(bind, copro_id):
            continue
        par_nom = _par_nom(bind, copro_id)
        cible = par_nom.get(ANCIEN)
        devis = par_nom.get("Devis")
        if cible is None:
            if "Factures" in par_nom:
                bind.execute(sa.text("update dossiers_documents set nom = :n where id = :i"),
                             {"n": ANCIEN, "i": par_nom["Factures"]})
                cible = par_nom["Factures"]
            elif devis is not None:
                bind.execute(sa.text("update dossiers_documents set nom = :n where id = :i"),
                             {"n": ANCIEN, "i": devis})
                cible, devis = devis, None
        if cible is not None and devis is not None and devis != cible:
            bind.execute(sa.text("update documents set dossier_id = :c where copropriete_id = :p "
                                 "and dossier_id = :d"), {"c": cible, "p": copro_id, "d": devis})
            bind.execute(sa.text("update dossiers_documents set parent_id = :c where copropriete_id = :p "
                                 "and parent_id = :d"), {"c": cible, "p": copro_id, "d": devis})
            bind.execute(sa.text("delete from dossiers_documents where id = :d"), {"d": devis})
        _renumeroter(bind, copro_id, ANCIENS_DEFAUT)
