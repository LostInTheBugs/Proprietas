"""Sondage de dates par intervalles de disponibilité (tâche 113).

- `ag_sondages` : + `duree_minutes` (60 par défaut, durée estimée de l'AG pour tout le sondage) et
  + `debut_retenu` (datetime) ; `creneau_retenu_id` disparaît avec les créneaux ;
- nouvelle table `ag_sondage_disponibilites` : un intervalle de disponibilité par personne et proposition ;
- `ag_sondage_creneaux` et `ag_sondage_reponses` sont supprimées : leurs réponses sont converties en
  intervalles (les créneaux contigus d'une même personne sont fusionnés), durée estimée 60 min pour les
  sondages existants.

Revision ID: c113e4f5a6b7
Revises: b4c7d9e1f2a3
"""
from datetime import datetime, time, timedelta

import sqlalchemy as sa
from alembic import op

revision = "c113e4f5a6b7"
down_revision = "b4c7d9e1f2a3"
branch_labels = None
depends_on = None


def _dt(jour, hhmm: str) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime.combine(jour, time(h, m))


def _fusionner(lignes: list) -> list[dict]:
    """Créneaux contigus d'une même (proposition, personne) fusionnés en intervalles."""
    out: list[dict] = []
    for ligne in lignes:
        cle = (ligne["proposition_id"], ligne["personne_id"])
        if out and out[-1]["cle"] == cle and out[-1]["fin"] == ligne["debut"]:
            out[-1]["fin"] = ligne["fin"]
            out[-1]["repondu_le"] = max(out[-1]["repondu_le"], ligne["repondu_le"])
            continue
        out.append({"cle": cle, "proposition_id": ligne["proposition_id"],
                    "personne_id": ligne["personne_id"], "debut": ligne["debut"],
                    "fin": ligne["fin"], "repondu_le": ligne["repondu_le"]})
    return out


def upgrade() -> None:
    with op.batch_alter_table("ag_sondages") as batch:
        batch.add_column(sa.Column("duree_minutes", sa.Integer(), nullable=False, server_default="60"))
        batch.add_column(sa.Column("debut_retenu", sa.DateTime(), nullable=True))
    op.create_table(
        "ag_sondage_disponibilites",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("proposition_id", sa.Integer(),
                  sa.ForeignKey("ag_sondage_propositions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("personne_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("debut", sa.DateTime(), nullable=False),
        sa.Column("fin", sa.DateTime(), nullable=False),
        sa.Column("repondu_le", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("proposition_id", "personne_id", "debut",
                            name="uq_ag_sondage_disponibilites_debut"),
    )
    op.create_index("ix_ag_sondage_disponibilites_proposition_id", "ag_sondage_disponibilites",
                    ["proposition_id"])
    op.create_index("ix_ag_sondage_disponibilites_personne_id", "ag_sondage_disponibilites", ["personne_id"])

    conn = op.get_bind()
    # Le début retenu devient un datetime : celui du créneau retenu, quand il y en a un.
    conn.execute(sa.text(
        "UPDATE ag_sondages SET debut_retenu = ("
        " SELECT c.debut FROM ag_sondage_creneaux c"
        " JOIN ag_sondage_propositions p ON p.id = c.proposition_id"
        " WHERE p.sondage_id = ag_sondages.id AND c.id = ag_sondages.creneau_retenu_id)"
        " WHERE creneau_retenu_id IS NOT NULL"))

    # Réponses existantes : chaque (proposition, personne) devient un ou plusieurs intervalles.
    meta = sa.MetaData()
    reponses = sa.Table("ag_sondage_reponses", meta, autoload_with=conn)
    creneaux = sa.Table("ag_sondage_creneaux", meta, autoload_with=conn)
    propositions = sa.Table("ag_sondage_propositions", meta, autoload_with=conn)
    lignes = conn.execute(
        sa.select(propositions.c.id.label("proposition_id"), reponses.c.personne_id,
                  creneaux.c.debut, creneaux.c.fin, reponses.c.repondu_le)
        .select_from(reponses.join(creneaux, reponses.c.creneau_id == creneaux.c.id)
                     .join(propositions, creneaux.c.proposition_id == propositions.c.id))
        .order_by(propositions.c.id, reponses.c.personne_id, creneaux.c.debut)).mappings().all()
    intervalles = _fusionner([dict(l) for l in lignes])
    if intervalles:
        dispo = sa.table(
            "ag_sondage_disponibilites",
            sa.column("proposition_id", sa.Integer), sa.column("personne_id", sa.Integer),
            sa.column("debut", sa.DateTime), sa.column("fin", sa.DateTime),
            sa.column("repondu_le", sa.DateTime))
        op.bulk_insert(dispo, [{k: v for k, v in i.items() if k != "cle"} for i in intervalles])

    op.drop_table("ag_sondage_reponses")
    op.drop_table("ag_sondage_creneaux")
    with op.batch_alter_table("ag_sondages") as batch:
        batch.drop_column("creneau_retenu_id")


def downgrade() -> None:
    conn = op.get_bind()
    op.create_table(
        "ag_sondage_creneaux",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("proposition_id", sa.Integer(),
                  sa.ForeignKey("ag_sondage_propositions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("debut", sa.DateTime(), nullable=False),
        sa.Column("fin", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("proposition_id", "debut", name="uq_ag_sondage_creneaux_debut"),
    )
    op.create_index("ix_ag_sondage_creneaux_proposition_id", "ag_sondage_creneaux", ["proposition_id"])
    op.create_table(
        "ag_sondage_reponses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("creneau_id", sa.Integer(), sa.ForeignKey("ag_sondage_creneaux.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("personne_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repondu_le", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("creneau_id", "personne_id", name="uq_ag_sondage_reponses_creneau_personne"),
    )
    op.create_index("ix_ag_sondage_reponses_creneau_id", "ag_sondage_reponses", ["creneau_id"])
    op.create_index("ix_ag_sondage_reponses_personne_id", "ag_sondage_reponses", ["personne_id"])

    with op.batch_alter_table("ag_sondages") as batch:
        batch.add_column(sa.Column("creneau_retenu_id", sa.Integer(), nullable=True))

    # Créneaux d'une heure reconstruits depuis chaque plage (les plages non entières perdent leur reste),
    # en Python : les bornes horaires sont des chaînes "HH:MM" et aucun SQL propre à un moteur n'est utilisé.
    meta = sa.MetaData()
    propositions = sa.Table("ag_sondage_propositions", meta, autoload_with=conn)
    creneaux = sa.Table("ag_sondage_creneaux", meta, autoload_with=conn)
    dispo = sa.Table("ag_sondage_disponibilites", meta, autoload_with=conn)
    reponses = sa.Table("ag_sondage_reponses", meta, autoload_with=conn)

    par_proposition: dict[int, list[tuple[int, datetime, datetime]]] = {}
    for p in conn.execute(sa.select(propositions).order_by(propositions.c.id)).mappings():
        debut = _dt(p["date"], p["heure_debut"])
        fin = _dt(p["date"], p["heure_fin"])
        par_proposition[p["id"]] = []
        while debut + timedelta(hours=1) <= fin:
            row = conn.execute(creneaux.insert().values(proposition_id=p["id"], debut=debut,
                                                        fin=debut + timedelta(hours=1)))
            par_proposition[p["id"]].append((row.inserted_primary_key[0], debut, debut + timedelta(hours=1)))
            debut += timedelta(hours=1)

    # Réponses : chaque intervalle recouvre entièrement les créneaux qu'il contient.
    deja = set()
    for d in conn.execute(sa.select(dispo).order_by(dispo.c.id)).mappings():
        for creneau_id, debut, fin in par_proposition.get(d["proposition_id"], []):
            if d["debut"] <= debut and fin <= d["fin"] and (creneau_id, d["personne_id"]) not in deja:
                deja.add((creneau_id, d["personne_id"]))
                conn.execute(reponses.insert().values(creneau_id=creneau_id, personne_id=d["personne_id"],
                                                      repondu_le=d["repondu_le"]))
    sondages = sa.Table("ag_sondages", meta, autoload_with=conn)
    creneau_de = {(c["proposition_id"], c["debut"]): c["id"]
                  for c in conn.execute(sa.select(creneaux)).mappings()}
    proposition_de = {p["id"]: p["sondage_id"]
                      for p in conn.execute(sa.select(propositions)).mappings()}
    for s in conn.execute(sa.select(sondages.c.id, sondages.c.debut_retenu)).mappings():
        if s["debut_retenu"] is None:
            continue
        retenu = next((cid for (pid, debut), cid in creneau_de.items()
                       if proposition_de[pid] == s["id"] and debut == s["debut_retenu"]), None)
        if retenu is not None:
            conn.execute(sondages.update().where(sondages.c.id == s["id"])
                         .values(creneau_retenu_id=retenu))

    op.drop_index("ix_ag_sondage_disponibilites_personne_id", table_name="ag_sondage_disponibilites")
    op.drop_index("ix_ag_sondage_disponibilites_proposition_id", table_name="ag_sondage_disponibilites")
    op.drop_table("ag_sondage_disponibilites")
    with op.batch_alter_table("ag_sondages") as batch:
        batch.drop_column("debut_retenu")
        batch.drop_column("duree_minutes")
