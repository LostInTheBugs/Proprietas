"""Messages groupés du syndic aux copropriétaires (services/messages.py)."""
from typing import List, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.core.database import get_db
from app.core.deps import require_syndic
from app.models.user import User
from app.routes.copro import get_or_create_copro
from app.services import messages, pieces_jointes

router = APIRouter(prefix="/api/messages", tags=["messages"])


class MessageIn(BaseModel):
    sujet: str
    corps: str
    cible: str = "tous"                 # tous | cle | selection
    cle_id: Optional[int] = None
    ids: List[int] = []


def _texte(valeur) -> str:
    return "" if valeur is None else str(valeur)


def _entier(valeur) -> Optional[int]:
    try:
        return int(str(valeur).strip())
    except (TypeError, ValueError):
        return None


def _entiers(valeurs) -> List[int]:
    """Identifiants répétés dans un formulaire multipart (« 3 », « 3,4 »), valeurs non numériques ignorées
    (le service répond alors 422 sur la sélection ou la clé, comme avant)."""
    out: List[int] = []
    for valeur in valeurs:
        for morceau in _texte(valeur).split(","):
            n = _entier(morceau)
            if n is not None:
                out.append(n)
    return out


@router.get("")
def historique(db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    return messages.historique(db, get_or_create_copro(db, user))


@router.post("/apercu")
def apercu(data: MessageIn, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    return messages.apercu(db, get_or_create_copro(db, user), data)


@router.post("")
async def envoyer(request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Envoi d'un message ; accepte le JSON (sans pièce jointe, comme avant) ou un formulaire
    multipart avec les pièces : `fichiers` (téléversés, plusieurs) et `document_ids` (documents
    de Documents, plusieurs), `enregistrer_documents` = 1 pour les ajouter aussi à Documents."""
    copro = get_or_create_copro(db, user)
    fichiers, document_ids, enregistrer_documents = [], [], False
    type_contenu = (request.headers.get("content-type") or "").lower()
    if type_contenu.startswith(("multipart/form-data", "application/x-www-form-urlencoded")):
        form = await request.form()
        data = MessageIn(
            sujet=_texte(form.get("sujet")),
            corps=_texte(form.get("corps")),
            cible=_texte(form.get("cible")) or "tous",
            cle_id=_entier(form.get("cle_id")),
            ids=_entiers(form.getlist("ids")),
        )
        fichiers = [f for f in form.getlist("fichiers") if isinstance(f, StarletteUploadFile)]
        document_ids = _entiers(form.getlist("document_ids"))
        enregistrer_documents = _texte(form.get("enregistrer_documents")).lower() in ("1", "true", "oui", "on")
    else:
        data = MessageIn(**(await request.json()))
    # Contrôles des pièces (limites, extensions, appartenance à la copropriété) AVANT tout envoi.
    pieces = await pieces_jointes.charger(db, copro, fichiers, document_ids, enregistrer_documents)
    m = messages.envoyer(db, copro, data, user, request, pieces=pieces)
    return {"id": m.id, "nb_envoyes": m.nb_envoyes, "erreurs": m.erreurs,
            "pieces_jointes": [p.resume() for p in pieces]}
