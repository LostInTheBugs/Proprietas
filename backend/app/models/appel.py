from sqlalchemy import Column, Integer, Numeric, String, ForeignKey, Boolean, Date, text
from sqlalchemy.orm import relationship
from app.core.database import Base


class AppelFonds(Base):
    __tablename__ = "appels_fonds"
    id = Column(Integer, primary_key=True)
    exercice_id = Column(Integer, ForeignKey("exercices.id"), nullable=False)
    libelle = Column(String, nullable=False)
    date_emission = Column(Date, nullable=False)
    date_echeance = Column(Date, nullable=True)
    montant_total = Column(Numeric(12, 2), default=0.0)
    inclut_fonds_travaux = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    # Montant du fonds de travaux inclus (taux appliqué au montant total)
    fonds_travaux_montant = Column(Numeric(12, 2), default=0.0)
    # Appel de régularisation des charges : exercice régularisé (décret n° 67-223, art. 6-2, 3°).
    # Ses parts peuvent être négatives (trop-perçu crédité au copropriétaire).
    regularisation_de_id = Column(Integer, ForeignKey("exercices.id", ondelete="SET NULL"), nullable=True)
    # Appel « Reprise de solde » généré par l'état de reprise qui sert de base (services/reprise.py).
    # Il n'est pas une provision de son exercice et ne se supprime pas à la main.
    reprise_etat_id = Column(Integer, ForeignKey("etats_reprise.id"), nullable=True)
    # Appel sur une seule clé de répartition (ex. travaux de l'ascenseur) ; NULL : réparti comme le budget
    # de l'exercice, chaque part selon sa clé (services/cles.py).
    cle_id = Column(Integer, ForeignKey("cles_repartition.id"), nullable=True)
    # « provisions » (sur le budget), « travaux » (hors budget, loi n° 65-557, art. 14-2) ou « arrieres »
    # (arriérés constatés en AG, appelés depuis un plan de règlement) : la régularisation des charges ne
    # compte que les provisions (services/regularisation.py).
    nature = Column(String, nullable=False, default="provisions", server_default="provisions")

    exercice = relationship("Exercice", back_populates="appels", foreign_keys=[exercice_id])
    parts = relationship("AppelLot", back_populates="appel", cascade="all, delete-orphan")


class AppelLot(Base):
    __tablename__ = "appels_lots"
    id = Column(Integer, primary_key=True)
    appel_id = Column(Integer, ForeignKey("appels_fonds.id"), nullable=False)
    lot_id = Column(Integer, ForeignKey("lots.id"), nullable=False)
    montant_charges = Column(Numeric(12, 2), nullable=False, default=0.0, server_default="0")
    montant_fonds_travaux = Column(Numeric(12, 2), nullable=False, default=0.0, server_default="0")

    appel = relationship("AppelFonds", back_populates="parts")
    lot = relationship("Lot")
