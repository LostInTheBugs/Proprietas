"""Idempotence des écritures : un en-tête `Idempotency-Key` par ouverture de modale.

Le client envoie une clé (UUID) dans l'en-tête `Idempotency-Key`. Le serveur garde, par
copropriété et par portée (transfert, paiement, mouvement, echeanciers), la clé et la réponse
pendant 24 h : la même clé revenue renvoie la même réponse sans créer de doublon.

Sans clé (appels API, scripts, anciens clients), rien ne change : la route s'exécute comme avant.
"""
import json
from datetime import timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import horloge
from app.models.idempotence import CleIdempotence

ENTETE = "Idempotency-Key"
DUREE_HEURES = 24


def cle_de(request) -> str:
    """Clé d'idempotence de la requête, bornée à 200 caractères ("" si absente)."""
    if request is None:
        return ""
    return (request.headers.get(ENTETE) or "").strip()[:200]


def _trouver(db: Session, copro_id: int, portee: str, cle: str):
    return (db.query(CleIdempotence)
            .filter(CleIdempotence.copropriete_id == copro_id,
                    CleIdempotence.portee == portee,
                    CleIdempotence.cle == cle).first())


def deja_repondu(db: Session, copro_id: int, request, portee: str):
    """Réponse enregistrée sous la clé de la requête (moins de 24 h), sinon None.

    Une clé expirée est effacée : la requête s'exécute de nouveau et enregistre sa réponse.
    """
    cle = cle_de(request)
    if not cle:
        return None
    ligne = _trouver(db, copro_id, portee, cle)
    if ligne is None:
        return None
    if horloge.maintenant() - ligne.cree_le >= timedelta(hours=DUREE_HEURES):
        db.delete(ligne)
        db.commit()
        return None
    return json.loads(ligne.reponse)


def memoriser(db: Session, copro_id: int, request, portee: str, reponse) -> None:
    """Enregistre la réponse sous la clé de la requête pendant 24 h (sans clé : ne fait rien)."""
    cle = cle_de(request)
    if not cle:
        return
    try:
        db.add(CleIdempotence(copropriete_id=copro_id, portee=portee, cle=cle,
                              reponse=json.dumps(reponse, ensure_ascii=False, default=str),
                              cree_le=horloge.maintenant()))
        db.commit()
    except IntegrityError:
        # Deux requêtes simultanées avec la même clé : la première a gagné, sa réponse fait foi.
        db.rollback()
