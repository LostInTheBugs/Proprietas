"""Échéanciers par copropriétaire et transparence des comptes (tâche 150).

- `GET /api/echeanciers/*` : échéancier d'un ensemble (provisions, arriérés, travaux), PDF, PDF
  groupé (voie postale), aperçu de l'e-mail, envoi par faux/réel SMTP, historique des envois.
- `GET /api/situation-generale` : tableau « Situation de tous les copropriétaires » (montants seuls,
  jamais d'e-mail, de téléphone ni d'adresse). 403 à un non-syndic tant que la copropriété est en
  mode « Privé » (`coproprietes.transparence_comptes`).
- `GET /api/echeanciers/mon-pdf` : le PDF de ses propres ensembles (copropriétaire connecté).
"""
from datetime import datetime, time, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import audit, horloge
from app.core.database import get_db
from app.core.deps import get_current_user, require_syndic
from app.core.money import arrondi, somme
from app.models.echeancier import EcheancierEnvoi
from app.models.exercice import Exercice
from app.models.lot import Lot
from app.models.user import User
from app.routes.copro import get_or_create_copro
from app.services import echeancier as service
from app.services import echeancier_pdf, emailer, envoi_serie, ensembles, idempotence

router = APIRouter(prefix="/api", tags=["echeanciers"])


class EnvoiIn(BaseModel):
    exercice_id: int
    lot_ids: Optional[List[int]] = None        # None : tous les ensembles
    joindre_situation: bool = False            # tableau « Situation de tous les copropriétaires »
    renvoyer: bool = False                     # « Renvoyer quand même » : ignore l'anti-doublon du jour


def _cle_destinataire(prop) -> tuple:
    """Clé d'un destinataire dans le journal : e-mail (personne + adresse) ou voie postale (nom)."""
    if prop.get("voie_postale"):
        return ("postale", prop.get("nom_complet") or "")
    return ("email", prop.get("id"), (prop.get("email") or "").lower())


def _deja_envoyes_aujourd_hui(db: Session, copro, ex, jour) -> set:
    """Destinataires déjà servis aujourd'hui pour cet exercice (envoi réussi ou voie postale)."""
    debut = datetime.combine(jour, time.min)
    lignes = (db.query(EcheancierEnvoi)
              .filter(EcheancierEnvoi.copropriete_id == copro.id,
                      EcheancierEnvoi.exercice_id == ex.id,
                      EcheancierEnvoi.statut.in_(("envoye", "postale")),
                      EcheancierEnvoi.envoye_le >= debut,
                      EcheancierEnvoi.envoye_le < debut + timedelta(days=1)).all())
    cles = set()
    for l in lignes:
        if l.voie == "postale":
            cles.add(("postale", l.nom or ""))
        else:
            cles.add(("email", l.personne_id, (l.destinataire or "").lower()))
    return cles


def _exercice(db: Session, copro, exercice_id: int) -> Exercice:
    ex = db.get(Exercice, exercice_id)
    if ex is None or ex.copropriete_id != copro.id:
        raise HTTPException(404, "Exercice introuvable")
    return ex


def _principaux(db: Session, copro, lot_ids=None) -> list[Lot]:
    groupes = ensembles.ensembles(db, copro.id)
    if lot_ids is None:
        return [g[0] for g in groupes]
    voulus = set()
    for lid in lot_ids:
        lot = db.get(Lot, lid)
        if lot is not None and lot.copropriete_id == copro.id:
            voulus.add(ensembles.principal(db, lot).id)
    return [g[0] for g in groupes if g[0].id in voulus]


def _lot_ensemble(db: Session, copro, lot_id: int) -> Lot:
    lot = db.get(Lot, lot_id)
    if lot is None or lot.copropriete_id != copro.id:
        raise HTTPException(404, "Lot introuvable")
    return ensembles.principal(db, lot)


def _situation(db: Session, copro, ex) -> dict:
    """Tableau des copropriétaires : nom, lots et montants de l'exercice, rien d'autre."""
    lignes = []
    for p in _principaux(db, copro):
        e = service.echeancier(db, copro, ex, p)
        prop = e["ensemble"]["proprietaire"]
        statut, label = service.statut_ensemble(e)
        lignes.append({
            "nom": prop["nom_complet"] if prop else e["ensemble"]["libelle"],
            "lots": [x["numero"] for x in e["ensemble"]["lots"]],
            "appele": e["totaux"]["appele"], "regle": e["totaux"]["regle"],
            "reste": e["totaux"]["reste"], "arrieres": e["reste_arrieres"],
            "statut": statut, "statut_label": label,
        })
    totaux = {k: arrondi(somme(l[k] for l in lignes)) for k in ("appele", "regle", "reste", "arrieres")}
    return {"exercice": ex.annee, "exercice_id": ex.id, "lignes": lignes, "totaux": totaux}


def _pdf_response(buf, nom: str, inline: bool = False) -> Response:
    disposition = "inline" if inline else "attachment"
    return Response(buf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'{disposition}; filename="{nom}"'})


@router.get("/echeanciers/destinataires")
def destinataires(exercice_id: int, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Ensembles de la copropriété, avec le copropriétaire et son mode d'envoi (aperçu de l'envoi)."""
    copro = get_or_create_copro(db, user)
    ex = _exercice(db, copro, exercice_id)
    out = []
    for p in _principaux(db, copro):
        e = service.echeancier(db, copro, ex, p)
        prop = e["ensemble"]["proprietaire"] or {}
        out.append({
            "lot_id": p.id, "ensemble": e["ensemble"]["libelle"],
            "nom": prop.get("nom_complet", ""), "email": prop.get("email", ""),
            "adresse": prop.get("adresse", ""), "voie_postale": bool(prop.get("voie_postale")),
            "appele": e["totaux"]["appele"], "reste": e["totaux"]["reste"],
            "arrieres": e["reste_arrieres"],
        })
    return out


@router.get("/echeanciers/apercu")
def apercu(exercice_id: int, lot_id: int, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Aperçu de l'e-mail personnalisé et de l'échéancier de l'ensemble visé."""
    copro = get_or_create_copro(db, user)
    ex = _exercice(db, copro, exercice_id)
    lot = _lot_ensemble(db, copro, lot_id)
    e = service.echeancier(db, copro, ex, lot)
    sujet, corps = service.texte_email(copro, e)
    return {"sujet": sujet, "corps": corps, "nom_pdf": service.nom_pdf(ex, e), "echeancier": e}


@router.get("/echeanciers/pdf")
def echeancier_pdf_route(exercice_id: int, lot_id: int, inline: bool = False,
                         db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    copro = get_or_create_copro(db, user)
    ex = _exercice(db, copro, exercice_id)
    lot = _lot_ensemble(db, copro, lot_id)
    e = service.echeancier(db, copro, ex, lot)
    return _pdf_response(echeancier_pdf.echeancier_pdf(copro, e), service.nom_pdf(ex, e), inline)


@router.get("/echeanciers/pdf-groupe")
def echeancier_pdf_groupe(exercice_id: int, lot_ids: str = "", db: Session = Depends(get_db),
                          user: User = Depends(require_syndic)):
    """PDF groupé pour la voie postale : une page par ensemble."""
    copro = get_or_create_copro(db, user)
    ex = _exercice(db, copro, exercice_id)
    ids = [int(x) for x in lot_ids.split(",") if x.strip().isdigit()] or None
    liste = [service.echeancier(db, copro, ex, p) for p in _principaux(db, copro, ids)]
    if not liste:
        raise HTTPException(404, "Aucun ensemble à imprimer.")
    return _pdf_response(echeancier_pdf.echeanciers_pdf(copro, liste),
                         f"echeanciers-{ex.annee}-a-imprimer.pdf")


@router.get("/echeanciers/mon-pdf")
def mon_echeancier_pdf(exercice_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Échéancier PDF du copropriétaire connecté : ses ensembles seulement."""
    copro = get_or_create_copro(db, user)
    ex = _exercice(db, copro, exercice_id)
    lots = db.query(Lot).filter(Lot.copropriete_id == copro.id, Lot.proprietaire_id == user.id).all()
    principaux = {ensembles.principal(db, l).id: ensembles.principal(db, l) for l in lots}
    if not principaux:
        raise HTTPException(404, "Aucun lot à votre nom dans cette copropriété.")
    liste = [service.echeancier(db, copro, ex, p) for p in sorted(principaux.values(), key=lambda l: l.numero)]
    return _pdf_response(echeancier_pdf.echeanciers_pdf(copro, liste), f"mon-echeancier-{ex.annee}.pdf")


@router.post("/echeanciers/envoyer")
def envoyer_echeanciers(data: EnvoiIn, request: Request, db: Session = Depends(get_db),
                         user: User = Depends(require_syndic)):
    """Envoi des échéanciers : un e-mail personnalisé avec SON PDF par destinataire."""
    copro = get_or_create_copro(db, user)
    deja = idempotence.deja_repondu(db, copro.id, request, "echeanciers")
    if deja is not None:
        return deja
    ex = _exercice(db, copro, data.exercice_id)
    if data.joindre_situation and (copro.transparence_comptes or "prive") != "partage":
        raise HTTPException(422, "Le tableau « Situation de tous les copropriétaires » n'est joint que si la "
                                 "transparence des comptes est sur « Partagé » (Réglages → Transparence des comptes).")
    principaux = _principaux(db, copro, data.lot_ids)
    if not principaux:
        raise HTTPException(422, "Aucun destinataire sélectionné.")
    # Anti-doublon métier : pas de second envoi au même destinataire pour le même exercice le
    # même jour, sauf « Renvoyer quand même » coché par l'utilisateur.
    deja_le_jour = set() if data.renvoyer else _deja_envoyes_aujourd_hui(db, copro, ex, horloge.aujourd_hui())
    restants, deja_envoyes = [], []
    for lot in principaux:
        prop = service.echeancier(db, copro, ex, lot)["ensemble"]["proprietaire"]
        if prop is not None and _cle_destinataire(prop) in deja_le_jour:
            deja_envoyes.append({"nom": prop["nom_complet"], "lot_id": lot.id})
            continue
        restants.append(lot)
    if not restants:
        return {"nb_envoyes": 0, "nb_erreurs": 0, "erreurs": [], "postaux": [], "sans_email": [],
                "deja_envoyes": deja_envoyes, "nb_deja_envoyes": len(deja_envoyes),
                "pdf_groupe": f"/api/echeanciers/pdf-groupe?exercice_id={ex.id}"}
    principaux = restants
    acteur = envoi_serie.acteur_de(user)

    def charger(session):
        situation = None
        if data.joindre_situation:
            s = _situation(session, copro, ex)
            situation = echeancier_pdf.situation_pdf(copro, ex.annee, s["lignes"]).getvalue()
        courriels, postaux, sans_email = [], [], []
        for lot in principaux:
            e = service.echeancier(session, copro, ex, lot)
            prop = e["ensemble"]["proprietaire"]
            nom = prop["nom_complet"] if prop else e["ensemble"]["libelle"]
            if prop is None or not prop["email"]:
                sans_email.append({"nom": nom, "motif": "aucune adresse e-mail"})
                continue
            if prop["voie_postale"]:
                postaux.append({"nom": nom, "lot_id": lot.id, "motif": "voie postale : à imprimer (PDF groupé)"})
                continue
            pdf = echeancier_pdf.echeancier_pdf(copro, e).getvalue()
            sujet, corps = service.texte_email(copro, e)
            pieces = ((service.nom_pdf(ex, e), pdf, "application/pdf"),)
            if situation is not None:
                pieces += ((f"situation-coproprietaires-{ex.annee}.pdf", situation, "application/pdf"),)
            courriels.append(envoi_serie.Courriel(
                destinataire=envoi_serie.Destinataire(personne_id=prop["id"], nom=nom, email=prop["email"]),
                sujet=sujet, corps=corps, pieces_jointes=pieces,
                donnees={"nom": nom, "lot_id": lot.id, "voie": "email"}))
        return envoi_serie.Preparation(
            expedition=envoi_serie.expedition_de(copro), courriels=courriels,
            contexte={"copro_id": copro.id, "exercice_id": ex.id, "exercice": ex.annee,
                      "postaux": postaux, "sans_email": sans_email, "deja_envoyes": deja_envoyes,
                      "avec_situation": bool(data.joindre_situation)})

    def envoyer(expedition, destinataire, sujet, corps, pieces=None):
        emailer.envoyer_email(expedition, destinataire, sujet, corps, pieces)

    def enregistrer(session, preparation, envois):
        ctx = preparation.contexte
        for envoi in envois:
            d = envoi.courriel.donnees
            session.add(EcheancierEnvoi(
                copropriete_id=ctx["copro_id"], exercice_id=ctx["exercice_id"], exercice=ctx["exercice"],
                personne_id=envoi.courriel.destinataire.personne_id, nom=d["nom"],
                destinataire=envoi.courriel.destinataire.email, voie="email",
                statut=envoi.statut, message=envoi.message or "",
                envoye_le=horloge.maintenant(), avec_situation=ctx["avec_situation"]))
        for p in ctx["postaux"]:
            session.add(EcheancierEnvoi(
                copropriete_id=ctx["copro_id"], exercice_id=ctx["exercice_id"], exercice=ctx["exercice"],
                nom=p["nom"], destinataire="", voie="postale", statut="postale",
                message=p["motif"], envoye_le=horloge.maintenant(),
                avec_situation=ctx["avec_situation"]))
        envoyes = [e for e in envois if e.statut == "envoye"]
        erreurs = [{"destinataire": e.courriel.destinataire.email, "message": e.message}
                   for e in envois if e.statut != "envoye"]
        audit.enregistrer(session, "echeanciers_envoyes", user=acteur, copro_id=ctx["copro_id"],
                          detail=f"Exercice {ctx['exercice']} : {len(envoyes)} envoi(s), "
                                 f"{len(erreurs)} erreur(s), {len(ctx['postaux'])} en voie postale",
                          request=request)
        session.flush()
        return {"nb_envoyes": len(envoyes), "nb_erreurs": len(erreurs), "erreurs": erreurs,
                "postaux": ctx["postaux"], "sans_email": ctx["sans_email"],
                "deja_envoyes": ctx.get("deja_envoyes", []),
                "nb_deja_envoyes": len(ctx.get("deja_envoyes", [])),
                "pdf_groupe": f"/api/echeanciers/pdf-groupe?exercice_id={ctx['exercice_id']}"}

    resultat = envoi_serie.envoyer_en_serie(db, charger, enregistrer, envoyer)
    idempotence.memoriser(db, copro.id, request, "echeanciers", resultat)
    return resultat


@router.get("/echeanciers/historique")
def historique(exercice_id: int, db: Session = Depends(get_db), user: User = Depends(require_syndic)):
    """Journal des envois d'échéanciers de l'exercice (date, destinataire, exercice)."""
    copro = get_or_create_copro(db, user)
    ex = _exercice(db, copro, exercice_id)
    lignes = (db.query(EcheancierEnvoi)
              .filter(EcheancierEnvoi.copropriete_id == copro.id, EcheancierEnvoi.exercice_id == ex.id)
              .order_by(EcheancierEnvoi.envoye_le.desc(), EcheancierEnvoi.id.desc()).limit(200).all())
    return [{"id": l.id, "date": l.envoye_le, "nom": l.nom, "destinataire": l.destinataire,
             "voie": l.voie, "statut": l.statut, "message": l.message, "exercice": l.exercice,
             "avec_situation": bool(l.avec_situation)} for l in lignes]


@router.get("/situation-generale")
def situation_generale(exercice_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Tableau « Situation de tous les copropriétaires » — 403 en mode Privé pour un non-syndic."""
    copro = get_or_create_copro(db, user)
    mode = copro.transparence_comptes or "prive"
    if user.role != "syndic" and mode != "partage":
        raise HTTPException(403, "La situation des autres copropriétaires n'est pas partagée par le syndicat "
                                 "(Réglages → Transparence des comptes).")
    ex = _exercice(db, copro, exercice_id)
    s = _situation(db, copro, ex)
    return {**s, "mode": mode}
