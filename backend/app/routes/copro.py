from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from app.core import audit
from app.core.database import get_db
from app.core.deps import get_current_user, require_syndic
from app.models.user import User, UserCopro
from app.models.copropriete import Copropriete
from app.models.mouvement import Mouvement
from app.schemas import CoproOut, CoproUpdate, TresorerieOut
from app.services.two_factor import politique_defaut
from app.services import dossiers as dossiers_service
from app.services import reprise
from app.core.money import D, arrondi, somme

router = APIRouter(prefix="/api/copro", tags=["copro"])


def get_or_create_copro(db: Session, user: User) -> Copropriete:
    """Copropriété active du user :
    1. copro_id porté par le token JWT (après switch) — accès vérifié via la liaison
    2. sinon : copropriété principale (liaison principale, puis première liaison)
    3. sinon : SYNDIC → création de sa copropriété (premier accès d'une installation
       neuve) ; tout autre compte → 404, rien n'est créé.

    Appelée par des GET : un GET est une méthode « sûre » (préchargement, robot, nouvelle
    tentative réseau). Seul le syndic garde cette initialisation au premier accès ; un
    copropriétaire sans liaison ne doit jamais se voir créer un immeuble vide à son nom.
    """
    token_copro = getattr(user, "_token_data", None) or {}
    cid = token_copro.get("copro_id")
    if cid:
        lien = (db.query(UserCopro)
                .filter(UserCopro.user_id == user.id, UserCopro.copropriete_id == int(cid))
                .first())
        if lien:
            copro = db.query(Copropriete).filter(Copropriete.id == lien.copropriete_id).first()
            if copro:
                return copro
        raise HTTPException(403, "Accès refusé à cette copropriété")
    # Copro principale
    liens = (db.query(UserCopro).filter(UserCopro.user_id == user.id)
             .order_by(UserCopro.principale.desc(), UserCopro.id).all())
    if liens:
        copro = db.query(Copropriete).filter(Copropriete.id == liens[0].copropriete_id).first()
        if copro:
            return copro
    # Aucune liaison : on ne s'attribue JAMAIS une copropriété existante qui n'est
    # pas liée au compte — elle appartient potentiellement à un autre syndic.
    if user.role != "syndic":
        raise HTTPException(404, "Aucune copropriété associée à ce compte")
    # Premier accès d'un syndic (installation neuve) : copropriété neuve, liée au compte.
    copro = Copropriete(nom="Ma copropriété", totp_policy=politique_defaut())
    db.add(copro)
    db.commit()
    db.refresh(copro)
    dossiers_service.creer_dossiers_defaut(db, copro.id)
    db.commit()
    if not user.copropriete_id:
        user.copropriete_id = copro.id
        db.add(UserCopro(user_id=user.id, copropriete_id=copro.id, principale=True))
        db.commit()
    return copro


@router.get("", response_model=CoproOut)
def get_copro(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return get_or_create_copro(db, user)


@router.get("/tresorerie", response_model=TresorerieOut)
def get_tresorerie(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Comptes de la copropriété en LECTURE SEULE (tous rôles) : le compte bancaire
    séparé du syndicat et le compte dédié du fonds de travaux, avec les montants
    portés au crédit selon la comptabilité (encaissements − dépenses des exercices).
    Réservé au syndic : la modification (PUT /api/copro)."""
    copro = get_or_create_copro(db, user)
    # Solde de départ : soldes bancaires de l'état de base de l'historique, s'ils sont saisis.
    t = reprise.tresorerie(db, copro.id)
    return TresorerieOut(
        compte_bancaire_separe=copro.compte_bancaire_separe or "",
        solde_compte=t["syndicat"],
        fonds_travaux_actif=bool(copro.fonds_travaux_actif),
        fonds_travaux_compte=copro.fonds_travaux_compte or "",
        fonds_travaux_taux_pct=copro.fonds_travaux_taux_pct or D(0),
        fonds_travaux_solde=t["fonds_travaux"],
    )


@router.put("", response_model=CoproOut)
def update_copro(
    data: CoproUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_syndic),
):
    copro = get_or_create_copro(db, user)
    champs = data.model_dump(exclude_unset=True)
    if "transparence_comptes" in champs:
        valeur = (champs["transparence_comptes"] or "").strip()
        if valeur not in ("prive", "partage"):
            raise HTTPException(422, "Transparence des comptes : valeur attendue « prive » ou « partage ».")
        champs["transparence_comptes"] = valeur
    ancien = copro.transparence_comptes or "prive"
    for field, value in champs.items():
        setattr(copro, field, value)
    # Changement de visibilité des comptes des copropriétaires : audité (qui, quand, avant/après).
    if "transparence_comptes" in champs and champs["transparence_comptes"] != ancien:
        audit.enregistrer(db, "transparence_comptes", user=user, copro_id=copro.id,
                          detail=f"{ancien} → {champs['transparence_comptes']}", request=request)
    db.commit()
    db.refresh(copro)
    return copro
