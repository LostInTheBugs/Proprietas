from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Request
from app.core.money import D, somme
from sqlalchemy.orm import Session
from app.core import audit
from app.core.database import get_db
from app.core.deps import get_current_user, require_syndic
from app.models.user import User
from app.models.lot import Lot
from app.services.soldes import totaux_lot
from app.services import ensembles, envoi_serie
from app.models.relance import Relance
from app.models.copropriete import Copropriete
from app.routes.copro import get_or_create_copro
from app.services.emailer import envoyer_email, relance_texte
from app.schemas import RelanceLotOut, RelanceEnvoiIn, RelanceOut, InvitationsResult

router = APIRouter(prefix="/api/relances", tags=["relances"])


def _etat_lots(db: Session, copro: Copropriete) -> list[dict]:
    """Solde par lot : appels (charges + fonds travaux) − encaissements du lot.

    Lots non séparables : une entrée par ensemble (lot principal + annexes, totaux additionnés),
    rattachée au lot principal ; `libelle` décrit l'ensemble (« Lot 1 (avec lots 12, 25) »).
    Le propriétaire est le compte utilisateur (modèle « zéro fiche »).
    """
    result = []
    for groupe in ensembles.ensembles(db, copro.id):
        lot = groupe[0]
        t = [totaux_lot(db, l) for l in groupe]
        personne = db.query(User).filter(User.id == lot.proprietaire_id).first() if lot.proprietaire_id else None
        result.append({
            "lot": lot,
            "lots": groupe,
            "libelle": ensembles.libelle(groupe),
            "personne": personne,
            "appels_charges": somme(x["appels_charges"] for x in t),
            "appels_fonds": somme(x["appels_fonds"] for x in t),
            "encaisse": somme(x["encaisse"] for x in t),
            "solde": somme(x["solde"] for x in t),
        })
    return result


@router.get("", response_model=list[RelanceLotOut])
def liste_etat(db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """État des impayés par lot (syndic seul : soldes nominatifs de tous les lots)."""
    copro = get_or_create_copro(db, user)
    out = []
    for e in _etat_lots(db, copro):
        p = e["personne"]
        out.append(RelanceLotOut(
            lot_id=e["lot"].id,
            lot_numero=e["lot"].numero,
            personne_id=p.id if p else None,
            personne_nom=f"{p.prenom} {p.nom}".strip() if p else "—",
            personne_email=p.email if p else "",
            appels_charges=e["appels_charges"],
            appels_fonds=e["appels_fonds"],
            encaisse=e["encaisse"],
            solde=e["solde"],
        ))
    return out


def _preparer_relance(copro: Copropriete, e: dict, syndic_nom: str):
    """Relance d'un lot prête à partir (données simples), ou None si le lot n'a pas d'adresse."""
    p = e["personne"]
    if not p or not p.email:
        return None
    libelle = e.get("libelle", f"Lot {e['lot'].numero}")
    corps = relance_texte(
        copro, libelle.removeprefix("Lot "), p.prenom or p.nom,
        e["solde"], e["appels_charges"], e["appels_fonds"], e["encaisse"],
        syndic_nom,
    )
    sujet = f"Rappel de règlement — {libelle.lower()} — {copro.nom}"
    return envoi_serie.Courriel(
        destinataire=envoi_serie.Destinataire(p.id, f"{p.prenom} {p.nom}".strip(), p.email),
        sujet=sujet, corps=corps,
        donnees={"lot_id": e["lot"].id, "libelle": libelle, "solde": e["solde"],
                 "erreur": f"Lot {e['lot'].numero}: {p.prenom} {p.nom}"},
    )


def _enregistrer_relance(session: Session, courriel, envoi, acteur, request, copro_id: int) -> None:
    """Ligne d'historique et entrée d'audit d'une relance (session courte)."""
    session.add(Relance(
        lot_id=courriel.donnees["lot_id"], personne_id=courriel.destinataire.personne_id,
        date_envoi=datetime.now(), statut=envoi.statut,
        montant_du=courriel.donnees["solde"], message=envoi.message,
    ))
    audit.enregistrer(
        session, "relance_envoyee", user=acteur, copro_id=copro_id, request=request,
        detail=(f"{courriel.donnees['libelle']} → {courriel.destinataire.email} "
                f"({'automatique' if acteur is None else 'manuelle'}, {envoi.statut})"),
    )


def envoyer_relance_lot(db: Session, copro: Copropriete, e: dict, syndic_nom: str,
                        acteur: User | None = None, request: Request | None = None) -> str:
    """Envoie la relance d'un lot et journalise (retour : envoye | sans_email | erreur).

    `acteur` = syndic à l'origine de l'envoi manuel ; None pour l'envoi automatique
    (cron) — le journal d'audit distingue les deux.
    """
    courriel = _preparer_relance(copro, e, syndic_nom)
    if courriel is None:
        return "sans_email"
    identite = envoi_serie.acteur_de(acteur)

    def charger(session):
        return envoi_serie.Preparation(expedition=envoi_serie.expedition_de(copro), courriels=[courriel],
                                       contexte={"copro_id": copro.id})

    def enregistrer(session, preparation, envois):
        _enregistrer_relance(session, courriel, envois[0], identite, request, copro.id)
        return envois[0].statut

    return envoi_serie.envoyer_en_serie(db, charger, enregistrer, envoyer_email)


@router.post("/envoyer", response_model=InvitationsResult)
def envoyer_relances(data: RelanceEnvoiIn, request: Request, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Envoie une relance par email aux propriétaires des lots sélectionnés (ceux en retard)."""
    copro = get_or_create_copro(db, user)
    syndic_nom = user.nom or "Le syndic"
    acteur = envoi_serie.acteur_de(user)

    def charger(session):
        lots_par_id = {e["lot"].id: e for e in _etat_lots(session, copro)}
        courriels, sans_email = [], 0
        for lot_id in data.lot_ids:
            e = lots_par_id.get(lot_id)
            if not e or e["solde"] <= D("0.005"):
                continue  # lot inconnu ou sans impayé
            courriel = _preparer_relance(copro, e, syndic_nom)
            if courriel is None:
                sans_email += 1
                continue
            courriels.append(courriel)
        return envoi_serie.Preparation(expedition=envoi_serie.expedition_de(copro), courriels=courriels,
                                       contexte={"sans_email": sans_email, "copro_id": copro.id})

    def enregistrer(session, preparation, envois):
        envoyes, erreurs = 0, []
        for envoi in envois:
            _enregistrer_relance(session, envoi.courriel, envoi, acteur, request,
                                 preparation.contexte["copro_id"])
            if envoi.statut == "envoye":
                envoyes += 1
            else:
                erreurs.append(envoi.courriel.donnees["erreur"])
        return InvitationsResult(envoyes=envoyes, sans_email=preparation.contexte["sans_email"],
                                 erreurs=erreurs)

    return envoi_serie.envoyer_en_serie(db, charger, enregistrer, envoyer_email)


@router.get("/prochaine")
def prochaine(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Prochaine date d'envoi des relances automatiques (null si désactivé)."""
    from app.services.relance_auto import prochaine_relance
    copro = get_or_create_copro(db, user)
    p = prochaine_relance(copro)
    return {"prochaine": p.isoformat() if p else None}


@router.get("/historique", response_model=list[RelanceOut])
def historique(db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Dernières relances envoyées (syndic seul : destinataires et montants dus)."""
    copro = get_or_create_copro(db, user)
    relances = db.query(Relance).join(Lot).filter(
        Lot.copropriete_id == copro.id,
    ).order_by(Relance.date_envoi.desc()).limit(50).all()
    out = []
    for r in relances:
        lot = db.query(Lot).filter(Lot.id == r.lot_id).first()
        p = db.query(User).filter(User.id == r.personne_id).first()
        out.append(RelanceOut(
            id=r.id,
            lot_id=r.lot_id,
            lot_numero=lot.numero if lot else "",
            personne_nom=f"{p.prenom} {p.nom}".strip() if p else "",
            personne_email=p.email if p else "",
            date_envoi=r.date_envoi,
            statut=r.statut,
            montant_du=r.montant_du,
            message=r.message,
        ))
    return out
