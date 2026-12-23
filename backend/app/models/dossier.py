from sqlalchemy import Column, Integer, String, ForeignKey
from sqlalchemy.orm import relationship
from app.core.database import Base


class DossierDocument(Base):
    """Dossier de rangement des documents : arbre libre par copropriété.

    `parent_id` NULL = dossier à la racine ; `ordre` trie les dossiers d'un même parent.
    """
    __tablename__ = "dossiers_documents"
    id = Column(Integer, primary_key=True)
    copropriete_id = Column(Integer, ForeignKey("coproprietes.id"), nullable=False)
    nom = Column(String, nullable=False)
    parent_id = Column(Integer, ForeignKey("dossiers_documents.id"), nullable=True)
    ordre = Column(Integer, nullable=False, default=0, server_default="0")

    copropriete = relationship("Copropriete", back_populates="dossiers_documents")
    parent = relationship("DossierDocument", remote_side=[id], back_populates="enfants")
    enfants = relationship("DossierDocument", back_populates="parent")
