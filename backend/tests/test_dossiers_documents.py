"""Dossiers de rangement des Documents (tâche 138) : migration, dossiers par défaut, routes,
isolation entre copropriétés, documents créés automatiquement, sauvegarde ancienne et nouvelle.
"""
import io
import json

import pyzipper
from alembic import command
from sqlalchemy import create_engine, inspect, text

from app import demarrage
from app.core.security import create_access_token
from app.models.document import Document
from app.models.dossier import DossierDocument
from app.routes import documents as route_documents
from tests.conftest import _make_membre, auth
from tests.test_sauvegarde import MDP, _export, _import

DOSSIERS = ["Assemblées", "Comptabilité", "Contrats", "Devis et factures", "Diagnostics",
            "Règlement de copropriété", "Travaux", "Divers"]
PDF = b"%PDF-1.4 contenu de test"


def _dossier(db, copro, nom):
    return (db.query(DossierDocument)
            .filter(DossierDocument.copropriete_id == copro.id, DossierDocument.nom == nom,
                    DossierDocument.parent_id.is_(None)).one())


def _arbre(client, token):
    r = client.get("/api/dossiers", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _upload(client, token, categorie="autre", libelle="Document", dossier_id=None, nom="doc.pdf"):
    data = {"categorie": categorie, "libelle": libelle}
    if dossier_id is not None:
        data["dossier_id"] = str(dossier_id)
    r = client.post("/api/documents", data=data, files={"fichier": (nom, PDF, "application/pdf")},
                    headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


def _creer_dossier(client, token, nom, parent_id=None):
    corps = {"nom": nom}
    if parent_id is not None:
        corps["parent_id"] = parent_id
    r = client.post("/api/dossiers", json=corps, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- migration
def test_migration_cree_les_dossiers_et_range_par_categorie(tmp_path):
    """Migration b3c7e2f1a9d4 : 8 dossiers par défaut par copropriété, rangement par catégorie,
    catégorie conservée, downgrade puis ré-upgrade."""
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = demarrage.config_alembic(url)
    command.upgrade(cfg, "a135b7c2d9e4")
    documents = [("pv", "Assemblées"), ("convocation", "Assemblées"), ("facture", "Devis et factures"),
                 ("devis", "Devis et factures"), ("contrat", "Contrats"), ("assurance", "Contrats"),
                 ("diagnostic", "Diagnostics"), ("autre", "Divers"), ("categorie_inconnue", "Divers")]
    moteur = create_engine(url)
    with moteur.begin() as c:
        c.execute(text("insert into coproprietes (id, nom) values (1, 'R')"))
        for i, (categorie, _) in enumerate(documents, 1):
            c.execute(text("insert into documents (id, copropriete_id, categorie, libelle, fichier, "
                           "date_ajout, emplacement) values (:i, 1, :c, :l, '', '2026-01-01', '')"),
                      {"i": i, "c": categorie, "l": f"doc {i}"})
    command.upgrade(cfg, "head")
    moteur = create_engine(url)
    with moteur.connect() as c:
        lignes = c.execute(text("select nom, parent_id, ordre from dossiers_documents "
                                "where copropriete_id = 1 order by ordre")).fetchall()
        assert [l[0] for l in lignes] == DOSSIERS
        assert all(l[1] is None for l in lignes) and [l[2] for l in lignes] == list(range(1, 9))
        ids = {nom: ident for ident, nom in c.execute(text("select id, nom from dossiers_documents")).fetchall()}
        for i, (categorie, dossier) in enumerate(documents, 1):
            cat, dossier_id = c.execute(text("select categorie, dossier_id from documents where id = :i"),
                                        {"i": i}).one()
            assert cat == categorie                          # la catégorie est conservée
            assert dossier_id == ids[dossier], (categorie, dossier)
    command.downgrade(cfg, "a135b7c2d9e4")
    moteur = create_engine(url)
    assert "dossiers_documents" not in inspect(moteur).get_table_names()
    assert "dossier_id" not in [c["name"] for c in inspect(moteur).get_columns("documents")]
    command.upgrade(cfg, "head")
    assert "dossiers_documents" in inspect(create_engine(url)).get_table_names()


# ---------------------------------------------------------------- dossiers par défaut
def test_dossiers_par_defaut_a_la_creation_d_une_copropriete(client, db, copro_a, token_a):
    r = client.post("/api/auth/coproprietes", json={"nom": "Résidence Les Ormes"}, headers=auth(token_a))
    assert r.status_code == 200, r.text
    tok = r.json()["access_token"]
    arbre = _arbre(client, tok)
    assert [d["nom"] for d in arbre["dossiers"]] == DOSSIERS
    assert all(d["parent_id"] is None for d in arbre["dossiers"])
    assert arbre["total"] == 0 and arbre["sans_dossier"] == 0


def test_documents_crees_automatiquement_dans_le_bon_dossier(client, db, copro_a, token_a):
    """Téléversement par catégorie ET pièce jointe de message (création automatique) : bon dossier."""
    attendus = {"pv": "Assemblées", "convocation": "Assemblées", "facture": "Devis et factures",
                "devis": "Devis et factures", "contrat": "Contrats", "assurance": "Contrats",
                "diagnostic": "Diagnostics", "autre": "Divers", "inconnue": "Divers"}
    for categorie, dossier in attendus.items():
        doc = _upload(client, token_a, categorie=categorie, libelle=f"Doc {categorie}")
        assert doc["dossier_id"] == _dossier(db, copro_a, dossier).id, categorie
        assert doc["categorie"] == ("autre" if categorie == "inconnue" else categorie)
    # Pièce jointe d'un message (tâche 135) : ajouter_document_depuis_contenu, sans dossier explicite.
    piece = route_documents.ajouter_document_depuis_contenu(db, copro_a, "attestation.pdf", PDF)
    db.expire_all()
    assert db.get(Document, piece.id).dossier_id == _dossier(db, copro_a, "Divers").id
    assert db.query(DossierDocument).filter(DossierDocument.copropriete_id == copro_a.id).count() == 8


# ---------------------------------------------------------------- arbre et comptes
def test_arbre_compte_les_documents_par_dossier(client, db, copro_a, token_a):
    _upload(client, token_a, categorie="autre", libelle="Facture 1")       # crée les 8 dossiers
    travaux = _creer_dossier(client, token_a, "Travaux 2026")
    chantier = _creer_dossier(client, token_a, "Chantier", parent_id=travaux["id"])
    d1 = _upload(client, token_a, categorie="autre", libelle="Devis peinture", dossier_id=chantier["id"])
    d2 = _upload(client, token_a, categorie="autre", libelle="Photo façade", dossier_id=chantier["id"])
    autre = _upload(client, token_a, categorie="autre", libelle="Note")
    r = client.post("/api/documents/deplacer", json={"document_ids": [autre["id"]], "dossier_id": None},
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    arbre = _arbre(client, token_a)
    par_nom = {d["nom"]: d for d in arbre["dossiers"]}
    assert par_nom["Chantier"]["parent_id"] == travaux["id"]
    assert par_nom["Chantier"]["nb_documents"] == 2
    assert par_nom["Travaux 2026"]["nb_documents"] == 0
    assert par_nom["Divers"]["nb_documents"] == 1                         # « Facture 1 »
    assert arbre["sans_dossier"] == 1 and arbre["total"] == 4
    dans_chantier = client.get(f"/api/documents?dossier_id={chantier['id']}", headers=auth(token_a)).json()
    assert {d["id"] for d in dans_chantier} == {d1["id"], d2["id"]}
    assert all(d["dossier_id"] == chantier["id"] for d in dans_chantier)
    sans = client.get("/api/documents?sans_dossier=true", headers=auth(token_a)).json()
    assert [d["id"] for d in sans] == [autre["id"]]
    assert client.get(f"/api/documents?dossier_id={par_nom['Divers']['id']}",
                      headers=auth(token_a)).json()[0]["dossier_id"] == par_nom["Divers"]["id"]


# ---------------------------------------------------------------- création / renommage / déplacement / cycles
def test_creer_renommer_deplacer_dossier_et_cycles(client, db, copro_a, token_a):
    a = _creer_dossier(client, token_a, "Travaux")
    b = _creer_dossier(client, token_a, "Ravalement", parent_id=a["id"])
    c = _creer_dossier(client, token_a, "Phase 1", parent_id=b["id"])
    # Renommage
    r = client.patch(f"/api/dossiers/{b['id']}", json={"nom": "Ravalement façade"}, headers=auth(token_a))
    assert r.status_code == 200 and r.json()["nom"] == "Ravalement façade", r.text
    assert client.patch(f"/api/dossiers/{b['id']}", json={"nom": "   "}, headers=auth(token_a)).status_code == 422
    # Déplacement valide : c remonte à la racine
    r = client.patch(f"/api/dossiers/{c['id']}", json={"parent_id": None}, headers=auth(token_a))
    assert r.status_code == 200 and r.json()["parent_id"] is None, r.text
    # Cycles interdits : sous lui-même, sous un descendant
    r = client.patch(f"/api/dossiers/{a['id']}", json={"parent_id": a["id"]}, headers=auth(token_a))
    assert r.status_code == 422 and r.json()["detail"] == (
        "Un dossier ne peut pas être déplacé dans lui-même ou dans l'un de ses sous-dossiers.")
    r = client.patch(f"/api/dossiers/{a['id']}", json={"parent_id": b["id"]}, headers=auth(token_a))
    assert r.status_code == 422 and r.json()["detail"] == (
        "Un dossier ne peut pas être déplacé dans lui-même ou dans l'un de ses sous-dossiers.")
    db.expire_all()
    assert db.get(DossierDocument, a["id"]).parent_id is None              # rien n'a bougé
    # Un sous-dossier déplacé sous un autre dossier (hors de son propre sous-arbre) : accepté
    r = client.patch(f"/api/dossiers/{c['id']}", json={"parent_id": a["id"]}, headers=auth(token_a))
    assert r.status_code == 200 and r.json()["parent_id"] == a["id"], r.text


# ---------------------------------------------------------------- suppression
def test_supprimer_dossier_non_vide_refuse_puis_options(client, db, copro_a, token_a):
    _upload(client, token_a, categorie="autre", libelle="Note")          # crée les 8 dossiers par défaut
    parent = _creer_dossier(client, token_a, "Travaux")
    enfant = _creer_dossier(client, token_a, "Chantier", parent_id=parent["id"])
    doc = _upload(client, token_a, categorie="autre", libelle="Devis", dossier_id=enfant["id"])
    # Non vide sans option : 422, message clair
    r = client.delete(f"/api/dossiers/{enfant['id']}", headers=auth(token_a))
    assert r.status_code == 422
    assert r.json()["detail"] == ("Le dossier « Chantier » n'est pas vide (1 document(s), 0 sous-dossier(s)) : "
                                  "déplacez son contenu ou supprimez-le avec l'option de déplacement "
                                  "(vers le dossier parent ou vers Divers).")
    # Option vers le parent : le document remonte dans « Travaux »
    r = client.delete(f"/api/dossiers/{enfant['id']}?deplacer_vers=parent", headers=auth(token_a))
    assert r.status_code == 200 and r.json()["documents_deplaces"] == 1, r.text
    db.expire_all()
    assert db.get(Document, doc["id"]).dossier_id == parent["id"]
    assert db.get(DossierDocument, enfant["id"]) is None
    # Dossier à la racine : option « parent » refusée, « divers » acceptée
    r = client.delete(f"/api/dossiers/{parent['id']}?deplacer_vers=parent", headers=auth(token_a))
    assert r.status_code == 422 and "racine" in r.json()["detail"]
    divers = _dossier(db, copro_a, "Divers")
    sous = _creer_dossier(client, token_a, "Sous-dossier", parent_id=parent["id"])
    r = client.delete(f"/api/dossiers/{parent['id']}?deplacer_vers=divers", headers=auth(token_a))
    assert r.status_code == 200 and r.json()["documents_deplaces"] == 1, r.text
    db.expire_all()
    assert db.get(Document, doc["id"]).dossier_id == divers.id
    assert db.get(DossierDocument, sous["id"]).parent_id == divers.id      # sous-dossier aussi déplacé
    # Le dossier Divers ne peut pas déplacer son contenu vers lui-même
    r = client.delete(f"/api/dossiers/{divers.id}?deplacer_vers=divers", headers=auth(token_a))
    assert r.status_code == 422 and "lui-même" in r.json()["detail"]
    # Dossier vide : supprimé directement
    vide = _creer_dossier(client, token_a, "Vide")
    r = client.delete(f"/api/dossiers/{vide['id']}", headers=auth(token_a))
    assert r.status_code == 200 and r.json()["documents_deplaces"] == 0


# ---------------------------------------------------------------- déplacement de documents
def test_deplacer_un_ou_plusieurs_documents(client, db, copro_a, token_a):
    d1 = _upload(client, token_a, categorie="autre", libelle="Doc 1")
    d2 = _upload(client, token_a, categorie="autre", libelle="Doc 2")
    cible = _creer_dossier(client, token_a, "Rangement")
    r = client.post("/api/documents/deplacer", json={"document_ids": [d1["id"], d2["id"]], "dossier_id": cible["id"]},
                    headers=auth(token_a))
    assert r.status_code == 200 and r.json()["deplaces"] == 2, r.text
    db.expire_all()
    assert db.get(Document, d1["id"]).dossier_id == cible["id"]
    assert db.get(Document, d2["id"]).dossier_id == cible["id"]
    r = client.post("/api/documents/deplacer", json={"document_ids": [d1["id"]], "dossier_id": None},
                    headers=auth(token_a))
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Document, d1["id"]).dossier_id is None
    assert client.post("/api/documents/deplacer", json={"document_ids": [d1["id"]], "dossier_id": 999999},
                       headers=auth(token_a)).status_code == 404


# ---------------------------------------------------------------- isolation entre copropriétés
def test_isolation_entre_coproprietes(client, db, copro_a, copro_b, token_a, token_b):
    dossier_a = _creer_dossier(client, token_a, "Confidentiel")
    doc_a = _upload(client, token_a, categorie="autre", libelle="Secret", dossier_id=dossier_a["id"])
    assert _arbre(client, token_b)["dossiers"] == []                        # B ne voit pas les dossiers de A
    # Créer sous un dossier d'une autre copropriété
    r = client.post("/api/dossiers", json={"nom": "Intrus", "parent_id": dossier_a["id"]}, headers=auth(token_b))
    assert r.status_code == 404 and r.json()["detail"] == "Dossier introuvable"
    # Renommer / déplacer / supprimer un dossier d'une autre copropriété
    r = client.patch(f"/api/dossiers/{dossier_a['id']}", json={"nom": "Piraté"}, headers=auth(token_b))
    assert r.status_code == 404 and r.json()["detail"] == "Dossier introuvable"
    r = client.delete(f"/api/dossiers/{dossier_a['id']}", headers=auth(token_b))
    assert r.status_code == 404 and r.json()["detail"] == "Dossier introuvable"
    # Téléverser dans un dossier d'une autre copropriété
    r = client.post("/api/documents", data={"categorie": "autre", "libelle": "X", "dossier_id": str(dossier_a["id"])},
                    files={"fichier": ("x.pdf", PDF, "application/pdf")}, headers=auth(token_b))
    assert r.status_code == 404 and r.json()["detail"] == "Dossier introuvable"
    # Déplacer un document d'une autre copropriété
    dossier_b = _creer_dossier(client, token_b, "B")
    r = client.post("/api/documents/deplacer", json={"document_ids": [doc_a["id"]], "dossier_id": dossier_b["id"]},
                    headers=auth(token_b))
    assert r.status_code == 404 and r.json()["detail"] == "Document introuvable"
    # Lire les documents d'un dossier d'une autre copropriété
    r = client.get(f"/api/documents?dossier_id={dossier_a['id']}", headers=auth(token_b))
    assert r.status_code == 404 and r.json()["detail"] == "Dossier introuvable"
    db.expire_all()
    assert db.get(Document, doc_a["id"]).dossier_id == dossier_a["id"]
    assert db.get(DossierDocument, dossier_a["id"]).nom == "Confidentiel"


def test_membre_lit_les_dossiers_mais_n_ecrit_pas(client, db, copro_a, token_a):
    _upload(client, token_a, categorie="autre", libelle="Note")          # crée les 8 dossiers par défaut
    dossier = _creer_dossier(client, token_a, "Travaux")
    _upload(client, token_a, categorie="autre", libelle="Devis", dossier_id=dossier["id"])
    membre = _make_membre(db, "membre@test.fr", copro_a)
    tok = create_access_token(membre.id, copro_a.id)
    arbre = _arbre(client, tok)
    assert {d["nom"] for d in arbre["dossiers"]} >= {"Travaux", "Divers"}
    assert arbre["total"] >= 1
    assert client.post("/api/dossiers", json={"nom": "X"}, headers=auth(tok)).status_code == 403
    assert client.patch(f"/api/dossiers/{dossier['id']}", json={"nom": "Y"}, headers=auth(tok)).status_code == 403
    assert client.delete(f"/api/dossiers/{dossier['id']}", headers=auth(tok)).status_code == 403
    assert client.post("/api/documents/deplacer", json={"document_ids": [1], "dossier_id": None},
                       headers=auth(tok)).status_code == 403


# ---------------------------------------------------------------- sauvegarde / restauration
def _reecrire(contenu, modifier):
    entree = pyzipper.AESZipFile(io.BytesIO(contenu))
    entree.setpassword(MDP.encode())
    sortie = io.BytesIO()
    with pyzipper.AESZipFile(sortie, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as z:
        z.setpassword(MDP.encode())
        for nom in entree.namelist():
            brut = entree.read(nom)
            if nom == "donnees.json":
                donnees = json.loads(brut)
                modifier(donnees)
                brut = json.dumps(donnees).encode()
            z.writestr(nom, brut)
    return sortie.getvalue()


def _switcher(client, token, copro_id):
    return client.post(f"/api/auth/switch-copro/{copro_id}", headers=auth(token)).json()["access_token"]


def test_sauvegarde_ancienne_sans_dossiers_restauree(client, db, copro_a, copro_b, syndic_a, syndic_b,
                                                      token_a, token_b):
    """Une sauvegarde d'avant les dossiers (pas de table dossiers_documents, pas de dossier_id) :
    restauration OK, dossiers par défaut créés et documents rangés par catégorie."""
    _upload(client, token_a, categorie="pv", libelle="PV AG 2025")
    _upload(client, token_a, categorie="facture", libelle="Facture EDF")
    contenu = _export(client, token_a)

    def ancienne(donnees):
        assert "dossiers_documents" in donnees                      # l'export neuf les contient
        donnees.pop("dossiers_documents")
        for d in donnees["documents"]:
            d.pop("dossier_id", None)
    r = _import(client, token_b, _reecrire(contenu, ancienne))
    assert r.status_code == 200, r.text
    nid = r.json()["copropriete_id"]
    tok = _switcher(client, token_b, nid)
    arbre = _arbre(client, tok)
    assert [d["nom"] for d in arbre["dossiers"]] == DOSSIERS
    par_nom = {d["nom"]: d for d in arbre["dossiers"]}
    assert par_nom["Assemblées"]["nb_documents"] == 1
    assert par_nom["Devis et factures"]["nb_documents"] == 1
    assert arbre["sans_dossier"] == 0 and arbre["total"] == 2
    docs = {d["libelle"]: d for d in client.get("/api/documents", headers=auth(tok)).json()}
    assert docs["PV AG 2025"]["dossier_id"] == par_nom["Assemblées"]["id"]
    assert docs["Facture EDF"]["dossier_id"] == par_nom["Devis et factures"]["id"]
    assert any("dossiers_documents" in a for a in r.json().get("avertissements", [])) is False


def test_sauvegarde_nouvelle_garde_les_dossiers(client, db, copro_a, copro_b, syndic_a, syndic_b,
                                                 token_a, token_b):
    _upload(client, token_a, categorie="autre", libelle="Note")          # crée les 8 dossiers
    travaux = _creer_dossier(client, token_a, "Travaux 2026")
    chantier = _creer_dossier(client, token_a, "Chantier", parent_id=travaux["id"])
    doc = _upload(client, token_a, categorie="autre", libelle="Devis peinture", dossier_id=chantier["id"])
    contenu = _export(client, token_a)
    r = _import(client, token_b, contenu)
    assert r.status_code == 200, r.text
    tok = _switcher(client, token_b, r.json()["copropriete_id"])
    arbre = _arbre(client, tok)
    par_nom = {d["nom"]: d for d in arbre["dossiers"]}
    assert set(par_nom) == set(DOSSIERS) | {"Travaux 2026", "Chantier"}
    assert par_nom["Chantier"]["parent_id"] == par_nom["Travaux 2026"]["id"]
    assert par_nom["Chantier"]["nb_documents"] == 1
    docs = {d["libelle"]: d for d in client.get("/api/documents", headers=auth(tok)).json()}
    assert docs["Devis peinture"]["dossier_id"] == par_nom["Chantier"]["id"]
    assert docs["Devis peinture"]["id"] != doc["id"]                     # identifiants renumérotés
