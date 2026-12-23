"""Pièces jointes des messages groupés du syndic (demande de Fred, 23/12/2026).

Deux origines possibles pour une pièce :
- un fichier téléversé depuis l'ordinateur du syndic (plusieurs à la fois) ;
- un document déjà présent dans Documents de la copropriété.

Règles, contrôlées ici AVANT tout envoi (refus en 422, message en français) :
- 10 pièces au plus par message ;
- 10 Mo au total par message, documents compris ;
- extensions d'exécutables et de scripts refusées (liste noire, insensible à la casse) ;
- un document pris dans Documents doit appartenir à la copropriété de l'utilisateur
  (`get_owned` : 404 « Document introuvable » sinon, comme partout dans l'application).

Un fichier téléversé n'est PAS ajouté à Documents, sauf si « Enregistrer aussi dans
Documents » est demandé : on passe alors par le mécanisme d'ajout existant
(`routes.documents.ajouter_document_depuis_contenu` : même liste blanche d'extensions,
même contrôle de signature, même stockage drive/instance).

L'envoi est fait en série pendant la requête (`services/envoi_serie.py`) : le contenu des
pièces reste en mémoire le temps de la requête puis disparaît. Aucune copie n'est gardée
hors de Documents : l'historique ne permet pas de renvoyer un message (seuls nom, taille et
document_id sont enregistrés), une copie ne servirait donc à rien.
"""
from __future__ import annotations

import mimetypes
import os
from dataclasses import dataclass, replace

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.scoping import get_owned
from app.models.document import Document

MAX_PIECES = 10
MAX_TOTAL_OCTETS = 10 * 1024 * 1024      # 10 Mo au total par message
BLOC = 1024 * 1024

# Exécutables, scripts, installeurs et lanceurs : jamais en pièce jointe.
EXTENSIONS_REFUSEES = {
    ".exe", ".com", ".bat", ".cmd", ".msi", ".msp", ".scr", ".pif", ".cpl", ".dll", ".sys",
    ".js", ".jse", ".mjs", ".cjs", ".vbs", ".vbe", ".wsf", ".wsh", ".hta", ".jar", ".ps1",
    ".psm1", ".psd1", ".ps1xml", ".sh", ".bash", ".zsh", ".ksh", ".py", ".pyw", ".pl", ".rb",
    ".php", ".asp", ".aspx", ".jsp", ".cgi", ".lnk", ".reg", ".scf", ".inf", ".gadget",
    ".app", ".apk", ".dmg", ".deb", ".rpm", ".run", ".bin", ".elf", ".class",
}


@dataclass(frozen=True)
class PieceJoint:
    """Une pièce prête à partir : contenu en mémoire, nom affiché, type MIME, document d'origine."""
    nom: str
    contenu: bytes
    mime: str
    document_id: int | None = None

    @property
    def taille(self) -> int:
        return len(self.contenu)

    def resume(self) -> dict:
        """Ce que l'historique garde de la pièce : nom, taille, document_id s'il y en a un."""
        return {"nom": self.nom, "taille": self.taille, "document_id": self.document_id}


def extension_refusee(nom: str) -> bool:
    return os.path.splitext(nom or "")[1].lower() in EXTENSIONS_REFUSEES


def _mo(octets: int) -> str:
    return f"{octets / (1024 * 1024):.1f}".replace(".", ",")


def _controler_nombre(nombre: int) -> None:
    if nombre > MAX_PIECES:
        raise HTTPException(422, f"{MAX_PIECES} pièces jointes au plus par message ({nombre} demandées).")


def _controler_taille(total: int) -> None:
    if total > MAX_TOTAL_OCTETS:
        raise HTTPException(422, f"Les pièces jointes dépassent {MAX_TOTAL_OCTETS // (1024 * 1024)} Mo au total "
                                 f"({_mo(total)} Mo) : retirez une pièce ou envoyez-les en plusieurs messages.")


def _mime(nom: str) -> str:
    return mimetypes.guess_type(nom)[0] or "application/octet-stream"


def _nom_lisible(doc: Document) -> str:
    """Nom du fichier joint pour un document de Documents : son libellé, avec l'extension du fichier stocké."""
    ext = os.path.splitext(doc.fichier or "")[1]
    libelle = (doc.libelle or "document").strip() or "document"
    if ext and not libelle.lower().endswith(ext.lower()):
        libelle += ext
    return libelle


async def charger(db: Session, copro, fichiers, document_ids, enregistrer_documents: bool) -> list[PieceJoint]:
    """Contrôle et lit les pièces jointes d'un message ; ajoute les fichiers à Documents si demandé.

    `fichiers` : fichiers téléversés (UploadFile Starlette/FastAPI) ; `document_ids` : identifiants
    de documents de Documents. Lève 422 (ou 404 pour un document d'une autre copropriété) avant
    tout envoi.
    """
    from app.routes import documents as route_documents

    fichiers = list(fichiers or [])
    # Un même document choisi deux fois ne part qu'une fois.
    document_ids = list(dict.fromkeys(int(x) for x in (document_ids or [])))
    _controler_nombre(len(fichiers) + len(document_ids))

    pieces: list[PieceJoint] = []
    total = 0

    for doc_id in document_ids:
        # Isolation : un identifiant d'une autre copropriété répond 404, jamais le fichier.
        doc = get_owned(db, Document, doc_id, copro, label="Document")
        nom = _nom_lisible(doc)
        if extension_refusee(nom):
            raise HTTPException(422, f"Le document « {doc.libelle} » est un exécutable ou un script : "
                                     "il ne peut pas être joint.")
        if doc.taille is not None:
            _controler_taille(total + doc.taille)
        contenu = route_documents.contenu_du_document(copro, doc)
        total += len(contenu)
        _controler_taille(total)
        pieces.append(PieceJoint(nom=nom, contenu=contenu, mime=_mime(nom), document_id=doc.id))

    for fichier in fichiers:
        nom = os.path.basename(fichier.filename or "") or "piece-jointe"
        if extension_refusee(nom):
            raise HTTPException(422, f"« {nom} » est un exécutable ou un script : ce type de fichier est refusé.")
        morceaux: list[bytes] = []
        lus = 0
        while bloc := await fichier.read(BLOC):
            lus += len(bloc)
            _controler_taille(total + lus)
            morceaux.append(bloc)
        contenu = b"".join(morceaux)
        total += len(contenu)
        pieces.append(PieceJoint(nom=nom, contenu=contenu, mime=_mime(nom)))

    if enregistrer_documents:
        for i, piece in enumerate(pieces):
            if piece.document_id is not None:
                continue          # déjà dans Documents
            try:
                doc = route_documents.ajouter_document_depuis_contenu(db, copro, piece.nom, piece.contenu)
            except HTTPException as e:
                if e.status_code == 400:
                    # Même refus que le dépôt dans Documents (extension ou contenu), en 422 pour le message.
                    raise HTTPException(422, f"« {piece.nom} » ne peut pas être enregistré dans Documents : "
                                             f"{e.detail}") from e
                raise
            pieces[i] = replace(piece, document_id=doc.id)
    return pieces
