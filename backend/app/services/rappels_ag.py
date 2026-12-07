"""Rappel automatique des convocations d'AG (cron).

Le scheduler appelle run_rappels_ag() avec les relances automatiques : pour
chaque AG à venir avec un rappel configuré (rappel_jours > 0) et pas encore
convoquée, la convocation est envoyée à partir du jour J = date_ag − rappel_jours
(une seule fois ; anti-doublon via ag.convocation_envoyee).
"""
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core import audit
from app.models.ag import AG, AgSondage
from app.models.copropriete import Copropriete
from app.models.user import User
from app.routes.ag import envoyer_convocations
from app.services import emailer, envoi_serie, sondage_ag


def run_rappels_ag(db: Session, maintenant: datetime | None = None, fabrique=None) -> dict:
    """Envoie les convocations automatiques des AG à venir.

    Une session courte par AG : la convocation part hors session (`services/envoi_serie.py`).

    Retour : {"ag_rappel": n, "convocations": n, "sans_email": n, "erreurs": [...]}
    """
    maintenant = maintenant or datetime.now()
    fabrique = fabrique or (lambda: envoi_serie.session_courte(db))
    stats = {"ag_rappel": 0, "convocations": 0, "sans_email": 0, "erreurs": []}
    lecture = fabrique()
    try:
        ids = [a.id for a in (lecture.query(AG)
                              .filter(AG.date.isnot(None), AG.date >= maintenant.date(), AG.rappel_jours > 0,
                                      AG.convocation_envoyee == False)  # noqa: E712
                              .all())
               if maintenant.date() >= a.date - timedelta(days=a.rappel_jours)]
    finally:
        lecture.close()
    for ag_id in ids:
        court = fabrique()
        try:
            ag = court.get(AG, ag_id)
            copro = court.query(Copropriete).filter(Copropriete.id == ag.copropriete_id).first() if ag else None
            if not copro:
                continue
            syndic_nom = "Le syndic"
            syndic = (court.query(User).filter(User.copropriete_id == copro.id, User.role == "syndic").first())
            if syndic and syndic.nom:
                syndic_nom = syndic.nom
            res = envoyer_convocations(court, ag, copro, syndic_nom, marquer_envoyee=True)
            stats["ag_rappel"] += 1
            stats["convocations"] += res.envoyes
            stats["sans_email"] += res.sans_email
            stats["erreurs"].extend(res.erreurs)
        except Exception:
            court.rollback()
            raise
        finally:
            court.close()
    return stats


DELAI_RELANCE_AUTO = timedelta(hours=48)       # relance automatique : 48 h avant la date limite
DELAI_APRES_ENVOI = timedelta(hours=24)        # pas si l'invitation ou une relance manuelle est toute récente


def run_relances_sondage(db: Session, maintenant: datetime | None = None, fabrique=None) -> dict:
    """Relance automatique des copropriétaires sans disponibilité saisie, 48 h avant la date limite (demande de
    Fred, 07/12/2026).

    Une seule fois par date limite (`ag_sondages.relance_auto_envoyee_le`, remise à vide quand la date limite
    change). Seulement pour un sondage ouvert dont l'invitation est partie depuis au moins 24 h, sans relance
    manuelle dans les 24 dernières heures. Le sondage est marqué avant l'envoi : un échec n'est pas réessayé (il
    est tracé), et un sondage où tout le monde a répondu n'est plus examiné.

    Retour : {"sondages": n, "envoyes": n, "erreurs": [...]}
    """
    maintenant = maintenant or datetime.now()
    fabrique = fabrique or (lambda: envoi_serie.session_courte(db))
    stats = {"sondages": 0, "envoyes": 0, "erreurs": []}
    lecture = fabrique()
    try:
        ids = [s.id for s in (lecture.query(AgSondage)
                              .filter(AgSondage.statut == "ouvert", AgSondage.date_limite > maintenant,
                                      AgSondage.date_limite <= maintenant + DELAI_RELANCE_AUTO,
                                      AgSondage.relance_auto_envoyee_le.is_(None),
                                      AgSondage.invitation_envoyee_le.isnot(None),
                                      AgSondage.invitation_envoyee_le <= maintenant - DELAI_APRES_ENVOI)
                              .all())
               if s.relance_envoyee_le is None or s.relance_envoyee_le <= maintenant - DELAI_APRES_ENVOI]
    finally:
        lecture.close()
    for sondage_id in ids:
        court = fabrique()
        try:
            sondage = court.get(AgSondage, sondage_id)
            ag = court.get(AG, sondage.ag_id) if sondage is not None else None
            copro = court.get(Copropriete, ag.copropriete_id) if ag is not None else None
            if ag is None or copro is None:
                continue
            sondage.relance_auto_envoyee_le = maintenant
            court.commit()
            avec, _ = sondage_ag.destinataires(court, ag, relance=True)
            if not avec:
                continue
            syndic = court.query(User).filter(User.copropriete_id == copro.id, User.role == "syndic").first()
            nom = (syndic.nom if syndic is not None else "") or "Le syndic"
            envoyes, erreurs = sondage_ag._envoyer_a(
                court, ag, copro, avec, emailer.sondage_invitation_sujet(copro, ag, relance=True),
                emailer.sondage_invitation_texte(copro, ag, nom, relance=True), "sondage_relance_auto_envoyee",
                champ_date="relance_envoyee_le", maintenant=maintenant)
            stats["envoyes"] += envoyes
            stats["erreurs"] += [f"{copro.nom}: {e}" for e in erreurs]
            if envoyes:
                stats["sondages"] += 1
        finally:
            court.close()
    return stats


def run_rappels_sondage(db: Session, maintenant: datetime | None = None, fabrique=None) -> dict:
    """Rappel automatique au syndic quand la date limite d'un sondage est passée et qu'il est encore ouvert.

    Un seul envoi par sondage (anti-doublon via ag_sondages.rappel_syndic_envoye_le). L'e-mail rappelle de
    choisir le début, avec le meilleur début calculé et un lien vers l'AG. Une session courte par
    sondage ; l'envoi passe par `services/envoi_serie.py` et ne tient donc aucune connexion.

    Retour : {"sondages": n, "envoyes": n, "sans_email": n, "erreurs": [...]}
    """
    maintenant = maintenant or datetime.now()
    fabrique = fabrique or (lambda: envoi_serie.session_courte(db))
    stats = {"sondages": 0, "envoyes": 0, "sans_email": 0, "erreurs": []}
    lecture = fabrique()
    try:
        ids = [s.id for s in (lecture.query(AgSondage)
                              .filter(AgSondage.statut == "ouvert", AgSondage.date_limite <= maintenant,
                                      AgSondage.rappel_syndic_envoye_le.is_(None))
                              .all())]
    finally:
        lecture.close()
    for sondage_id in ids:
        court = fabrique()
        try:
            sondage = court.get(AgSondage, sondage_id)
            ag = court.get(AG, sondage.ag_id) if sondage is not None else None
            copro = court.get(Copropriete, ag.copropriete_id) if ag is not None else None
            if ag is None or copro is None:
                continue
            syndic = court.query(User).filter(User.copropriete_id == copro.id, User.role == "syndic").first()
            if syndic is None or not (syndic.email or "").strip():
                stats["sans_email"] += 1
                continue
            meilleur = sondage_ag.meilleur_debut(court, ag)
            courriel = envoi_serie.Courriel(
                destinataire=envoi_serie.Destinataire(
                    syndic.id, f"{syndic.prenom or ''} {syndic.nom or ''}".strip(), syndic.email),
                sujet=emailer.rappel_sondage_syndic_sujet(copro, ag),
                corps=emailer.rappel_sondage_syndic_texte(copro, ag, syndic.prenom or "", meilleur),
            )
            expedition = envoi_serie.expedition_de(copro)
            detail = (f"Sondage du {sondage.date_limite:%d/%m/%Y %H:%M} : "
                      f"meilleur début {meilleur.debut:%d/%m/%Y %H:%M}" if meilleur is not None
                      else f"Sondage du {sondage.date_limite:%d/%m/%Y %H:%M} : aucune disponibilité")
            contexte = {"sondage": sondage_id, "detail": detail,
                        "copro_id": copro.id, "copro_nom": copro.nom}

            def charger(_session, courriel=courriel, expedition=expedition, contexte=contexte):
                return envoi_serie.Preparation(expedition=expedition, courriels=[courriel], contexte=contexte)

            def enregistrer(session, preparation, envois):
                if envois and envois[0].statut == "envoye":
                    marque = session.get(AgSondage, preparation.contexte["sondage"])
                    if marque is not None:
                        marque.rappel_syndic_envoye_le = maintenant
                    audit.enregistrer(session, "sondage_rappel_syndic_envoye",
                                      copro_id=preparation.contexte["copro_id"],
                                      detail=preparation.contexte["detail"])
                    return {"envoyes": 1, "erreurs": []}
                return {"envoyes": 0,
                        "erreurs": [f"{preparation.contexte['copro_nom']}: {envois[0].message}"]}

            resultat = envoi_serie.envoyer_en_serie(court, charger, enregistrer, emailer.envoyer_email)
            stats["envoyes"] += resultat["envoyes"]
            stats["erreurs"] += resultat["erreurs"]
            if resultat["envoyes"]:
                stats["sondages"] += 1
        finally:
            court.close()
    return stats
