"""Tâche 162 — colonnes NULLABLE lues par des champs d'API non optionnels (audit 157, constat 2).

En 2026.12.036, une colonne NULL lue par un champ `str` non optionnel d'un schéma `*Out` faisait
échouer la sérialisation de la réponse (`ResponseValidationError`) : 500 sur la route entière
(`GET /api/copro` avec `ville` NULL). L'inventaire de l'audit 157 comptait 92 colonnes de ce type
sur 17 tables ; recalculé sur `main` avant ce correctif : 94 (dont 75 sans aucune garde).

Le test est générique : il met à NULL, au niveau SQL, TOUTES les colonnes nullables de
l'inventaire — colonnes NULLABLE en base lues par un champ non optionnel d'un `*Out` — puis appelle
chaque GET de liste et de détail qui sérialise un `*Out` (route et identifiants repris de la
matrice des droits). Attendu : 200 partout.

Les colonnes qui ne doivent jamais être vides (montants, quantités, booléens d'état, rôle, voix,
date du journal) ne sont plus nullables : la migration `d4b6f8a2c1e3` les a remplies et rendues NOT
NULL, elles sortent donc du périmètre du test. Les autres sont lues par une valeur neutre
(`SortieToleree`) ou sont devenues `Optional` (absence = sens métier : `ContratOut.date_fin`,
`MouvementOut.piece_path`).
"""
import typing
from collections import defaultdict
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import text

import app.schemas as schemas
from app import models  # noqa: F401 — enregistre les modèles sur Base.metadata
from app.core.database import Base
from app.models.ag import Vote
from app.models.audit import AuditLog
from app.models.invitation import Invitation
from tests.conftest import auth
from tests.test_matrice_droits import ROUTES, _chemin, _role, objets  # noqa: F401 (fixture)


def _optionnel(annotation) -> bool:
    return (annotation is None or type(None) in typing.get_args(annotation)
            or str(annotation) == "typing.Any")


def _inventaire():
    """(table, colonne) : colonne NULLABLE en base lue par un champ non optionnel d'un `*Out`.

    Même méthode que `audit157/inventaire_nullables.py` : chaque schéma `*Out` (from_attributes)
    est rapproché du modèle dont les colonnes couvrent le plus de ses champs.
    """
    modeles = {m.class_.__name__: m.class_ for m in Base.registry.mappers}
    outs = [o for o in vars(schemas).values()
            if isinstance(o, type) and issubclass(o, BaseModel) and o is not BaseModel
            and o.__name__.endswith("Out") and (o.model_config or {}).get("from_attributes")]
    lignes = set()
    for sch in outs:
        champs = set(sch.model_fields)
        meilleur, score = None, 0.0
        for mod in modeles.values():
            cols = {c.name for c in mod.__table__.columns}
            communs = len(champs & cols) / len(champs)
            if communs > score:
                meilleur, score = mod, communs
        if meilleur is None or score < 0.3:
            continue
        cols = {c.name: c for c in meilleur.__table__.columns}
        for nom, field in sch.model_fields.items():
            col = cols.get(nom)
            if col is None or not col.nullable or _optionnel(field.annotation):
                continue
            lignes.add((meilleur.__tablename__, nom))
    return sorted(lignes)


def _nullables_en_base(db, table):
    """Colonnes réellement NULLABLE dans la base (PRAGMA) : ni NOT NULL, ni clé primaire."""
    return {r[1] for r in db.execute(text(f'PRAGMA table_info("{table}")'))
            if r[3] == 0 and r[5] == 0}


def _mettre_a_null(db):
    """Met à NULL, en SQL, toutes les colonnes de l'inventaire encore nullables. Rend le détail."""
    par_table = defaultdict(list)
    for table, colonne in _inventaire():
        if colonne in _nullables_en_base(db, table):
            par_table[table].append(colonne)
    for table, colonnes in par_table.items():
        db.execute(text(f'UPDATE "{table}" SET ' + ", ".join(f'"{c}" = NULL' for c in colonnes)))
    db.commit()
    db.expire_all()
    return dict(par_table)


def _porte_un_out(modele) -> bool:
    if modele is None:
        return False
    args = typing.get_args(modele)
    if args:
        return any(_porte_un_out(a) for a in args)
    return (isinstance(modele, type) and issubclass(modele, BaseModel)
            and modele.__name__.endswith("Out"))


def _gets_de_lecture():
    """GET de liste et de détail qui sérialisent un `*Out`, joignables par le syndic."""
    return [(m, p, r) for m, p, r in ROUTES
            if m == "GET" and _porte_un_out(getattr(r, "response_model", None))
            and _role(r) in ("syndic", "connecte")]


def test_get_sur_colonnes_nullables(client, db, copro_a, syndic_a, token_a, objets):
    ids, membre = objets
    # Tables exposées par un GET qui sérialise un *Out mais absentes de la fixture `objets`.
    db.add_all([
        Invitation(ag_id=ids["ag_id"], personne_id=membre.id, date_envoi=datetime.now()),
        Vote(resolution_id=ids["res_id"], lot_id=ids["lot_id"]),
        AuditLog(action="test_162"),
    ])
    db.commit()

    routes = _gets_de_lecture()
    assert len(routes) >= 20, f"{len(routes)} routes de lecture seulement : sélection cassée"

    # 1. Sans NULL : la fixture est saine. Les routes qui demandent un paramètre de requête sans
    #    défaut (422) sont hors du périmètre : on ne garde que celles qui répondent 200 ici.
    lues, exclues = [], []
    for m, p, r in routes:
        rep = client.get(_chemin(p, ids), headers=auth(token_a))
        (lues if rep.status_code == 200 else exclues).append((m, p, r))
    assert len(lues) >= 20, f"{len(lues)} routes de lecture, {len(exclues)} exclues : {exclues}"

    # 2. Toutes les colonnes nullables de l'inventaire à NULL, au niveau SQL.
    par_table = _mettre_a_null(db)
    assert par_table, "aucune colonne nullable trouvée : l'inventaire n'a rien retenu"

    # 3. Les mêmes GET : 200 partout.
    erreurs = []
    for m, p, r in lues:
        rep = client.get(_chemin(p, ids), headers=auth(token_a))
        if rep.status_code != 200:
            erreurs.append(f"{m} {p} → {rep.status_code} {rep.text[:200]}")
    assert not erreurs, "\n".join(erreurs)


def test_colonnes_texte_nulles_200(client, db, copro_a, token_a, objets):
    """Champs TEXTE non optionnels : le cas historique de 2026.12.036 (`ville` NULL → 500 sur
    `GET /api/copro`) et les autres tables (`ContactOut.telephone`, `ContratOut.reference`,
    `LotOut.designation`, `TravauxOut.statut`...), qui répondaient encore 500 sur `main` avant ce
    correctif (ResponseValidationError: string_type). La lecture rend une chaîne vide, jamais 500 ;
    `ContratOut.date_fin` (devenue `Optional`) rend `null`."""
    for table, colonnes in (
            ("coproprietes", ["ville", "adresse", "code_postal", "devise", "regles_pays",
                              "smtp_host", "relance_heure", "notes"]),
            ("contacts", ["telephone", "email", "adresse", "site_web", "notes", "type", "categorie"]),
            ("contrats", ["reference", "date_debut", "date_fin", "notes", "type"]),
            ("lots", ["designation", "notes", "type"]),
            ("documents", ["categorie", "fichier"]),
            ("carnet_entretien", ["prestataire", "description", "type_intervention"]),
            ("travaux", ["notes", "categorie", "statut"]),
            ("ags", ["lieu", "notes", "statut", "type_ag"])):
        db.execute(text(f'UPDATE "{table}" SET '
                        + ", ".join(f'"{c}" = NULL' for c in colonnes)))
    db.commit()
    db.expire_all()
    for url, champs in (("/api/copro", ["ville", "adresse", "devise"]),
                        ("/api/contacts", ["telephone", "type"]),
                        ("/api/contrats", ["reference", "date_debut"]),
                        ("/api/lots", ["designation", "notes", "type"]),
                        ("/api/documents", ["categorie", "fichier"]),
                        ("/api/carnet", ["prestataire", "description"]),
                        ("/api/travaux", ["notes", "statut"]),
                        ("/api/ag", ["lieu", "notes"])):
        r = client.get(url, headers=auth(token_a))
        assert r.status_code == 200, (url, r.text[:200])
        corps = r.json()
        element = corps[0] if isinstance(corps, list) else corps
        for champ in champs:
            assert element[champ] == "", (url, champ, element[champ])
    contrats = client.get("/api/contrats", headers=auth(token_a)).json()
    assert contrats[0]["date_fin"] is None
