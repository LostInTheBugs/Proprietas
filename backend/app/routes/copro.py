from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy import String, Text
from sqlalchemy.orm import Session
from app.core import audit
from app.core.database import get_db
from app.core.deps import get_current_user, require_syndic
from app.models.user import User, UserCopro
from app.models.copropriete import Copropriete
from app.models.mouvement import Mouvement
from app.schemas import CoproOut, CoproUpdate, MouvementOut, TransfertFondsTravauxIn, TresorerieOut
from app.services.two_factor import politique_defaut
from app.services import dossiers as dossiers_service
from app.services import comptes_bancaires, idempotence
from app.services import reprise
from app.services.exercices import exiger_date_dans_exercice, exiger_ouvert
from app.core.money import D, arrondi, somme
from app.models.exercice import Exercice
from datetime import datetime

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
        compte_syndicat_titulaire=copro.compte_syndicat_titulaire or "",
        compte_syndicat_banque=copro.compte_syndicat_banque or "",
        compte_syndicat_bic=copro.compte_syndicat_bic or "",
        fonds_travaux_titulaire=copro.fonds_travaux_titulaire or "",
        fonds_travaux_banque=copro.fonds_travaux_banque or "",
        fonds_travaux_iban=copro.fonds_travaux_iban or "",
        fonds_travaux_bic=copro.fonds_travaux_bic or "",
        fonds_travaux_type=copro.fonds_travaux_type or "",
        fonds_travaux_type_label=comptes_bancaires.type_fonds_travaux_label(copro),
        fonds_travaux_versement=comptes_bancaires.mode_versement(copro),
        compte_bancaire_modifie_le=copro.compte_bancaire_modifie_le,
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
    # Tâche 158 (point 3) : un champ TEXTE envoyé à null devient "" — sinon NULL était écrit en
    # base et la sérialisation de la réponse (puis tout GET /api/copro) faisait 500. Un champ texte
    # obligatoire (non nullable, sans valeur par défaut : `nom`) est refusé 422 clair. Colonnes
    # reconnues par le type et les contraintes SQLAlchemy du modèle : aucune liste à tenir à jour.
    colonnes = Copropriete.__table__.columns
    for champ, valeur in list(champs.items()):
        colonne = colonnes.get(champ)
        if valeur is None and colonne is not None and isinstance(colonne.type, (String, Text)):
            if not colonne.nullable and colonne.default is None and colonne.server_default is None:
                libelle = LIBELLES_OBLIGATOIRES.get(champ, f"Le champ « {champ} »")
                raise HTTPException(422, f"{libelle} ne peut pas être nul : envoyez une chaîne vide.")
            champs[champ] = ""
    if "transparence_comptes" in champs:
        valeur = (champs["transparence_comptes"] or "").strip()
        if valeur not in ("prive", "partage"):
            raise HTTPException(422, "Transparence des comptes : valeur attendue « prive » ou « partage ».")
        champs["transparence_comptes"] = valeur
    # Comptes bancaires (tâche 153) : IBAN (clé mod 97) et BIC validés côté serveur, 422 clair.
    # Tâche 158 (point 4) : SEULEMENT s'ils sont modifiés (valeur normalisée différente de celle
    # en base). Un ancien IBAN non conforme resté en base ne bloque plus l'enregistrement de la
    # ville ni des autres champs ; inchangé, il n'est ni revalidé, ni réécrit, ni audité.
    for champ, (libelle, genre) in CHAMPS_BANCAIRES_CONTROLES.items():
        if champ not in champs:
            continue
        envoi = "" if champs[champ] is None else str(champs[champ])
        stocke = getattr(copro, champ) or ""
        if _normaliser_bancaire(envoi) == _normaliser_bancaire(stocke):
            champs.pop(champ)
            continue
        try:
            if genre == "iban":
                comptes_bancaires.valider_iban(envoi, libelle)
                champs[champ] = (comptes_bancaires.formater_iban(envoi)
                                 if envoi.strip() else "")
            else:
                champs[champ] = comptes_bancaires.valider_bic(envoi, libelle)
        except ValueError as e:
            raise HTTPException(422, str(e))
    if "fonds_travaux_type" in champs:
        valeur = (champs["fonds_travaux_type"] or "").strip()
        if valeur and valeur not in comptes_bancaires.TYPES_FONDS_TRAVAUX:
            raise HTTPException(422, "Type de compte du fonds de travaux inconnu : "
                                     + ", ".join(comptes_bancaires.TYPES_FONDS_TRAVAUX) + " (ou vide).")
        champs["fonds_travaux_type"] = valeur
    if "fonds_travaux_versement" in champs:
        valeur = (champs["fonds_travaux_versement"] or "").strip()
        if valeur and valeur not in comptes_bancaires.MODES_VERSEMENT:
            raise HTTPException(422, "Versement du fonds de travaux : valeurs acceptées « direct », "
                                     "« syndicat » ou vide (défaut selon le type de compte).")
        champs["fonds_travaux_versement"] = valeur
    ancien = copro.transparence_comptes or "prive"
    anciens_bancaires = {c: (getattr(copro, c) or "") for c in CHAMPS_BANCAIRES_AUDITES}
    for field, value in champs.items():
        setattr(copro, field, value)
    # Changement de visibilité des comptes des copropriétaires : audité (qui, quand, avant/après).
    if "transparence_comptes" in champs and champs["transparence_comptes"] != ancien:
        audit.enregistrer(db, "transparence_comptes", user=user, copro_id=copro.id,
                          detail=f"{ancien} → {champs['transparence_comptes']}", request=request)
    # Fraude au changement d'IBAN : toute modification d'un IBAN ou d'un BIC est AUDITÉE (ancienne et
    # nouvelle valeur) et datée ; les documents suivants portent un avertissement pendant 30 jours.
    # Tâche 163 (lot G) : le titulaire et la banque de chaque compte figurent au journal d'audit,
    # comme l'IBAN et le BIC. Une PREMIÈRE SAISIE (le champ était vide : aucune valeur précédente)
    # est auditée mais n'est pas un changement de coordonnées : pas d'avertissement « changement
    # récent » dans les documents (`compte_bancaire_modifie_le` n'est pas posé).
    modifies = [c for c in CHAMPS_BANCAIRES_AUDITES
                if anciens_bancaires[c] != (getattr(copro, c) or "")]
    changements = [f"{LIBELLES_BANCAIRES_AUDITES[c]} : « {anciens_bancaires[c]} » → « {getattr(copro, c) or ''} »"
                   for c in modifies]
    if changements:
        if any(anciens_bancaires[c] for c in modifies):
            copro.compte_bancaire_modifie_le = datetime.now()
        audit.enregistrer(db, "coordonnees_bancaires", user=user, copro_id=copro.id,
                          detail="Coordonnées bancaires — " + " ; ".join(changements), request=request)
    # Validation de la réponse AVANT le commit : si l'état relu n'est pas sérialisable, rien
    # n'est enregistré (auparavant la ResponseValidationError arrivait APRÈS le commit et le PUT
    # en 500 laissait la valeur en base).
    try:
        db.flush()
        sortie = CoproOut.model_validate(copro)
    except ValidationError as e:
        db.rollback()
        details = "; ".join(f"{'.'.join(str(x) for x in err['loc']) or 'copropriété'} : {err['msg']}"
                            for err in e.errors()[:3])
        raise HTTPException(422, f"Réglages refusés, rien n'a été enregistré ({details}).")
    db.commit()
    return sortie


# Champs des comptes bancaires contrôlés à l'enregistrement (libellé affiché, genre de contrôle).
CHAMPS_BANCAIRES_CONTROLES = {
    "compte_bancaire_separe": ("IBAN du compte du syndicat", "iban"),
    "compte_syndicat_bic": ("BIC du compte du syndicat", "bic"),
    "fonds_travaux_iban": ("IBAN du compte du fonds de travaux", "iban"),
    "fonds_travaux_bic": ("BIC du compte du fonds de travaux", "bic"),
}
# Champs portés au journal d'audit « coordonnées bancaires » : les IBAN et BIC contrôlés, PLUS le
# titulaire et la banque de chaque compte (un changement de titulaire est un vecteur de fraude au
# virement aussi classique qu'un changement d'IBAN).
LIBELLES_BANCAIRES_AUDITES = {
    **{champ: libelle for champ, (libelle, _genre) in CHAMPS_BANCAIRES_CONTROLES.items()},
    "compte_syndicat_titulaire": "Titulaire du compte du syndicat",
    "compte_syndicat_banque": "Banque du compte du syndicat",
    "fonds_travaux_titulaire": "Titulaire du compte du fonds de travaux",
    "fonds_travaux_banque": "Banque du compte du fonds de travaux",
}
CHAMPS_BANCAIRES_AUDITES = tuple(LIBELLES_BANCAIRES_AUDITES)
# Champs texte obligatoires de Copropriete : un null est refusé 422 (libellé du message).
LIBELLES_OBLIGATOIRES = {
    "nom": "Le nom de la copropriété",
    "jitsi_url": "Le serveur Jitsi",
}


def _normaliser_bancaire(valeur) -> str:
    """Comparaison IBAN/BIC avec la valeur en base : sans espaces, en majuscules."""
    return "".join(str(valeur or "").split()).upper()


@router.post("/transfert-fonds-travaux", response_model=MouvementOut)
def transfert_fonds_travaux(
    data: TransfertFondsTravauxIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_syndic),
):
    """Virement interne du compte du syndicat vers le compte du fonds de travaux (choix b, tâche 153).

    Quand les copropriétaires versent le fonds de travaux sur le compte du syndicat, le syndic
    transfère ensuite sur le compte dédié. Un seul mouvement (type « transfert ») débite le compte
    du syndicat et crédite celui du fonds de travaux : il ne touche ni aux comptes des
    copropriétaires (aucun lot, aucun appel) ni à la régularisation des charges.
    """
    copro = get_or_create_copro(db, user)
    deja = idempotence.deja_repondu(db, copro.id, request, "transfert")
    if deja is not None:
        return deja
    if data.montant is None or data.montant <= 0:
        raise HTTPException(422, "Le montant du transfert doit être positif.")
    ex = None
    if data.exercice_id is not None:
        ex = db.query(Exercice).filter(Exercice.id == data.exercice_id,
                                       Exercice.copropriete_id == copro.id).first()
        if ex is None:
            raise HTTPException(422, "Cet exercice n'appartient pas à la copropriété.")
    else:
        ex = db.query(Exercice).filter(Exercice.copropriete_id == copro.id,
                                       Exercice.annee == data.date.year).first()
        if ex is None:
            raise HTTPException(422, f"Créez l'exercice {data.date.year} avant d'enregistrer ce transfert.")
    exiger_ouvert(ex)
    exiger_date_dans_exercice(ex, data.date)
    m = Mouvement(copropriete_id=copro.id, exercice_id=ex.id, date=data.date,
                  libelle=(data.libelle or "").strip() or comptes_bancaires.LIBELLE_TRANSFERT,
                  type=comptes_bancaires.TYPE_TRANSFERT, categorie=comptes_bancaires.CATEGORIE_TRANSFERT,
                  montant=arrondi(data.montant), hors_banque=False)
    db.add(m)
    db.flush()
    audit.enregistrer(db, "transfert_fonds_travaux", user=user, copro_id=copro.id, request=request,
                      detail=f"Transfert #{m.id} : {m.montant} € du compte du syndicat vers le compte du fonds de travaux")
    db.commit()
    db.refresh(m)
    reponse = MouvementOut.model_validate(m).model_dump(mode="json")
    idempotence.memoriser(db, copro.id, request, "transfert", reponse)
    return reponse
