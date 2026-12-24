from datetime import datetime

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, text
from sqlalchemy.orm import relationship

from app.core.database import Base


class PlanReglement(Base):
    """Plan de règlement d'une somme constatée en AG (« les copropriétaires s'engagent à régler… »).

    Une ligne par ENSEMBLE de lots (lot principal + annexes, comme le recouvrement) ; montant
    positif = le copropriétaire doit au syndicat, négatif = crédit du copropriétaire.
    """
    __tablename__ = "plans_reglement"

    id = Column(Integer, primary_key=True)
    copropriete_id = Column(Integer, ForeignKey("coproprietes.id"), nullable=False, index=True)
    libelle = Column(String, nullable=False)
    # Résolution d'AG qui a décidé le constat (facultative : plan créé directement depuis la page).
    resolution_id = Column(Integer, ForeignKey("resolutions.id", ondelete="SET NULL"), nullable=True)
    date_constat = Column(Date, nullable=False)      # date du constat (les versements postérieurs comptent)
    echeance = Column(Date, nullable=False)          # échéance commune (modifiable ligne par ligne)
    statut = Column(String, nullable=False, default="actif", server_default="actif")   # actif | clos
    # Réglages de rappel
    rappel_periodicite_mois = Column(Integer, nullable=False, default=0, server_default="0")   # 0, 1, 2, 3, 6
    rappel_destinataires = Column(String, nullable=False, default="tous", server_default="tous")  # tous | selection
    rappel_j30 = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    rappel_lendemain = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    cree_le = Column(DateTime, nullable=False, default=datetime.now)

    resolution = relationship("Resolution")
    lignes = relationship("PlanReglementLigne", back_populates="plan", cascade="all, delete-orphan",
                          order_by="PlanReglementLigne.id")
    rappels = relationship("PlanReglementRappel", back_populates="plan", cascade="all, delete-orphan")


class PlanReglementLigne(Base):
    """Ligne d'un plan : un ensemble de lots (lot principal) et le montant dû par son propriétaire."""
    __tablename__ = "plans_reglement_lignes"

    id = Column(Integer, primary_key=True)
    plan_id = Column(Integer, ForeignKey("plans_reglement.id", ondelete="CASCADE"), nullable=False, index=True)
    lot_id = Column(Integer, ForeignKey("lots.id"), nullable=False)            # lot principal de l'ensemble
    personne_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)  # propriétaire à la création
    montant_du = Column(Numeric(12, 2), nullable=False, default=0)             # < 0 : crédit du copropriétaire
    echeance = Column(Date, nullable=True)                                     # NULL : échéance du plan
    rappel_actif = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    # Appel d'arriérés créé depuis cette ligne (nature « arrieres ») ; NULL : ligne non encore appelée.
    appel_id = Column(Integer, ForeignKey("appels_fonds.id", ondelete="SET NULL"), nullable=True, index=True)
    # Crédit du copropriétaire (montant_du < 0) imputé sur ses provisions par un avoir hors banque.
    credit_impute = Column(Boolean, nullable=False, default=False, server_default=text("false"))

    plan = relationship("PlanReglement", back_populates="lignes")
    lot = relationship("Lot")
    personne = relationship("User")
    appel = relationship("AppelFonds")


class PlanReglementRappel(Base):
    """Journal des rappels : un envoi par ligne, par type et par jour (anti-doublon du planificateur)."""
    __tablename__ = "plans_reglement_rappels"

    id = Column(Integer, primary_key=True)
    plan_id = Column(Integer, ForeignKey("plans_reglement.id", ondelete="CASCADE"), nullable=False, index=True)
    ligne_id = Column(Integer, ForeignKey("plans_reglement_lignes.id", ondelete="CASCADE"), nullable=False, index=True)
    personne_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    email = Column(String, default="")
    type = Column(String, nullable=False, default="manuel")   # periodique | j30 | lendemain | manuel
    jour = Column(Date, nullable=False)                       # jour de l'envoi (anti-doublon)
    date_envoi = Column(DateTime, nullable=False, default=datetime.now)
    statut = Column(String, nullable=False, default="envoye")  # envoye | erreur
    reste = Column(Numeric(12, 2), default=0)                  # reste à payer au moment de l'envoi
    message = Column(Text, default="")

    plan = relationship("PlanReglement", back_populates="rappels")
    ligne = relationship("PlanReglementLigne")
    personne = relationship("User")
