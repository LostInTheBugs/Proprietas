"""Dossiers de rangement des Documents : dossiers par défaut et correspondance catégorie → dossier.

Les dossiers par défaut sont créés à la création d'une copropriété (routes/copro.py, routes/auth.py),
pour les copropriétés existantes par la migration Alembic (b3c7e2f1a9d4) et à la restauration d'une
ancienne sauvegarde (services/sauvegarde.py). La CATÉGORIE du document est conservée : elle continue
de servir au rangement sur le drive (core/drive.py DOSSIERS) et aux filtres de l'écran.
"""
from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.dossier import DossierDocument

DOSSIERS_DEFAUT = (
    "Assemblées", "Comptabilité", "Contrats", "Devis et factures",
    "Diagnostics", "Règlement de copropriété", "Travaux", "Divers",
)
DOSSIER_DIVERS = "Divers"

# Catégorie d'un document (routes/documents.py CATEGORIES) → dossier par défaut.
# Une catégorie inconnue (ou vide) va dans « Divers ». Même table que la migration b3c7e2f1a9d4.
CORRESPONDANCE_CATEGORIE = {
    "pv": "Assemblées",
    "convocation": "Assemblées",
    "facture": "Devis et factures",
    "devis": "Devis et factures",
    "contrat": "Contrats",
    "assurance": "Contrats",
    "diagnostic": "Diagnostics",
    "autre": "Divers",
}


def nom_dossier_par_categorie(categorie: str | None) -> str:
    """Nom du dossier par défaut d'une catégorie de document (inconnue → Divers)."""
    return CORRESPONDANCE_CATEGORIE.get((categorie or "").strip(), DOSSIER_DIVERS)


def _dossier_racine(db: Session, copro_id: int, nom: str) -> DossierDocument | None:
    return (db.query(DossierDocument)
            .filter(DossierDocument.copropriete_id == copro_id, DossierDocument.parent_id.is_(None),
                    DossierDocument.nom == nom).order_by(DossierDocument.id).first())


def creer_dossiers_defaut(db: Session, copro_id: int) -> dict[str, DossierDocument]:
    """Crée à la racine de la copropriété les dossiers par défaut qui manquent (flush, sans commit)."""
    existants = {d.nom: d for d in db.query(DossierDocument).filter(
        DossierDocument.copropriete_id == copro_id, DossierDocument.parent_id.is_(None)).all()}
    for i, nom in enumerate(DOSSIERS_DEFAUT, 1):
        if nom not in existants:
            dossier = DossierDocument(copropriete_id=copro_id, nom=nom, parent_id=None, ordre=i)
            db.add(dossier)
            db.flush()
            existants[nom] = dossier
    return existants


def dossier_par_categorie(db: Session, copro_id: int, categorie: str | None) -> DossierDocument | None:
    """Dossier par défaut d'une catégorie ; None si la copropriété n'a plus ce dossier (supprimé ou renommé).

    Une copropriété sans aucun dossier (créée hors API) reçoit d'abord les dossiers par défaut.
    """
    nom = nom_dossier_par_categorie(categorie)
    dossier = _dossier_racine(db, copro_id, nom)
    if dossier is None and not db.query(DossierDocument).filter(
            DossierDocument.copropriete_id == copro_id).first():
        creer_dossiers_defaut(db, copro_id)
        dossier = _dossier_racine(db, copro_id, nom)
    return dossier


def dossier_divers(db: Session, copro_id: int) -> DossierDocument:
    """Dossier « Divers » à la racine de la copropriété, créé s'il n'existe pas (flush, sans commit)."""
    dossier = _dossier_racine(db, copro_id, DOSSIER_DIVERS)
    if dossier is None:
        freres = [d.ordre or 0 for d in db.query(DossierDocument).filter(
            DossierDocument.copropriete_id == copro_id, DossierDocument.parent_id.is_(None))]
        dossier = DossierDocument(copropriete_id=copro_id, nom=DOSSIER_DIVERS, parent_id=None,
                                  ordre=(max(freres) + 1) if freres else 1)
        db.add(dossier)
        db.flush()
    return dossier


def ranger_documents_sans_dossier(db: Session, copro_id: int) -> int:
    """Crée les dossiers par défaut si besoin et range chaque document sans dossier selon sa catégorie.

    Renvoie le nombre de documents rangés (flush, sans commit).
    """
    db.flush()                       # sessions autoflush=False : les documents tout juste ajoutés
    dossiers = creer_dossiers_defaut(db, copro_id)
    n = 0
    for doc in db.query(Document).filter(Document.copropriete_id == copro_id,
                                         Document.dossier_id.is_(None)).all():
        doc.dossier_id = dossiers[nom_dossier_par_categorie(doc.categorie)].id
        n += 1
    db.flush()
    return n
