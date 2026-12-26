"""Clés d'idempotence : réponse mémorisée sous l'en-tête `Idempotency-Key` (tâche 160).

Une ligne par clé reçue, par copropriété et par portée (transfert, paiement, mouvement,
echeanciers) : la réponse JSON rendue et la date de création. La même clé rejouée dans les
24 h renvoie cette réponse sans rien créer de neuf.
"""
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, text

from app.core.database import Base


class CleIdempotence(Base):
    __tablename__ = "cles_idempotence"
    id = Column(Integer, primary_key=True)
    copropriete_id = Column(Integer, ForeignKey("coproprietes.id"), nullable=False)
    portee = Column(String, nullable=False, default="", server_default="")
    cle = Column(String, nullable=False)
    reponse = Column(Text, nullable=False, default="", server_default="")
    cree_le = Column(DateTime, nullable=False, default=datetime.now,
                     server_default=text("CURRENT_TIMESTAMP"))
    __table_args__ = (UniqueConstraint("copropriete_id", "portee", "cle", name="uq_cles_idempotence"),)
