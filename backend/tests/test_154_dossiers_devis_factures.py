"""Tâche 154 : dossiers « Devis » et « Factures » (scission de « Devis et factures »).

- création : devis → Devis, facture → Factures (même rattachée à un contrat), contrat/assurance → Contrats ;
- migration e4b7c2a9d1f6 : seuls les documents restés à la racine de leur dossier par défaut bougent,
  sous-dossiers de l'utilisateur, dossiers personnels et déplacements manuels sont conservés,
  chaque copropriété est traitée séparément ;
- restauration d'une sauvegarde d'après la tâche 138 (dossier « Devis et factures ») : scission appliquée.
"""
from datetime import date

from alembic import command
from sqlalchemy import create_engine, text

from app import demarrage
from app.models.contrat import Contrat
from app.models.document import Document
from app.models.exercice import Exercice
from app.models.mouvement import Mouvement
from tests.conftest import auth
from tests.test_dossiers_documents import DOSSIERS, _arbre, _dossier, _reecrire, _upload
from tests.test_sauvegarde import _export, _import

REVISION_AVANT = "a7c4d2e9f103"
ANCIEN = "Devis et factures"


def _inserer(url, sql, params):
    with create_engine(url).begin() as c:
        c.execute(text(sql), params)


def _dossiers(url, copro_id):
    """Racines triées (nom, id, ordre)."""
    with create_engine(url).connect() as c:
        return c.execute(text("select nom, id, ordre from dossiers_documents where copropriete_id = :c "
                              "and parent_id is null order by ordre, id"), {"c": copro_id}).fetchall()


def _dossier_doc(url, doc_id):
    with create_engine(url).connect() as c:
        return c.execute(text("select d.dossier_id, dd.nom, dd.parent_id from documents d "
                              "left join dossiers_documents dd on dd.id = d.dossier_id "
                              "where d.id = :i"), {"i": doc_id}).one()


def test_creation_rang_devis_facture_contrat_dans_les_bons_dossiers(client, db, copro_a, token_a):
    attendus = {"devis": "Devis", "facture": "Factures", "contrat": "Contrats", "assurance": "Contrats"}
    for categorie, dossier in attendus.items():
        doc = _upload(client, token_a, categorie=categorie, libelle=f"Doc {categorie}")
        assert doc["dossier_id"] == _dossier(db, copro_a, dossier).id, categorie
    noms = [d["nom"] for d in _arbre(client, token_a)["dossiers"]]
    assert noms == DOSSIERS and ANCIEN not in noms


def test_facture_liee_a_un_contrat_va_dans_factures(client, db, copro_a, token_a):
    """Une facture rattachée à un contrat (Mouvement.contrat_id + document_id) reste dans Factures."""
    contrat = Contrat(copropriete_id=copro_a.id, libelle="Assurance immeuble", type="assurance")
    exercice = Exercice(copropriete_id=copro_a.id, annee=2026)
    db.add_all([contrat, exercice])
    db.commit()
    doc = _upload(client, token_a, categorie="facture", libelle="Facture assurance 2026")
    db.add(Mouvement(copropriete_id=copro_a.id, exercice_id=exercice.id, date=date(2026, 3, 1),
                     libelle="Prime d'assurance", type="depense", categorie="assurance", montant=1200,
                     contrat_id=contrat.id, document_id=doc["id"]))
    db.commit()
    db.expire_all()
    assert db.get(Document, doc["id"]).dossier_id == _dossier(db, copro_a, "Factures").id
    assert db.get(Document, doc["id"]).dossier_id != _dossier(db, copro_a, "Contrats").id


def test_migration_scinde_et_respecte_deplacements_manuels_et_sous_dossiers(tmp_path):
    url = f"sqlite:///{tmp_path / 'm154.db'}"
    cfg = demarrage.config_alembic(url)
    command.upgrade(cfg, REVISION_AVANT)
    _inserer(url, "insert into coproprietes (id, nom) values (1, 'Résidence A')", {})
    for i, nom in enumerate(("Assemblées", "Comptabilité", "Contrats", "Devis et factures",
                             "Diagnostics", "Règlement de copropriété", "Travaux", "Divers"), 1):
        _inserer(url, "insert into dossiers_documents (id, copropriete_id, nom, parent_id, ordre) "
                      "values (:i, 1, :n, null, :i)", {"i": i, "n": nom})
    _inserer(url, "insert into dossiers_documents (id, copropriete_id, nom, parent_id, ordre) "
                  "values (20, 1, 'Ravalement 2026', 4, 1)", {})        # sous-dossier de l'utilisateur
    _inserer(url, "insert into dossiers_documents (id, copropriete_id, nom, parent_id, ordre) "
                  "values (21, 1, 'Mon dossier', null, 9)", {})         # dossier perso à la racine
    docs = {1: ("devis", 4), 2: ("facture", 4), 3: ("facture", 3), 4: ("contrat", 3),
            5: ("assurance", 3), 6: ("facture", 7), 7: ("devis", 20), 8: ("facture", 20),
            9: ("pv", 4), 10: ("autre", 21)}
    for ident, (cat, dossier) in docs.items():
        _inserer(url, "insert into documents (id, copropriete_id, categorie, libelle, fichier, date_ajout, "
                      "emplacement, dossier_id) values (:i, 1, :cat, :l, '', '2026-01-01', '', :d)",
                 {"i": ident, "cat": cat, "l": f"doc {ident}", "d": dossier})

    command.upgrade(cfg, "head")
    racines = _dossiers(url, 1)
    assert [r[0] for r in racines] == DOSSIERS + ["Mon dossier"]
    ids = {nom: ident for nom, ident, ordre in racines}
    assert ids["Devis"] not in (1, 2, 3, 4, 5, 6, 7, 8, 20, 21)      # nouveau dossier
    assert ids["Factures"] == 4                                       # « Devis et factures » renommé
    assert {nom: ordre for nom, ident, ordre in racines}["Devis"] == 4
    assert {nom: ordre for nom, ident, ordre in racines}["Factures"] == 5
    assert {nom: ordre for nom, ident, ordre in racines}["Mon dossier"] == 10
    attendus = {1: "Devis", 2: "Factures", 3: "Factures", 4: "Contrats", 5: "Contrats",
                6: "Travaux", 7: "Ravalement 2026", 8: "Ravalement 2026", 9: "Factures",
                10: "Mon dossier"}
    for doc_id, nom in attendus.items():
        dossier_id, nom_dossier, parent_id = _dossier_doc(url, doc_id)
        assert nom_dossier == nom, (doc_id, nom_dossier, nom)
    assert _dossier_doc(url, 7)[0] == 20 and _dossier_doc(url, 7)[1] == "Ravalement 2026"
    assert _dossier_doc(url, 8)[0] == 20
    with create_engine(url).connect() as c:
        sous = c.execute(text("select parent_id, nom from dossiers_documents where id = 20")).one()
        assert sous == (4, "Ravalement 2026")                         # sous-dossier conservé sous Factures
        cats = dict(c.execute(text("select id, categorie from documents")).fetchall())
        assert cats[1] == "devis" and cats[3] == "facture"            # catégories intactes

    command.downgrade(cfg, REVISION_AVANT)
    racines = _dossiers(url, 1)
    assert [r[0] for r in racines] == list(("Assemblées", "Comptabilité", "Contrats", ANCIEN,
                                            "Diagnostics", "Règlement de copropriété", "Travaux",
                                            "Divers", "Mon dossier"))
    assert _dossier_doc(url, 1)[1] == ANCIEN and _dossier_doc(url, 2)[1] == ANCIEN
    with create_engine(url).connect() as c:
        assert c.execute(text("select parent_id from dossiers_documents where id = 20")).scalar() == 4

    command.upgrade(cfg, "head")
    assert _dossier_doc(url, 1)[1] == "Devis" and _dossier_doc(url, 2)[1] == "Factures"
    assert _dossier_doc(url, 3)[1] == "Factures" and _dossier_doc(url, 4)[1] == "Contrats"


def test_migration_isolee_entre_coproprietes(tmp_path):
    url = f"sqlite:///{tmp_path / 'm154b.db'}"
    cfg = demarrage.config_alembic(url)
    command.upgrade(cfg, REVISION_AVANT)
    _inserer(url, "insert into coproprietes (id, nom) values (1, 'A'), (2, 'B')", {})
    for copro_id, base_id in ((1, 1), (2, 11)):
        for i, nom in enumerate(("Assemblées", "Comptabilité", "Contrats", "Devis et factures",
                                 "Diagnostics", "Règlement de copropriété", "Travaux", "Divers"), 1):
            _inserer(url, "insert into dossiers_documents (id, copropriete_id, nom, parent_id, ordre) "
                          "values (:i, :c, :n, null, :o)",
                     {"i": base_id + i - 1, "c": copro_id, "n": nom, "o": i})
    for doc_id, copro_id, cat, dossier in ((1, 1, "devis", 4), (2, 2, "facture", 13)):
        _inserer(url, "insert into documents (id, copropriete_id, categorie, libelle, fichier, date_ajout, "
                      "emplacement, dossier_id) values (:i, :c, :cat, 'doc', '', '2026-01-01', '', :d)",
                 {"i": doc_id, "c": copro_id, "cat": cat, "d": dossier})
    command.upgrade(cfg, "head")
    assert _dossier_doc(url, 1)[1] == "Devis"
    assert _dossier_doc(url, 2)[1] == "Factures"
    ids_a = {nom: ident for nom, ident, ordre in _dossiers(url, 1)}
    ids_b = {nom: ident for nom, ident, ordre in _dossiers(url, 2)}
    assert ids_a["Devis"] != ids_b["Devis"] and ids_a["Factures"] == 4
    assert ids_b["Factures"] == 14 and len(ids_b) == 9             # B : son propre dossier renommé


def test_restauration_sauvegarde_avec_ancien_dossier_devis_et_factures(client, db, copro_a, copro_b,
                                                                       syndic_a, syndic_b,
                                                                       token_a, token_b):
    """Sauvegarde d'après la tâche 138 (dossier unique « Devis et factures ») : la restauration
    recrée « Devis » et « Factures » et reclasse devis et factures restés à la racine."""
    _upload(client, token_a, categorie="contrat", libelle="Contrat EDF")
    _upload(client, token_a, categorie="devis", libelle="Devis ravalement")
    _upload(client, token_a, categorie="facture", libelle="Facture EDF")
    contenu = _export(client, token_a)

    def ancienne(donnees):
        devis = next(d for d in donnees["dossiers_documents"] if d["nom"] == "Devis")
        factures = next(d for d in donnees["dossiers_documents"] if d["nom"] == "Factures")
        for doc in donnees["documents"]:
            if doc.get("dossier_id") == devis["id"]:
                doc["dossier_id"] = factures["id"]
        donnees["dossiers_documents"] = [d for d in donnees["dossiers_documents"] if d["id"] != devis["id"]]
        factures["nom"] = ANCIEN

    r = _import(client, token_b, _reecrire(contenu, ancienne))
    assert r.status_code == 200, r.text
    tok = client.post(f"/api/auth/switch-copro/{r.json()['copropriete_id']}",
                      headers=auth(token_b)).json()["access_token"]
    arbre = _arbre(client, tok)
    par_nom = {d["nom"]: d for d in arbre["dossiers"]}
    assert [d["nom"] for d in arbre["dossiers"]] == DOSSIERS and ANCIEN not in par_nom
    docs = {d["libelle"]: d for d in client.get("/api/documents", headers=auth(tok)).json()}
    assert docs["Devis ravalement"]["dossier_id"] == par_nom["Devis"]["id"]
    assert docs["Facture EDF"]["dossier_id"] == par_nom["Factures"]["id"]
    assert docs["Contrat EDF"]["dossier_id"] == par_nom["Contrats"]["id"]
