from sqlalchemy import Column, DateTime, ForeignKey, Integer, String

from app.core.database import Base


class InvitationAcces(Base):
    """Lien personnel d'activation d'un compte (services/invitations_acces.py) : jeton haché, 30 jours, une fois."""
    __tablename__ = "invitations_acces"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    jeton_hash = Column(String(64), nullable=False, unique=True, index=True)
    canal = Column(String, nullable=False, default="email")      # email | courrier
    cree_le = Column(DateTime, nullable=False)
    expire_le = Column(DateTime, nullable=False)
    utilise_le = Column(DateTime, nullable=True)
    cree_par_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
