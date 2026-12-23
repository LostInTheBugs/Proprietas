import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session
from app.core import audit
from app.core.database import get_db
from app.core.security import (
    create_access_token,
    create_scoped_token,
    hash_password,
    verify_password,
)
from app.core.deps import get_current_user, require_syndic
from app.models.user import User, UserCopro
from app.models.copropriete import Copropriete
from app.models.lot import Lot
from app.models.recouvrement import ActeRecouvrement
from app.models.relance import Relance
from app.models.invitation import Invitation
from app.services import dossiers as dossiers_service
from app.services import invitations_acces
from app.routes.copro import get_or_create_copro
from app.core.scoping import get_owned
from app.schemas import (ActivationIn, RegisterRequest, LoginRequest, LoginResponse, TokenResponse,
                         UserOut, UserCreate, UserUpdate, CoproCreate, ThemeIn, ProfilIn,
                         VoiePostaleIn)
from app.core.rate_limit import check_login_allowed, record_failure, clear_failures
from app.core.session import jeton_entrant, poser_cookie_session, supprimer_cookie_session
from app.services import connexions, two_factor, voie_postale
from app.services.donnees_personnelles import donnees_personnelles

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=LoginResponse)
def register(req: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    """Création du premier compte (syndic). Fermé dès qu'un utilisateur non-démo existe."""
    if db.query(User).filter(User.is_demo == False).count() > 0:  # noqa: E712
        raise HTTPException(403, "Inscription fermée : un compte existe déjà")
    user = User(
        email=req.email.lower().strip(),
        password_hash=hash_password(req.password),
        prenom=req.prenom.strip(),
        nom=req.nom.strip(),
        role="syndic",
        # Le premier compte (celui qui installe) administre aussi l'instance.
        is_instance_admin=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    # La politique par défaut de l'installation peut exiger l'enrôlement immédiat
    # de la double authentification (instance exposée) : l'app enchaîne sur le QR.
    if two_factor.politique_requise(db, user):
        return LoginResponse(
            must_enroll_2fa=True,
            challenge_token=create_scoped_token(user.id, "2fa_setup", minutes=30,
                                                ver=user.token_version or 0),
        )
    token = create_access_token(user.id, ver=user.token_version or 0)
    poser_cookie_session(request, response, token)
    return LoginResponse(access_token=token)


@router.post("/login", response_model=LoginResponse)
def login(req: LoginRequest, response: Response, db: Session = Depends(get_db), request: Request = None):  # noqa: E501
    """Étape 1 : mot de passe. Réponse : jeton complet, ou étape 2FA à poursuivre
    (two_factor_required = code à saisir ; must_enroll_2fa = activation exigée)."""
    ip = audit.client_ip(request)
    check_login_allowed(req.email, ip)
    user = db.query(User).filter(User.email == req.email.lower().strip()).first()
    if user:
        connexions.verifier_non_bloque(db, user, request)   # 423 si le compte est bloqué
    if not user or not verify_password(req.password, user.password_hash):
        record_failure(req.email, ip)
        if user:   # adresse inconnue : rien à rattacher à un compte, rien n'est gardé
            connexions.echec(db, user, request, "mot de passe incorrect")
            db.commit()
        raise HTTPException(401, "Email ou mot de passe incorrect")
    clear_failures(req.email, ip)
    # Double authentification (les comptes démo en sont exemptés)
    if user.totp_enabled and not user.is_demo:
        return LoginResponse(
            two_factor_required=True,
            challenge_token=create_scoped_token(user.id, "2fa_challenge",
                                                ver=user.token_version or 0),
        )
    if not user.totp_enabled and two_factor.politique_requise(db, user):
        return LoginResponse(
            must_enroll_2fa=True,
            challenge_token=create_scoped_token(user.id, "2fa_setup", minutes=30,
                                                ver=user.token_version or 0),
        )
    two_factor.finaliser_connexion(db, user, request)  # journal + alerte nouvelle IP
    token = create_access_token(user.id, two_factor.copro_principale_id(db, user),
                                ver=user.token_version or 0)
    poser_cookie_session(request, response, token)
    return LoginResponse(access_token=token)


@router.get("/coproprietes")
def mes_coproprietes(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Liste des copropriétés accessibles + la copro active du token."""
    liens = (db.query(UserCopro).filter(UserCopro.user_id == user.id)
             .order_by(UserCopro.principale.desc(), UserCopro.id).all())
    active = (getattr(user, "_token_data", None) or {}).get("copro_id")
    out = []
    for lien in liens:
        copro = db.query(Copropriete).filter(Copropriete.id == lien.copropriete_id).first()
        if not copro:
            continue
        out.append({
            "id": copro.id,
            "nom": copro.nom,
            "ville": copro.ville or "",
            "principale": bool(lien.principale),
            "active": active is not None and int(active) == copro.id,
        })
    # Fallback : token sans copro_id → active = première liaison
    if active is None and out:
        out[0]["active"] = True
    return out


@router.post("/switch-copro/{copro_id}", response_model=TokenResponse)
def switch_copro(copro_id: int, request: Request, response: Response, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Bascule la copropriété active du user (nouveau token avec copro_id)."""
    lien = (db.query(UserCopro)
            .filter(UserCopro.user_id == user.id, UserCopro.copropriete_id == copro_id)
            .first())
    if not lien:
        raise HTTPException(403, "Accès refusé à cette copropriété")
    token = create_access_token(user.id, copro_id, ver=user.token_version or 0)
    poser_cookie_session(request, response, token)
    return TokenResponse(access_token=token)


@router.post("/coproprietes", response_model=TokenResponse)
def creer_copropriete(data: CoproCreate, request: Request, response: Response, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Crée une nouvelle copropriété pour le syndic (devient la copro active)."""
    copro = Copropriete(
        nom=data.nom, adresse=data.adresse, ville=data.ville, code_postal=data.code_postal,
        annee_construction=data.annee_construction,
        totp_policy=two_factor.politique_defaut(),
    )
    db.add(copro)
    db.commit()
    db.refresh(copro)
    dossiers_service.creer_dossiers_defaut(db, copro.id)
    db.add(UserCopro(user_id=user.id, copropriete_id=copro.id, principale=True))
    audit.enregistrer(db, "copro_created", user=user, copro_id=copro.id, detail=copro.nom)
    db.commit()
    token = create_access_token(user.id, copro.id, ver=user.token_version or 0)
    poser_cookie_session(request, response, token)
    return TokenResponse(access_token=token)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.get("/me/export")
def exporter_mes_donnees(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Droit d'accès (RGPD, art. 15) : toutes les données du compte, en JSON téléchargeable."""
    donnees = donnees_personnelles(db, user)
    audit.enregistrer(db, "export_donnees_personnelles", user=user,
                      copro_id=user.copropriete_id, request=request)
    db.commit()
    contenu = json.dumps(donnees, ensure_ascii=False, indent=2, default=str)
    return Response(content=contenu, media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="mes-donnees-proprietas.json"'})


def _maj_voie_postale(db, cible: User, postale: bool, auteur: User, request: Request,
                      recue_le: date | None = None, en_assemblee: bool = False) -> None:
    """Décret n° 67-223, art. 64-4 : la demande de voie postale prend effet le 9e jour suivant
    sa réception par le syndic, ou le jour même si elle est formulée en assemblée générale.
    notification_postale_depuis = date d'effet."""
    recue_le = recue_le or date.today()
    if recue_le > date.today():
        raise HTTPException(422, "La date de réception de la demande ne peut pas être dans le futur.")
    if bool(cible.notification_postale) == postale:
        return
    cible.notification_postale = postale
    cible.notification_postale_depuis = voie_postale.date_effet(recue_le, en_assemblee) if postale else None
    copro = get_or_create_copro(db, auteur)
    detail = cible.email
    if postale:
        detail += (f" — demande reçue le {recue_le:%d/%m/%Y}{' en AG' if en_assemblee else ''}, "
                   f"effet le {cible.notification_postale_depuis:%d/%m/%Y}")
    audit.enregistrer(db, "voie_postale_activee" if postale else "voie_postale_desactivee",
                      user=auteur, copro_id=copro.id, detail=detail, request=request)


@router.put("/me/voie-postale", response_model=UserOut)
def ma_voie_postale(data: VoiePostaleIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """Le copropriétaire demande (ou retire sa demande) à recevoir les notifications
    officielles par lettre recommandée papier plutôt que par voie électronique (art. 42-1)."""
    _maj_voie_postale(db, user, data.postale, user, request)
    db.commit()
    db.refresh(user)
    return user


@router.put("/users/{user_id}/voie-postale", response_model=UserOut)
def voie_postale_compte(user_id: int, data: VoiePostaleIn, request: Request, db: Session = Depends(get_db),
                        current: User = Depends(require_syndic)):
    """Le syndic enregistre une demande reçue par courrier (ou son retrait)."""
    copro = get_or_create_copro(db, current)
    cible = (db.query(User).join(UserCopro, UserCopro.user_id == User.id)
             .filter(User.id == user_id, UserCopro.copropriete_id == copro.id).first())
    if not cible:
        raise HTTPException(404, "Utilisateur introuvable")
    _maj_voie_postale(db, cible, data.postale, current, request, data.recue_le, data.en_assemblee)
    db.commit()
    db.refresh(cible)
    return cible


@router.post("/theme")
def maj_theme(data: ThemeIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Préférence d'affichage du compte (clair / sombre / système)."""
    user.theme = data.theme
    db.commit()
    return {"theme": user.theme}


@router.post("/logout")
def logout(response: Response):
    """Ferme la session du navigateur (suppression du cookie).

    Le jeton n'est pas révoqué côté serveur (il expire de lui-même) : pour une
    révocation immédiate de toutes les sessions, utiliser « Déconnecter tous mes
    appareils » (POST /logout-all)."""
    supprimer_cookie_session(response)
    return {"ok": True}


@router.post("/session")
def migrer_session(request: Request, response: Response,
                   user: User = Depends(get_current_user)):
    """Convertit une session à jeton (Bearer hérité) en cookie httpOnly.
    Appelé une fois par le front après la mise à jour — idempotent."""
    poser_cookie_session(request, response, jeton_entrant(request))
    return {"ok": True}


@router.post("/users", response_model=UserOut)
def create_user(req: UserCreate, request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    email = req.email.lower().strip()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(400, "Cet email est déjà utilisé")
    # Le compte créé est lié à la copropriété active du syndic
    copro = get_or_create_copro(db, user)
    new_user = User(
        email=email,
        # Sans mot de passe : compte à activer par une invitation d'accès (services/invitations_acces.py).
        password_hash=hash_password(req.password) if req.password else invitations_acces.HASH_INACTIF,
        prenom=req.prenom.strip(),
        nom=req.nom.strip(),
        role=req.role,
        adresse=(req.adresse or "").strip(),
        telephone=(req.telephone or "").strip(),
        copropriete_id=copro.id,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    db.add(UserCopro(user_id=new_user.id, copropriete_id=copro.id, principale=True))
    audit.enregistrer(db, "user_created", user=user, copro_id=copro.id,
                      detail=f"{new_user.email} ({new_user.role})", request=request)
    db.commit()
    return new_user


def _compte_de_ma_copro(db: Session, syndic: User, user_id: int):
    copro = get_or_create_copro(db, syndic)
    cible = (db.query(User).join(UserCopro, UserCopro.user_id == User.id)
             .filter(User.id == user_id, UserCopro.copropriete_id == copro.id).first())
    if cible is None:
        raise HTTPException(404, "Utilisateur introuvable")
    return copro, cible


def _base(copro, request: Request) -> str:
    from app.services.emailer import adresse_publique
    return (adresse_publique(copro) or str(request.base_url)).rstrip("/")


@router.post("/users/{user_id}/invitation")
def inviter_par_email(user_id: int, request: Request, db: Session = Depends(get_db),
                      syndic: User = Depends(require_syndic)):
    """Envoie l'invitation d'accès par e-mail (lien d'activation, 30 jours) ; 409 si le compte s'est déjà connecté."""
    copro, cible = _compte_de_ma_copro(db, syndic, user_id)
    return invitations_acces.envoyer_email(db, copro, cible, syndic, _base(copro, request), request=request)


@router.get("/users/{user_id}/invitation.pdf")
def inviter_par_courrier(user_id: int, request: Request, db: Session = Depends(get_db),
                         syndic: User = Depends(require_syndic)):
    """Courrier d'invitation (PDF) avec le QR code du lien d'activation ; 409 si le compte s'est déjà connecté."""
    from app.services.invitations_acces_pdf import courrier_pdf
    copro, cible = _compte_de_ma_copro(db, syndic, user_id)
    base = _base(copro, request)
    jeton, inv = invitations_acces.creer(db, cible, "courrier", syndic)
    signature = syndic.nom_complet or syndic.nom
    url = invitations_acces.lien(base, jeton)
    salut, paragraphes = invitations_acces.texte(copro, cible, signature, url, base, inv.expire_le)
    pdf = courrier_pdf(copro, cible, salut, paragraphes, url, signature, date.today())
    audit.enregistrer(db, "invitation_acces_imprimee", user=syndic, copro_id=copro.id, request=request,
                      detail=f"{cible.email} (courrier, jusqu'au {inv.expire_le:%d/%m/%Y})")
    db.commit()
    return Response(pdf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="invitation-{cible.id}.pdf"'})


@router.get("/activation/{jeton}")
def lire_activation(jeton: str, db: Session = Depends(get_db)):
    """Page publique d'activation : à qui est destiné le lien (404 inconnu, 410 déjà servi ou expiré)."""
    return invitations_acces.lire(db, jeton)


@router.post("/activation")
def activer_compte(req: ActivationIn, request: Request, db: Session = Depends(get_db)):
    """Choix du mot de passe par l'invité ; il se connecte ensuite normalement."""
    invitations_acces.activer(db, req.jeton, req.mot_de_passe, request=request)
    return {"ok": True}


@router.put("/me", response_model=UserOut)
def maj_profil(req: ProfilIn, request: Request, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    """Réglages → « Mes informations » : chacun modifie ses propres coordonnées.

    Le rôle n'est jamais modifiable ici (administration = syndic). L'adresse
    sert notamment à la mise en demeure, le téléphone à joindre le copropriétaire.
    """
    email = req.email.lower().strip()
    if db.query(User).filter(User.email == email, User.id != user.id).first():
        raise HTTPException(400, "Cet email est déjà utilisé")
    changements = []
    if user.email != email:
        changements.append(f"email : {user.email} → {email}")
    if (user.prenom or "") != req.prenom.strip():
        changements.append("prénom")
    if (user.nom or "") != req.nom.strip():
        changements.append("nom")
    if (user.adresse or "") != (req.adresse or "").strip():
        changements.append("adresse")
    if (user.telephone or "") != (req.telephone or "").strip():
        changements.append("téléphone")
    user.email = email
    user.prenom = req.prenom.strip()
    user.nom = req.nom.strip()
    user.adresse = (req.adresse or "").strip()
    user.telephone = (req.telephone or "").strip()
    if changements:
        copro = get_or_create_copro(db, user)
        audit.enregistrer(db, "profil_updated", user=user, copro_id=copro.id,
                          detail=f"{user.email} — {', '.join(changements)}", request=request)
    db.commit()
    db.refresh(user)
    return user


@router.put("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, req: UserUpdate, request: Request, db: Session = Depends(get_db),
                current: User = Depends(require_syndic)):
    """Édition d'une fiche de compte : email, prénom, nom, rôle, fiche « Lots &
    occupants » liée, « propriétaire occupant », et mot de passe (facultatif —
    vide = conservé)."""
    copro = get_or_create_copro(db, current)
    target = (db.query(User)
              .join(UserCopro, UserCopro.user_id == User.id)
              .filter(User.id == user_id, UserCopro.copropriete_id == copro.id)
              .first())
    if not target:
        raise HTTPException(404, "Utilisateur introuvable")
    email = req.email.lower().strip()
    if db.query(User).filter(User.email == email, User.id != user_id).first():
        raise HTTPException(400, "Cet email est déjà utilisé")
    if user_id == current.id and req.role != current.role:
        # Ne pas se verrouiller soi-même hors de l'administration de l'app.
        raise HTTPException(400, "Impossible de modifier son propre rôle")

    # Journal d'audit : lister les champs réellement modifiés (jamais le mot de passe).
    changements = []
    if target.email != email:
        changements.append(f"email : {target.email} → {email}")
    if (target.prenom or "") != req.prenom.strip():
        changements.append("prénom")
    if target.nom != req.nom.strip():
        changements.append("nom")
    if target.role != req.role:
        changements.append(f"rôle : {target.role} → {req.role}")
    if (target.adresse or "") != (req.adresse or "").strip():
        changements.append("adresse")
    if (target.telephone or "") != (req.telephone or "").strip():
        changements.append("téléphone")
    if req.password:
        changements.append("mot de passe")

    target.email = email
    target.prenom = req.prenom.strip()
    target.nom = req.nom.strip()
    target.role = req.role
    target.adresse = (req.adresse or "").strip()
    target.telephone = (req.telephone or "").strip()
    if req.password:
        target.password_hash = hash_password(req.password)
    if changements:
        audit.enregistrer(db, "user_updated", user=current, copro_id=copro.id,
                          detail=f"{target.email} — {', '.join(changements)}", request=request)
    db.commit()
    db.refresh(target)
    return target


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Comptes de la copropriété active uniquement (jamais toute l'instance)."""
    copro = get_or_create_copro(db, user)
    return (db.query(User)
            .join(UserCopro, UserCopro.user_id == User.id)
            .filter(UserCopro.copropriete_id == copro.id)
            .order_by(User.nom).all())


@router.delete("/users/{user_id}")
def delete_user(user_id: int, request: Request, db: Session = Depends(get_db), current: User = Depends(require_syndic)):
    if user_id == current.id:
        raise HTTPException(400, "Impossible de supprimer son propre compte")
    copro = get_or_create_copro(db, current)
    user = (db.query(User)
            .join(UserCopro, UserCopro.user_id == User.id)
            .filter(User.id == user_id, UserCopro.copropriete_id == copro.id)
            .first())
    if not user:
        raise HTTPException(404, "Utilisateur introuvable")
    from app.services import avances
    if avances.solde_compte(db, user.id) != 0:
        raise HTTPException(409, "La copropriété doit encore de l'argent à ce compte au titre de ses avances : "
                                 "remboursez-le ou déduisez-le de ses charges avant de supprimer le compte.")
    # Ses réponses aux AG partent avec lui ; ceux qui lui avaient donné pouvoir n'ont plus de mandataire.
    from app.models.ag import AgReponse
    db.query(AgReponse).filter(AgReponse.personne_id == user.id).delete(synchronize_session=False)
    db.query(AgReponse).filter(AgReponse.mandataire_id == user.id).update(
        {AgReponse.reponse: "incertain", AgReponse.mandataire_id: None, AgReponse.pouvoir_recu_le: None},
        synchronize_session=False)
    # Ses avances soldées restent dans les comptes, sans le nom (hors_banque est gardé : la banque ne change pas).
    from app.models.mouvement import Mouvement
    db.query(Mouvement).filter(Mouvement.avance_par_id == user.id).update(
        {Mouvement.avance_par_id: None}, synchronize_session=False)
    # L'historique SURVIT à la suppression du compte (journal additif, RGPD :
    # le nom disparaît avec le compte, la preuve reste attachée au lot/l'AG) :
    # - actes de recouvrement saisis par ce compte → auteur délié ;
    # - lots dont il est propriétaire → sans propriétaire (à réassigner) ;
    # - relances / convocations reçues → lignes conservées, lien délié.
    db.query(ActeRecouvrement).filter(ActeRecouvrement.created_by_id == user.id).update(
        {"created_by_id": None}, synchronize_session=False)
    db.query(ActeRecouvrement).filter(ActeRecouvrement.personne_id == user.id).update(
        {"personne_id": None}, synchronize_session=False)
    db.query(Lot).filter(Lot.proprietaire_id == user.id).update(
        {"proprietaire_id": None}, synchronize_session=False)
    db.query(Relance).filter(Relance.personne_id == user.id).update(
        {"personne_id": None}, synchronize_session=False)
    db.query(Invitation).filter(Invitation.personne_id == user.id).update(
        {"personne_id": None}, synchronize_session=False)
    from app.models.invitation_acces import InvitationAcces
    db.query(InvitationAcces).filter(InvitationAcces.user_id == user.id).delete(synchronize_session=False)
    db.query(InvitationAcces).filter(InvitationAcces.cree_par_id == user.id).update(
        {InvitationAcces.cree_par_id: None}, synchronize_session=False)
    audit.enregistrer(db, "user_deleted", user=current, copro_id=copro.id,
                      detail=f"{user.email} ({user.role})", request=request)
    db.delete(user)
    db.commit()
    return {"ok": True}
