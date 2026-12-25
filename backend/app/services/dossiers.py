"""Dossiers de rangement des Documents : dossiers par défaut et correspondance catégorie → dossier.

Les dossiers par défaut sont créés à la création d'une copropriété (routes/copro.py, routes/auth.py),
pour les copropriétés existantes par les migrations Alembic (b3c7e2f1a9d4, puis e4b7c2a9d1f6 qui scinde
« Devis et factures » en « Devis » et « Factures ») et à la restauration d'une ancienne sauvegarde
(services/sauvegarde.py). Une facture rattachée à un contrat reste une facture : elle va dans
« Factures » (la catégorie, seule, décide) ; seuls les contrats, avenants et attestations d'assurance
vont dans « Contrats ». La CATÉGORIE du document est conservée : elle continue de servir au rangement
sur le drive (core/drive.py DOSSIERS) et aux filtres de l'écran.
"""
from sqlalchemy.orm import Session

from app.models.document import Document
from app.models.dossier import DossierDocument

DOSSIERS_DEFAUT = (
    "Assemblées", "Comptabilité", "Contrats", "Devis", "Factures",
    "Diagnostics", "Règlement de copropriété", "Travaux", "Divers",
)
DOSSIER_DIVERS = "Divers"
ANCIEN_DOSSIER_DEVIS_FACTURES = "Devis et factures"

# Catégorie d'un document (routes/documents.py CATEGORIES) → dossier par défaut.
# Une catégorie inconnue (ou vide) va dans « Divers ». Même table que la migration b3c7e2f1a9d4.
CORRESPONDANCE_CATEGORIE = {
    "pv": "Assemblées",
    "convocation": "Assemblées",
    "facture": "Factures",
    "devis": "Devis",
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


def _racines(db: Session, copro_id: int) -> list[DossierDocument]:
    return (db.query(DossierDocument)
            .filter(DossierDocument.copropriete_id == copro_id, DossierDocument.parent_id.is_(None))
            .order_by(DossierDocument.ordre, DossierDocument.id).all())


def _renumeroter(racines: list[DossierDocument]) -> None:
    """Dossiers par défaut dans l'ordre de DOSSIERS_DEFAUT (1..9), dossiers de l'utilisateur après."""
    par_nom: dict[str, DossierDocument] = {}
    for d in racines:
        par_nom.setdefault(d.nom, d)
    perso = [d for d in racines if d.nom not in DOSSIERS_DEFAUT]
    for i, nom in enumerate(DOSSIERS_DEFAUT, 1):
        if nom in par_nom:
            par_nom[nom].ordre = i
    for j, d in enumerate(perso, len(DOSSIERS_DEFAUT) + 1):
        d.ordre = j


def migrer_dossiers_devis_factures(db: Session, copro_id: int) -> int:
    """Scinde l'ancien dossier par défaut « Devis et factures » en « Devis » et « Factures ».

    - « Devis et factures » est renommé « Factures » (même identifiant : ses sous-dossiers créés par
      l'utilisateur restent dessous) ; « Devis » est créé s'il manque (et « Factures » aussi s'il
      existait déjà un dossier « Factures » à l'utilisateur ou si l'ancien dossier a été supprimé).
    - Seuls les documents restés À LA RACINE d'un dossier par défaut sont déplacés : devis → « Devis »,
      facture → « Factures », facture encore à la racine de « Contrats » → « Factures ». Un document
      déplacé à la main dans un autre dossier ou dans un sous-dossier ne bouge jamais.
    - Les dossiers par défaut reprennent l'ordre de DOSSIERS_DEFAUT ; les dossiers de l'utilisateur
      passent après.

    Renvoie le nombre de documents déplacés (flush, sans commit). Une copropriété sans dossier à la
    racine n'est pas touchée : dossier_par_categorie créera les dossiers par défaut à l'usage.
    """
    db.flush()
    racines = _racines(db, copro_id)
    if not racines:
        return 0
    par_nom: dict[str, DossierDocument] = {}
    for d in racines:
        par_nom.setdefault(d.nom, d)
    ancien = par_nom.get(ANCIEN_DOSSIER_DEVIS_FACTURES)
    if ancien is not None and "Factures" not in par_nom:
        ancien.nom = "Factures"
        par_nom["Factures"] = ancien
    for nom, i in (("Devis", 4), ("Factures", 5)):
        if nom not in par_nom:
            d = DossierDocument(copropriete_id=copro_id, nom=nom, parent_id=None, ordre=i)
            db.add(d)
            db.flush()
            par_nom[nom] = d
    _renumeroter(_racines(db, copro_id))
    factures_id = par_nom["Factures"].id
    cibles_facture = {factures_id}
    if ancien is not None:
        cibles_facture.add(ancien.id)
    if "Contrats" in par_nom:
        cibles_facture.add(par_nom["Contrats"].id)
    n = 0
    for doc in db.query(Document).filter(Document.copropriete_id == copro_id,
                                         Document.dossier_id.isnot(None)).all():
        cat = (doc.categorie or "").strip()
        if cat == "devis" and ancien is not None and doc.dossier_id == ancien.id:
            doc.dossier_id = par_nom["Devis"].id
            n += 1
        elif cat == "facture" and doc.dossier_id in cibles_facture and doc.dossier_id != factures_id:
            doc.dossier_id = factures_id
            n += 1
    db.flush()
    return n
