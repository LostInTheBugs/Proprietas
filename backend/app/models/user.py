from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Integer, String, Text, text
from sqlalchemy.orm import relationship
from app.core.database import Base


class UserCopro(Base):
    """Liaison user ↔ copropriété (un user peut gérer plusieurs immeubles)."""
    __tablename__ = "user_coproprietes"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    copropriete_id = Column(Integer, ForeignKey("coproprietes.id"), nullable=False)
    principale = Column(Boolean, default=False)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    prenom = Column(String, default="")
    nom = Column(String, nullable=False)
    role = Column(String, nullable=False, default="membre", server_default="membre")  # syndic | membre
    is_demo = Column(Boolean, default=False)  # compte de démonstration (n'ouvre pas/ne ferme pas l'inscription)
    # Administrateur de l'INSTANCE (mises à jour, administrateurs) — distinct du rôle
    # syndic d'une copropriété. Géré dans Réglages → Administrateurs de l'instance.
    is_instance_admin = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    copropriete_id = Column(Integer, ForeignKey("coproprietes.id"), nullable=True)
    # Coordonnées du copropriétaire (maintenues par lui-même dans Réglages →
    # Mes informations, ou par le syndic) — l'adresse sert notamment à la mise
    # en demeure. Ces champs vivaient sur la fiche « Lots & occupants » avant
    # le passage au modèle « zéro fiche » (le compte EST la personne).
    adresse = Column(String, default="", server_default="")
    telephone = Column(String, default="", server_default="")
    # Colonne historique : ancien lien vers une fiche « Lots & occupants »
    # (le modèle est passé aux comptes : plus aucun code ne la lit/écrit).
    # Colonne historique : ancienne case « propriétaire occupant » du compte —
    # l'occupation se règle désormais lot par lot (lots.statut_occupation).
    est_occupant = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    # Double authentification (TOTP, RFC 6238) — secret CHIFFRÉ, codes de secours HACHÉS.
    totp_secret = Column(Text, default="")
    totp_enabled = Column(Boolean, default=False)
    recovery_hashes = Column(Text, default="[]")
    # Version des jetons : incrémentée par « déconnecter tous mes appareils » —
    # les JWT portent la version et sont refusés dès qu'elle ne correspond plus.
    token_version = Column(Integer, default=0)
    # Préférence d'affichage : "light" | "dark" | "system" (voir Réglages → Apparence).
    theme = Column(String, default="system")
    # Dernière connexion (alertes « nouvelle connexion »)
    last_login_at = Column(DateTime, nullable=True)
    last_login_ip = Column(String, default="")
    last_login_ua = Column(String, default="")
    # Échecs de connexion d'affilée (remis à zéro à chaque connexion réussie) et blocage du compte
    # selon la politique de ses copropriétés (services/connexions.py, Réglages → Sécurité).
    echecs_connexion = Column(Integer, nullable=False, default=0, server_default=text("0"))
    dernier_echec_at = Column(DateTime, nullable=True)
    bloque_jusqua = Column(DateTime, nullable=True)          # blocage temporaire
    bloque_definitif_le = Column(DateTime, nullable=True)    # blocage jusqu'au déblocage (syndic, administrateur)
    # Notifications officielles par voie postale (LRAR) au lieu de la voie électronique, à la
    # demande du copropriétaire (loi n° 65-557, art. 42-1 ; décret n° 67-223, art. 64-1).
    notification_postale = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    notification_postale_depuis = Column(Date, nullable=True)
    copropriete = relationship("Copropriete", back_populates="users")
    coproprietes = relationship(
        "UserCopro", backref="user", cascade="all, delete-orphan",
        foreign_keys="UserCopro.user_id",
    )

    @property
    def two_factor_enabled(self) -> bool:
        """Vue Pydantic (UserOut) : la 2FA est-elle activée pour ce compte ?"""
        return bool(self.totp_enabled)

    @property
    def jamais_connecte(self) -> bool:
        """Aucune connexion réussie : le compte peut recevoir une invitation d'accès (services/invitations_acces.py)."""
        return self.last_login_at is None

    @property
    def derniere_invitation(self):
        """Date de la dernière invitation d'accès envoyée ou imprimée (None : jamais)."""
        from sqlalchemy import func
        from sqlalchemy.orm import object_session
        from app.models.invitation_acces import InvitationAcces
        s = object_session(self)
        return None if s is None else s.query(func.max(InvitationAcces.cree_le)).filter(
            InvitationAcces.user_id == self.id).scalar()

    @property
    def bloque(self) -> str:
        """« definitif », « temporaire » (blocage en cours) ou « » (vue Pydantic UserOut)."""
        from datetime import datetime
        if self.bloque_definitif_le:
            return "definitif"
        if self.bloque_jusqua and self.bloque_jusqua > datetime.now():
            return "temporaire"
        return ""

    @property
    def nom_complet(self) -> str:
        """Prénom + nom (pour les affichages « humains »)."""
        return f"{self.prenom or ''} {self.nom or ''}".strip()
