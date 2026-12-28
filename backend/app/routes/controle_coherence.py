"""Contrôle de cohérence comptable (tâche 163, lot G).

`GET /api/controle-coherence` : lecture seule (aucune écriture en base), réservée au syndic
(gestionnaire de la copropriété). Les quatre contrôles et leur calcul vivent dans
`app/services/coherence.py` ; la carte « Contrôle de cohérence » de Réglages → Serveur
(`frontend/src/components/Coherence.tsx`) affiche ce résultat.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_syndic
from app.models.copropriete import Copropriete
from app.models.user import User, UserCopro
from app.services import coherence

router = APIRouter(prefix="/api", tags=["coherence"])


def _copro_lue(db: Session, user: User) -> Copropriete | None:
    """Copropriété active du compte SANS création : un GET ne crée rien (méthodes sûres).

    Même ordre que `routes.copro.get_or_create_copro` (copro du jeton après bascule, puis
    liaison principale, puis première liaison) mais sans le repli « créer la copropriété ».
    """
    copro_id = (getattr(user, "_token_data", None) or {}).get("copro_id")
    if copro_id:
        try:
            copro = db.get(Copropriete, int(copro_id))
        except (TypeError, ValueError):
            copro = None
        if copro is not None:
            return copro
    lien = (db.query(UserCopro).filter(UserCopro.user_id == user.id)
            .order_by(UserCopro.principale.desc(), UserCopro.copropriete_id).first())
    if lien is not None:
        return db.get(Copropriete, lien.copropriete_id)
    if user.copropriete_id:
        return db.get(Copropriete, user.copropriete_id)
    return None


@router.get("/controle-coherence")
def controle_coherence(db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Contrôle de cohérence comptable de la copropriété (syndic seulement, lecture seule)."""
    copro = _copro_lue(db, user)
    if copro is None:
        return {"copropriete_id": None, "ok": True, "anomalies": 0, "controles": [],
                "exercices": [], "anomalies_exercices": [], "lettrages_orphelins": [],
                "mouvements_hors_exercice": [], "soldes_fonds_travaux_negatifs": [],
                "message": "Aucune copropriété rattachée à ce compte."}
    return coherence.controler(db, copro.id)
