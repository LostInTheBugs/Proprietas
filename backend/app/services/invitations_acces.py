"""Invitation d'accès à la plateforme (demande de Fred, 08/12/2026).

Le syndic crée un compte sans mot de passe et invite la personne par e-mail ou par courrier (PDF avec QR code). Le
lien personnel ouvre la page /activation/<jeton>, où l'invité choisit son mot de passe.

- Jeton : 16 octets aléatoires (secrets.token_urlsafe, 128 bits), stocké haché (SHA-256) ; valable `DUREE` (30 jours, le
  délai d'un courrier) ; une seule activation : le premier lien utilisé marque tous les liens du compte.
- On n'invite pas un compte qui s'est déjà connecté (409) : il a déjà son mot de passe.
- Compte créé sans mot de passe : hash inutilisable (`HASH_INACTIF`), la connexion est refusée jusqu'à l'activation.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core import audit
from app.core.security import hash_password
from app.models.invitation_acces import InvitationAcces
from app.models.user import User
from app.services import emailer

DUREE = timedelta(days=30)
HASH_INACTIF = "!compte-a-activer"          # jamais un hash bcrypt valide : verify_password répond False
MOT_DE_PASSE_MIN = 8


def _hash(jeton: str) -> str:
    return hashlib.sha256(jeton.encode("utf-8")).hexdigest()


def exiger_invitable(user: User) -> None:
    if user.last_login_at is not None:
        raise HTTPException(409, f"{user.prenom or user.nom} s'est déjà connecté(e) : son accès est actif. En cas "
                                 "d'oubli, donnez-lui un nouveau mot de passe depuis sa fiche.")


def creer(db: Session, user: User, canal: str, par: User | None = None) -> tuple[str, InvitationAcces]:
    """Nouveau lien d'activation ; renvoie le jeton en clair (à mettre dans l'e-mail ou le courrier, jamais stocké)."""
    exiger_invitable(user)
    jeton = secrets.token_urlsafe(16)            # 128 bits : assez court pour être tapé depuis le courrier
    maintenant = datetime.now().replace(microsecond=0)
    inv = InvitationAcces(user_id=user.id, jeton_hash=_hash(jeton), canal=canal, cree_le=maintenant,
                          expire_le=maintenant + DUREE, cree_par_id=par.id if par is not None else None)
    db.add(inv)
    db.flush()
    return jeton, inv


def lien(base: str, jeton: str) -> str:
    return f"{base.rstrip('/')}/activation/{jeton}"


def _date_fr(d: datetime) -> str:
    return emailer._date_fr(d.date())


def texte(copro, user: User, syndic_nom: str, url: str, base: str, expire_le: datetime) -> tuple[str, list[str]]:
    """(salutation, paragraphes) : le même texte pour l'e-mail et le courrier."""
    salut = f"Bonjour {user.prenom or user.nom},"
    paragraphes = [
        f"{syndic_nom}, syndic de la copropriété « {copro.nom} », vous a ouvert un compte sur Proprietas, "
        "l'outil de gestion de la copropriété.",
        "Vous pourrez y consulter la situation de vos lots et de vos paiements, les assemblées générales "
        "(convocations, ordre du jour, procès-verbaux) et y donner votre réponse ou votre vote, les documents de la "
        "copropriété, et mettre à jour vos coordonnées.",
        "Pour activer votre compte, ouvrez ce lien et choisissez votre mot de passe :",
        url,
        f"Votre identifiant de connexion est votre adresse e-mail : {user.email}.",
        f"Ce lien est personnel. Il ne sert qu'une fois et reste valable jusqu'au {_date_fr(expire_le)}. "
        f"Ensuite, connectez-vous à l'adresse {base}.",
        "Si vous n'attendiez pas ce message, ignorez-le : aucun compte n'est activé sans ce lien.",
    ]
    return salut, paragraphes


def envoyer_email(db: Session, copro, user: User, syndic: User, base: str, request=None) -> dict:
    jeton, inv = creer(db, user, "email", syndic)
    salut, paragraphes = texte(copro, user, syndic.nom_complet or syndic.nom, lien(base, jeton), base, inv.expire_le)
    corps = "\n\n".join([salut, *paragraphes, f"{syndic.nom_complet or syndic.nom}, syndic"])
    try:
        emailer.envoyer_email(copro, user.email, f"Votre accès à Proprietas — {copro.nom}", corps)
    except emailer.EmailError as e:
        db.rollback()
        raise HTTPException(422, str(e))
    audit.enregistrer(db, "invitation_acces_envoyee", user=syndic, copro_id=copro.id, request=request,
                      detail=f"{user.email} (e-mail, jusqu'au {inv.expire_le:%d/%m/%Y})")
    db.commit()
    return {"envoye": True, "expire_le": inv.expire_le}


def _valide(db: Session, jeton: str) -> InvitationAcces:
    inv = db.query(InvitationAcces).filter(InvitationAcces.jeton_hash == _hash(jeton or "")).first()
    if inv is None:
        raise HTTPException(404, "Lien d'activation inconnu.")
    if inv.utilise_le is not None or db.query(InvitationAcces).filter(
            InvitationAcces.user_id == inv.user_id, InvitationAcces.utilise_le.isnot(None)).first() is not None:
        raise HTTPException(410, "Ce lien a déjà servi : votre compte est activé. Connectez-vous avec votre adresse "
                                 "e-mail et votre mot de passe.")
    if inv.expire_le <= datetime.now():
        raise HTTPException(410, "Ce lien a expiré : demandez au syndic de vous envoyer une nouvelle invitation.")
    return inv


def lire(db: Session, jeton: str) -> dict:
    from app.models.copropriete import Copropriete
    inv = _valide(db, jeton)
    user = db.get(User, inv.user_id)
    copro = db.get(Copropriete, user.copropriete_id) if user.copropriete_id else None
    return {"prenom": user.prenom or "", "nom": user.nom, "email": user.email,
            "copropriete": copro.nom if copro is not None else "", "expire_le": inv.expire_le}


def activer(db: Session, jeton: str, mot_de_passe: str, request=None) -> None:
    inv = _valide(db, jeton)
    user = db.get(User, inv.user_id)
    user.password_hash = hash_password(mot_de_passe)
    user.echecs_connexion = 0
    maintenant = datetime.now()
    db.query(InvitationAcces).filter(InvitationAcces.user_id == user.id, InvitationAcces.utilise_le.is_(None)).update(
        {InvitationAcces.utilise_le: maintenant}, synchronize_session=False)
    audit.enregistrer(db, "acces_active", user=user, copro_id=user.copropriete_id, request=request,
                      detail=f"{user.email} (lien {inv.canal})")
    db.commit()
