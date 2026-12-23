"""Dossiers de rangement des Documents : arbre, création, renommage, déplacement, suppression.

Lecture ouverte à tous les membres de la copropriété (mêmes droits que les documents) ; écriture
réservée au syndic. Chaque dossier est vérifié par `get_owned` : une autre copropriété reçoit 404.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_syndic
from app.core.scoping import get_owned
from app.models.document import Document
from app.models.dossier import DossierDocument
from app.models.user import User
from app.routes.copro import get_or_create_copro
from app.schemas import DossierIn, DossierOut, DossierPatch, DossiersOut
from app.services import dossiers as service

router = APIRouter(prefix="/api/dossiers", tags=["dossiers"])


def _compte_par_dossier(db: Session, copro_id: int) -> dict[int, int]:
    lignes = (db.query(Document.dossier_id, func.count(Document.id))
              .filter(Document.copropriete_id == copro_id, Document.dossier_id.isnot(None))
              .group_by(Document.dossier_id).all())
    return {dossier_id: n for dossier_id, n in lignes}


def _out(dossier: DossierDocument, comptes: dict[int, int]) -> DossierOut:
    return DossierOut(id=dossier.id, nom=dossier.nom, parent_id=dossier.parent_id,
                      ordre=dossier.ordre or 0, nb_documents=comptes.get(dossier.id, 0))


def _tous(db: Session, copro) -> list[DossierDocument]:
    return (db.query(DossierDocument).filter(DossierDocument.copropriete_id == copro.id)
            .order_by(DossierDocument.ordre, DossierDocument.id).all())


def _nom_valide(nom: str | None) -> str:
    propre = (nom or "").strip()
    if not propre:
        raise HTTPException(422, "Le nom du dossier est obligatoire.")
    if len(propre) > 120:
        raise HTTPException(422, "Le nom du dossier est trop long (120 caractères au plus).")
    return propre


@router.get("", response_model=DossiersOut)
def lister_dossiers(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Arbre des dossiers (liste plate : parent_id + ordre) avec le nombre de documents de chacun."""
    copro = get_or_create_copro(db, user)
    comptes = _compte_par_dossier(db, copro.id)
    dossiers = [_out(d, comptes) for d in _tous(db, copro)]
    sans_dossier = (db.query(func.count(Document.id))
                    .filter(Document.copropriete_id == copro.id, Document.dossier_id.is_(None)).scalar() or 0)
    total = (db.query(func.count(Document.id)).filter(Document.copropriete_id == copro.id).scalar() or 0)
    return DossiersOut(dossiers=dossiers, sans_dossier=sans_dossier, total=total)


@router.post("", response_model=DossierOut)
def creer_dossier(data: DossierIn, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Crée un dossier (à la racine, ou sous `parent_id`)."""
    copro = get_or_create_copro(db, user)
    nom = _nom_valide(data.nom)
    if data.parent_id is not None:
        get_owned(db, DossierDocument, data.parent_id, copro, label="Dossier")
    if data.ordre is None:
        freres = [d.ordre or 0 for d in _tous(db, copro) if d.parent_id == data.parent_id]
        ordre = (max(freres) + 1) if freres else 1
    else:
        ordre = data.ordre
    dossier = DossierDocument(copropriete_id=copro.id, nom=nom, parent_id=data.parent_id, ordre=ordre)
    db.add(dossier)
    db.commit()
    db.refresh(dossier)
    return _out(dossier, {})


@router.patch("/{dossier_id}", response_model=DossierOut)
def modifier_dossier(dossier_id: int, data: DossierPatch, db: Session = Depends(get_db),
                     user: User = Depends(require_syndic)):
    """Renomme (nom) ou déplace (parent_id) un dossier ; les cycles sont refusés (422)."""
    copro = get_or_create_copro(db, user)
    dossier = get_owned(db, DossierDocument, dossier_id, copro, label="Dossier")
    if data.nom is not None:
        dossier.nom = _nom_valide(data.nom)
    if "parent_id" in data.model_fields_set:
        nouveau = data.parent_id
        if nouveau is not None:
            get_owned(db, DossierDocument, nouveau, copro, label="Dossier")
            # Remonter la chaîne des parents du nouveau parent : le dossier ne doit pas y figurer.
            courant = db.get(DossierDocument, nouveau)
            while courant is not None:
                if courant.id == dossier.id:
                    raise HTTPException(422, "Un dossier ne peut pas être déplacé dans lui-même "
                                             "ou dans l'un de ses sous-dossiers.")
                courant = db.get(DossierDocument, courant.parent_id) if courant.parent_id else None
        dossier.parent_id = nouveau
    if data.ordre is not None:
        dossier.ordre = data.ordre
    db.commit()
    db.refresh(dossier)
    return _out(dossier, _compte_par_dossier(db, copro.id))


@router.delete("/{dossier_id}")
def supprimer_dossier(dossier_id: int, deplacer_vers: str | None = None, db: Session = Depends(get_db),
                      user: User = Depends(require_syndic)):
    """Supprime un dossier vide ; avec `deplacer_vers` (« parent » ou « divers »), déplace d'abord
    son contenu (documents et sous-dossiers) vers le dossier parent ou vers Divers."""
    copro = get_or_create_copro(db, user)
    dossier = get_owned(db, DossierDocument, dossier_id, copro, label="Dossier")
    if deplacer_vers not in (None, "parent", "divers"):
        raise HTTPException(422, "Option de déplacement inconnue : utilisez « parent » ou « divers ».")
    docs = db.query(Document).filter(Document.copropriete_id == copro.id, Document.dossier_id == dossier.id)
    nb_docs = docs.count()
    enfants = db.query(DossierDocument).filter(DossierDocument.copropriete_id == copro.id,
                                               DossierDocument.parent_id == dossier.id)
    nb_enfants = enfants.count()
    if (nb_docs or nb_enfants) and deplacer_vers is None:
        raise HTTPException(422, f"Le dossier « {dossier.nom} » n'est pas vide ({nb_docs} document(s), "
                                 f"{nb_enfants} sous-dossier(s)) : déplacez son contenu ou supprimez-le avec "
                                 "l'option de déplacement (vers le dossier parent ou vers Divers).")
    if deplacer_vers is not None:
        if deplacer_vers == "parent":
            if dossier.parent_id is None:
                raise HTTPException(422, f"Le dossier « {dossier.nom} » est à la racine (pas de dossier parent) : "
                                         "utilisez l'option « divers » pour déplacer son contenu.")
            cible = dossier.parent_id
        else:
            if dossier.parent_id is None and dossier.nom == service.DOSSIER_DIVERS:
                raise HTTPException(422, "Le dossier « Divers » ne peut pas déplacer son contenu vers lui-même.")
            cible = service.dossier_divers(db, copro.id).id
        docs.update({Document.dossier_id: cible}, synchronize_session=False)
        enfants.update({DossierDocument.parent_id: cible}, synchronize_session=False)
    db.delete(dossier)
    db.commit()
    return {"ok": True, "documents_deplaces": nb_docs if deplacer_vers else 0,
            "sous_dossiers_deplaces": nb_enfants if deplacer_vers else 0}
