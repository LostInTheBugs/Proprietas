"""Journal des envois d'échéanciers (tâche 150).

Une ligne par destinataire et par envoi : date, destinataire, exercice. Les copropriétaires en voie
postale y figurent aussi (voie « postale », statut « postale » : rien ne part par e-mail, leur page
est dans le PDF groupé à imprimer).
"""
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, text

from app.core.database import Base


class EcheancierEnvoi(Base):
    __tablename__ = "echeanciers_envoyes"
    id = Column(Integer, primary_key=True)
    copropriete_id = Column(Integer, ForeignKey("coproprietes.id"), nullable=False)
    exercice_id = Column(Integer, ForeignKey("exercices.id"), nullable=True)
    exercice = Column(Integer, nullable=False)
    envoye_le = Column(DateTime, default=datetime.now)
    personne_id = Column(Integer, nullable=True)
    nom = Column(String, nullable=False, default="", server_default="")
    destinataire = Column(String, nullable=False, default="", server_default="")
    voie = Column(String, nullable=False, default="email", server_default="email")   # email | postale
    statut = Column(String, nullable=False, default="envoye", server_default="envoye")  # envoye | erreur | postale
    message = Column(String, nullable=False, default="", server_default="")
    avec_situation = Column(Boolean, nullable=False, default=False, server_default=text("false"))
