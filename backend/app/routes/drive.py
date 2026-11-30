"""Drive de la copropriété : brancher un serveur WebDAV pour y ranger les fichiers.

Réservé au syndic. Règles (voir aussi core/drive.py) :
- on n'enregistre des réglages que si l'essai réussit (dossier créé, fichier témoin écrit, relu, supprimé) ;
- le mot de passe est chiffré en base et ne ressort jamais ; « vide » à l'enregistrement = le garder ;
- tant que des documents sont sur le drive, on ne peut ni le débrancher ni changer son dossier
  (les fichiers deviendraient introuvables) ; l'adresse, l'identifiant et le mot de passe restent
  modifiables (serveur déplacé, mot de passe renouvelé) ;
- branchement et débranchement sont inscrits au journal d'audit ;
- fichiers existants : déplacement vers le drive et rapatriement sur le serveur, par lots
  (services/drive_fichiers.py) ; vérification du drive, fichier renommé retrouvé par son contenu ou
  relié à la main.
"""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.core import audit, drive
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import require_syndic
from app.core.httpinfo import requete_https
from app.core.stockage import NomInvalide, StockageIndisponible
from app.models.document import Document
from app.models.user import User, UserCopro
from app.routes.copro import get_or_create_copro
from app.core.scoping import get_owned
from app.models.copropriete import Copropriete
from app.schemas import DriveGoogleIn, DriveIn, DriveRelierIn, DriveSauvegardeIn
from app.services import drive_fichiers, drive_sauvegarde
from app.services.sauvegarde import MDP_MIN

router = APIRouter(prefix="/api/drive", tags=["drive"])


def _sur_le_drive(db: Session, copro) -> int:
    return db.query(Document).filter(Document.copropriete_id == copro.id, Document.emplacement == "drive").count()


def _iso(d):
    return d.isoformat(timespec="minutes") if d else None


def _etat_sauvegarde(copro) -> dict:
    return {"auto": bool(copro.drive_sauvegarde_auto), "mot_de_passe_defini": bool(copro.drive_sauvegarde_password),
            "derniere": _iso(copro.drive_sauvegarde_derniere), "prochaine": _iso(drive_sauvegarde.prochaine(copro)),
            "erreur": copro.drive_sauvegarde_erreur or "", "gardees": drive_sauvegarde.GARDER}


def _dossier_deja_pris(db: Session, copro, type_: str, compte: str, dossier: str):
    """Autre copropriété de l'instance branchée sur le même dossier du même drive (ou l'un dans l'autre) :
    deux copropriétés se supprimeraient leurs fichiers. `compte` : adresse WebDAV, ou compte Google."""
    filtre = Copropriete.drive_url == compte if type_ == "webdav" else Copropriete.drive_user == compte
    for autre in db.query(Copropriete).filter(Copropriete.id != copro.id, Copropriete.drive_type == type_, filtre).all():
        a, b = (autre.drive_dossier or "") + "/", dossier + "/"
        if a.startswith(b) or b.startswith(a):
            return autre
    return None


CLIENT_ID_GOOGLE = re.compile(r"^[0-9]+-[0-9a-z]+\.apps\.googleusercontent\.com$")


def _etat(db: Session, copro, request: Request | None = None) -> dict:
    app_google = drive.application_google(copro)
    return {"autorise": get_settings().drive_actif,
            # Google Drive : application de la copropriété (identifiant affiché, secret jamais), ou de l'instance.
            "google": {"source": app_google.source if app_google else "",
                       "instance": bool(get_settings().google_client_id and get_settings().google_client_secret),
                       "client_id": copro.google_client_id or "",
                       "secret_defini": bool(copro.google_client_secret),
                       "retour": _retour(request) if request is not None else ""},
            "type": copro.drive_type or "", "url": copro.drive_url or "",
            "utilisateur": copro.drive_user or "", "dossier": copro.drive_dossier or "",
            "mot_de_passe_defini": bool(copro.drive_password),
            "documents_sur_le_drive": _sur_le_drive(db, copro),
            "documents_sur_le_serveur": db.query(Document).filter(
                Document.copropriete_id == copro.id, Document.emplacement == "", Document.fichier != "").count(),
            "dossier_propose": drive.dossier_propose(copro.nom),
            "en_attente": {"nombre": db.query(Document).filter(Document.copropriete_id == copro.id,
                                                               Document.emplacement == drive_fichiers.ATTENTE).count(),
                           "octets": drive_fichiers.octets_en_attente(db, copro),
                           "plafond_mo": get_settings().drive_attente_mo},
            "sauvegarde": _etat_sauvegarde(copro)}


def _autorise() -> None:
    if not get_settings().drive_actif:
        raise HTTPException(403, "Le drive est désactivé sur cette instance.")


def _preparer(data: DriveIn, copro) -> drive.StockageWebDAV:
    """Le drive décrit par le formulaire (mot de passe enregistré si le champ est vide) ; 422 sinon."""
    if data.type == "webdav" and ("/api/drive/google/" in data.url
                                  or data.utilisateur.strip().endswith(".apps.googleusercontent.com")):
        raise HTTPException(422, "Ce sont les codes d'une application Google : choisissez « Google Drive » "
                                 "comme type de drive, ils se saisissent là.")
    if data.type == "google":
        # Google Drive : on n'essaie que la connexion déjà autorisée (le formulaire n'a pas de secret).
        if copro.drive_type != "google":
            raise HTTPException(422, "Connectez d'abord Google Drive (bouton « Se connecter à Google Drive »).")
        try:
            return drive.stockage_drive(copro)
        except StockageIndisponible as e:
            raise HTTPException(422, str(e)) from e
    if data.type != "webdav":
        raise HTTPException(422, "Type de drive inconnu.")
    dossier = "/".join(drive.assainir(s, "") for s in data.dossier.replace("\\", "/").split("/") if s.strip())
    try:
        url = drive.verifier_adresse(data.url, get_settings().drive_reseau_local)
        if not dossier:
            raise NomInvalide(data.dossier)
        return drive.StockageWebDAV(url, data.utilisateur.strip(),
                                    data.mot_de_passe or (copro.drive_password or ""), dossier)
    except drive.AdresseRefusee as e:
        raise HTTPException(422, str(e)) from e
    except NomInvalide as e:
        raise HTTPException(422, "Dossier du drive invalide (exemple : Proprietas/Ma copropriété).") from e


@router.get("")
def lire(request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    return _etat(db, get_or_create_copro(db, user), request)


@router.post("/test")
def tester(data: DriveIn, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Essaie les réglages du formulaire sans rien enregistrer."""
    _autorise()
    st = _preparer(data, get_or_create_copro(db, user))
    db.commit()          # réglages lus : la connexion retourne au pool pendant l'essai d'écriture
    try:
        st.verifier_ecriture()
    except StockageIndisponible as e:
        return {"ok": False, "detail": str(e)}
    return {"ok": True, "detail": f"Connexion réussie : le dossier « {'/'.join(st.dossier)} » est prêt."}


def _rendre_autorisation(db: Session, jeton: str, compte: str) -> None:
    """Rend à Google une autorisation qui ne sert plus. Google la retire pour le compte entier : tant qu'une
    copropriété de l'instance est branchée sur ce compte Google, le jeton est seulement oublié."""
    from app.core.drive_google import oublier, revoquer
    if db.query(Copropriete).filter(Copropriete.drive_type == "google", Copropriete.drive_user == compte).first():
        oublier(jeton)
    else:
        revoquer(jeton)


@router.put("")
def enregistrer(data: DriveIn, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_syndic)):
    _autorise()
    copro = get_or_create_copro(db, user)
    n = _sur_le_drive(db, copro)
    if data.type == "":
        if n:
            raise HTTPException(409, f"{n} document(s) sont sur le drive : il ne peut pas être débranché.")
        rendre = (copro.drive_password, copro.drive_user) if copro.drive_type == "google" and copro.drive_password else None
        if copro.drive_type:
            audit.enregistrer(db, "drive_debranche", user=user, copro_id=copro.id, request=request,
                              detail=copro.drive_url or f"Google Drive {copro.drive_user or ''}".strip())
        copro.drive_type = copro.drive_url = copro.drive_user = copro.drive_password = copro.drive_dossier = ""
        copro.drive_sauvegarde_auto = False
        # Plus de drive : les dépôts qui l'attendaient restent simplement sur le serveur.
        db.query(Document).filter(Document.copropriete_id == copro.id, Document.emplacement == drive_fichiers.ATTENTE) \
            .update({Document.emplacement: ""}, synchronize_session=False)
        db.commit()
        if rendre:
            _rendre_autorisation(db, *rendre)       # l'autorisation est aussi retirée chez Google
        return _etat(db, copro, request)
    if data.type == "google":
        raise HTTPException(422, "Google Drive se branche par le bouton « Se connecter à Google Drive ».")
    if n and copro.drive_type == "google":
        raise HTTPException(409, f"{n} document(s) sont sur Google Drive : rapatriez-les avant de changer de drive.")
    st = _preparer(data, copro)
    dossier = "/".join(st.dossier)
    if n and dossier != (copro.drive_dossier or ""):
        raise HTTPException(409, f"{n} document(s) sont rangés dans « {copro.drive_dossier} » : "
                                 "le dossier du drive ne peut plus changer.")
    if _dossier_deja_pris(db, copro, "webdav", st.url, dossier):
        raise HTTPException(409, "Ce dossier du drive est déjà celui d'une autre copropriété de cette instance : "
                                 "choisissez-en un autre.")
    db.commit()          # vérifications lues : la connexion retourne au pool pendant l'essai d'écriture
    try:
        st.verifier_ecriture()
    except StockageIndisponible as e:
        raise HTTPException(422, f"Réglages non enregistrés : {e}") from e
    copro.drive_type, copro.drive_url, copro.drive_user, copro.drive_dossier = "webdav", st.url, data.utilisateur.strip(), dossier
    if data.mot_de_passe:
        copro.drive_password = data.mot_de_passe
    audit.enregistrer(db, "drive_branche", user=user, copro_id=copro.id, request=request,
                      detail=f"{st.url} — dossier « {dossier} »")
    db.commit()
    return _etat(db, copro, request)


# ---------------------------------------------------------------- fichiers existants, vérification
def _branche(copro):
    """Le drive de la copropriété ; 409 s'il n'est pas branché, 503 s'il est inutilisable."""
    _autorise()
    from app.routes import documents
    try:
        st = documents._drive(copro)
    except StockageIndisponible as e:
        raise HTTPException(503, f"Drive de la copropriété indisponible : {e}") from e
    if st is None:
        raise HTTPException(409, "Aucun drive n'est branché.")
    return st


def _instance():
    from app.routes import documents
    return documents._stockage()


def _lot(operation, db, copro, action: str, user, request) -> dict:
    try:
        bilan = operation(db, copro, _instance(), _branche(copro))
    except StockageIndisponible as e:
        db.rollback()
        raise HTTPException(503, f"Déplacement interrompu : {e} Les fichiers déjà déplacés le restent.") from e
    if bilan["deplaces"]:
        audit.enregistrer(db, action, user=user, copro_id=copro.id, request=request,
                          detail=f"{bilan['deplaces']} fichier(s), {bilan['restants']} restant(s)")
        db.commit()
    return bilan


@router.post("/deplacer")
def deplacer(request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Déplace vers le drive un LOT de fichiers encore sur le serveur ; à rappeler tant que `restants` > 0."""
    return _lot(drive_fichiers.deplacer_vers_drive, db, get_or_create_copro(db, user), "drive_deplacement", user, request)


@router.post("/ranger-attente")
def ranger_attente(request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Range sur le drive un LOT de dépôts faits pendant une panne du drive ; à rappeler tant que `restants` > 0."""
    return _lot(drive_fichiers.ranger_en_attente, db, get_or_create_copro(db, user), "drive_attente_rangee", user, request)


@router.post("/rapatrier")
def rapatrier(request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Ramène sur le serveur un LOT de fichiers du drive ; à rappeler tant que `restants` > 0."""
    return _lot(drive_fichiers.rapatrier, db, get_or_create_copro(db, user), "drive_rapatriement", user, request)


@router.get("/verification")
def verification(db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    try:
        return drive_fichiers.verifier(db, copro, _branche(copro))
    except StockageIndisponible as e:
        raise HTTPException(503, f"Drive de la copropriété indisponible : {e}") from e


@router.post("/retrouver")
def retrouver(request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Relie les documents introuvables aux fichiers du drive de même contenu (renommés ou déplacés)."""
    copro = get_or_create_copro(db, user)
    try:
        bilan = drive_fichiers.retrouver(db, copro, _branche(copro))
    except StockageIndisponible as e:
        db.rollback()
        raise HTTPException(503, f"Drive de la copropriété indisponible : {e}") from e
    for r in bilan["relies"]:
        audit.enregistrer(db, "drive_fichier_relie", user=user, copro_id=copro.id, request=request,
                          detail=f"« {r['libelle']} » : {r['ancien']} → {r['nouveau']} (retrouvé par son contenu)")
    db.commit()
    return bilan


@router.post("/relier")
def relier(data: DriveRelierIn, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_syndic)):
    """Rattache à la main un fichier du drive à un document dont le fichier est introuvable."""
    copro = get_or_create_copro(db, user)
    doc = get_owned(db, Document, data.document_id, copro, label="Document")
    ancien = doc.fichier
    try:
        drive_fichiers.relier(db, copro, _branche(copro), doc, data.chemin)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except StockageIndisponible as e:
        db.rollback()
        raise HTTPException(503, f"Drive de la copropriété indisponible : {e}") from e
    audit.enregistrer(db, "drive_fichier_relie", user=user, copro_id=copro.id, request=request,
                      detail=f"« {doc.libelle} » : {ancien} → {doc.fichier} (choisi par le syndic)")
    db.commit()
    return {"ok": True, "fichier": doc.fichier}


# ---------------------------------------------------------------- sauvegardes sur le drive
@router.put("/sauvegarde")
def regler_sauvegarde(data: DriveSauvegardeIn, request: Request, db: Session = Depends(get_db),
                      user: User = Depends(require_syndic)):
    """Mot de passe des sauvegardes déposées sur le drive, et sauvegarde automatique chaque semaine."""
    copro = get_or_create_copro(db, user)
    _branche(copro)
    if data.mot_de_passe:
        if len(data.mot_de_passe) < MDP_MIN:
            raise HTTPException(422, f"Mot de passe trop court ({MDP_MIN} caractères minimum).")
        copro.drive_sauvegarde_password = data.mot_de_passe
    if data.auto and not copro.drive_sauvegarde_password:
        raise HTTPException(422, "Choisissez d'abord le mot de passe des sauvegardes.")
    if bool(copro.drive_sauvegarde_auto) != data.auto or data.mot_de_passe:
        audit.enregistrer(db, "drive_sauvegarde_reglee", user=user, copro_id=copro.id, request=request,
                          detail=("automatique chaque semaine" if data.auto else "à la demande seulement")
                          + (" ; mot de passe changé" if data.mot_de_passe else ""))
    copro.drive_sauvegarde_auto = data.auto
    copro.drive_sauvegarde_tentative = None
    db.commit()
    return _etat(db, copro, request)


@router.post("/sauvegarde/maintenant")
def sauvegarder_maintenant(request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    st = _branche(copro)
    try:
        bilan = drive_sauvegarde.sauvegarder(db, copro, _instance(), st)
    except StockageIndisponible as e:
        db.rollback()
        raise HTTPException(503, f"Sauvegarde impossible : {e}") from e
    audit.enregistrer(db, "drive_sauvegarde", user=user, copro_id=copro.id, request=request,
                      detail=f"{bilan['fichier']} ({bilan['taille']} octets)")
    db.commit()
    return {**bilan, "etat": _etat(db, copro, request)}


@router.get("/sauvegardes")
def sauvegardes(db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    try:
        return drive_sauvegarde.lister(_branche(copro))
    except StockageIndisponible as e:
        raise HTTPException(503, f"Drive de la copropriété indisponible : {e}") from e


# ---------------------------------------------------------------- Google Drive (OAuth)
ETAT_MINUTES = 15


def _retour(request: Request) -> str:
    """Adresse de retour déclarée chez Google.

    Requête en https (directe ou derrière le proxy TLS) : l'adresse par laquelle le syndic est venu, pour
    qu'une instance servie sous plusieurs noms (ex. copro.exemple.fr et demo.exemple.fr) le ramène sur le
    même nom, là où il est connecté. Sinon : COPRO_FRONTEND_URL, puis l'adresse de la requête (localhost).
    Google refuse toute adresse qui n'est pas déclarée dans l'application : un nom forgé échoue chez lui.
    """
    hote = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    if requete_https(request) and hote:
        base = f"https://{hote}"
    else:
        base = get_settings().frontend_url or str(request.base_url)
    return base.rstrip("/") + "/api/drive/google/retour"


def _etat_signe(user, copro, dossier: str) -> str:
    """Jeton d'état OAuth (anti-falsification) : signé, de courte durée, inutilisable comme jeton d'accès."""
    s = get_settings()
    return jwt.encode({"scope": "drive_google", "sub": str(user.id), "copro": copro.id, "dossier": dossier,
                       "exp": datetime.now(timezone.utc) + timedelta(minutes=ETAT_MINUTES)},
                      s.secret_key, algorithm=s.algorithm)


@router.post("/google/connecter")
def google_connecter(data: DriveGoogleIn, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_syndic)):
    """Adresse de la page Google où le syndic autorise Proprietas. Le dossier est choisi avant.

    L'identifiant et le code secret de l'application Google, s'ils sont donnés, deviennent ceux de la
    copropriété (code secret vide : garder celui qui est enregistré). Sinon, l'application de l'instance."""
    _autorise()
    copro = get_or_create_copro(db, user)
    avant = drive.application_google(copro)
    client_id = data.client_id.strip()
    if client_id and not CLIENT_ID_GOOGLE.match(client_id):
        raise HTTPException(422, "Identifiant client Google invalide : il se termine par "
                                 "« .apps.googleusercontent.com » (console Google, menu Clients).")
    if data.client_secret.strip() and not client_id:
        raise HTTPException(422, "Indiquez aussi l'identifiant client de l'application Google.")
    if client_id:
        copro.google_client_id = client_id
        if data.client_secret.strip():
            copro.google_client_secret = data.client_secret.strip()
    apres = drive.application_google(copro)
    if apres is None:
        db.rollback()
        raise HTTPException(422, "Indiquez l'identifiant client et le code secret de l'application Google "
                                 "(guide : docs/google-drive.md).")
    if (copro.drive_type == "google" and _sur_le_drive(db, copro) and avant
            and avant.client_id != apres.client_id):
        db.rollback()
        raise HTTPException(409, "Des fichiers sont rangés sur Google Drive avec l'application Google actuelle, "
                                 "et une autre application ne les verrait pas : rapatriez-les d'abord.")
    dossier = "/".join(drive.assainir(x, "") for x in data.dossier.replace("\\", "/").split("/") if x.strip())
    try:
        drive.valider_chemin(dossier)
    except NomInvalide as e:
        raise HTTPException(422, "Dossier du drive invalide (exemple : Proprietas/Ma copropriété).") from e
    n = _sur_le_drive(db, copro)
    if n and (copro.drive_type != "google" or dossier != copro.drive_dossier):
        raise HTTPException(409, f"{n} document(s) sont sur le drive actuel : rapatriez-les d'abord, "
                                 "ou gardez le même drive et le même dossier.")
    if client_id:
        audit.enregistrer(db, "drive_google_application", user=user, copro_id=copro.id, request=request,
                          detail=f"application Google de la copropriété : {client_id}")
    db.commit()
    from app.core.drive_google import adresse_autorisation
    return {"adresse": adresse_autorisation(apres.client_id, _retour(request), _etat_signe(user, copro, dossier))}


def _vers_reglages(message: str, ok: bool) -> RedirectResponse:
    return RedirectResponse(f"/settings?onglet=sauvegarde&drive_{'ok' if ok else 'erreur'}={quote(message)}", 303)


@router.get("/google/retour")
def google_retour(request: Request, state: str = "", code: str = "", error: str = "",
                  db: Session = Depends(get_db)):
    """Retour de Google après autorisation : le drive n'est branché que si l'essai d'écriture réussit."""
    s = get_settings()
    try:
        etat = jwt.decode(state, s.secret_key, algorithms=[s.algorithm])
        if etat.get("scope") != "drive_google":
            raise jwt.InvalidTokenError("portée")
    except jwt.InvalidTokenError:
        return _vers_reglages("Lien de connexion Google expiré ou invalide : recommencez.", False)
    if error or not code:
        return _vers_reglages("Connexion à Google Drive annulée." if error == "access_denied"
                              else "Google n'a pas donné l'autorisation : recommencez.", False)
    user = db.get(User, int(etat["sub"]))
    copro = db.get(Copropriete, int(etat["copro"]))
    lien = user and copro and db.query(UserCopro).filter(UserCopro.user_id == user.id,
                                                        UserCopro.copropriete_id == copro.id).first()
    app_google = drive.application_google(copro) if copro else None
    if not (s.drive_actif and app_google and user and copro and lien and user.role == "syndic"):
        return _vers_reglages("Connexion refusée.", False)
    dossier = etat["dossier"]
    n = _sur_le_drive(db, copro)
    if n and (copro.drive_type != "google" or dossier != copro.drive_dossier):
        return _vers_reglages("Des documents sont sur le drive actuel : rapatriez-les d'abord.", False)
    from app.core.drive_google import StockageGoogleDrive, echanger_code
    db.commit()          # lectures terminées : la connexion retourne au pool pendant les appels à Google
    try:
        jeton = echanger_code(app_google.client_id, app_google.client_secret, code, _retour(request))
        st = StockageGoogleDrive(app_google.client_id, app_google.client_secret, jeton, dossier)
        compte = st.compte()
        if _dossier_deja_pris(db, copro, "google", compte, dossier):
            _rendre_autorisation(db, jeton, compte)
            return _vers_reglages("Ce dossier de ce Google Drive est déjà celui d'une autre copropriété de cette "
                                  "instance : choisissez-en un autre.", False)
        st.verifier_ecriture()
    except StockageIndisponible as e:
        return _vers_reglages(f"Google Drive non branché : {e}", False)
    ancien, ancien_compte = (copro.drive_password, copro.drive_user) if copro.drive_type == "google" else ("", "")
    copro.drive_type, copro.drive_url, copro.drive_user, copro.drive_dossier = "google", "", compte, dossier
    copro.drive_password = jeton
    audit.enregistrer(db, "drive_branche", user=user, copro_id=copro.id, request=request,
                      detail=f"Google Drive {compte} — dossier « {dossier} »")
    db.commit()
    if ancien and ancien != jeton:
        _rendre_autorisation(db, ancien, ancien_compte)   # même compte : seulement oublié (sinon tout serait coupé)
    return _vers_reglages(f"Google Drive branché ({compte}) : les nouveaux fichiers y seront rangés.", True)
