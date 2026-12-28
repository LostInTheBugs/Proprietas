from sqlalchemy import Boolean, Column, Date, ForeignKey, Integer, Numeric, String, text
from sqlalchemy.orm import relationship
from app.core.database import Base


class Exercice(Base):
    __tablename__ = "exercices"
    id = Column(Integer, primary_key=True)
    copropriete_id = Column(Integer, ForeignKey("coproprietes.id"), nullable=False)
    annee = Column(Integer, nullable=False, index=True)
    cloture = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    # Date de l'AG qui a approuvé les comptes de l'exercice. La clôture ne vaut PAS approbation :
    # l'art. 19-2 ne vise les restes dus des exercices précédents qu'« après approbation des comptes ».
    comptes_approuves_le = Column(Date, nullable=True)
    # Cotisation au fonds de travaux votée en AG pour CET exercice : montant annuel global, réparti aux
    # tantièmes généraux. NULL : taux de la copropriété × budget voté (ou à défaut charges réelles).
    fonds_travaux_montant = Column(Numeric(12, 2), nullable=True)

    copropriete = relationship("Copropriete", back_populates="exercices")
    budget_lines = relationship("BudgetLine", back_populates="exercice", cascade="all, delete-orphan")
    appels = relationship("AppelFonds", back_populates="exercice", cascade="all, delete-orphan",
                          foreign_keys="AppelFonds.exercice_id")
    mouvements = relationship("Mouvement", back_populates="exercice")


class BudgetLine(Base):
    __tablename__ = "budget_lines"
    id = Column(Integer, primary_key=True)
    exercice_id = Column(Integer, ForeignKey("exercices.id"), nullable=False)
    libelle = Column(String, nullable=False)
    montant = Column(Numeric(12, 2), nullable=False, default=0.0, server_default="0")
    # "generale" = répartie entre tous les lots par tantièmes
    # "speciale" = frais spécifiques (répartie entre lots concernés, gérée manuellement)
    type_repartition = Column(String, default="generale")
    # Clé de répartition (charges spéciales, services/cles.py) ; NULL : charges générales.
    cle_id = Column(Integer, ForeignKey("cles_repartition.id"), nullable=True)
    # Groupe de charges des annexes comptables (services/annexes_comptables.py) : mêmes catégories que les
    # dépenses (énergie, entretien, assurance, charges, autre), pour comparer budget et réalisé.
    categorie = Column(String, nullable=False, default="charges", server_default="charges")

    exercice = relationship("Exercice", back_populates="budget_lines")
