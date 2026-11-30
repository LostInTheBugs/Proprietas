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
from app.services import emailer, sondage_ag


def run_rappels_ag(db: Session, maintenant: datetime | None = None) -> dict:
    """Envoie les convocations automatiques des AG à venir.

    Retour : {"ag_rappel": n, "convocations": n, "sans_email": n, "erreurs": [...]}
    """
    maintenant = maintenant or datetime.now()
    stats = {"ag_rappel": 0, "convocations": 0, "sans_email": 0, "erreurs": []}
    ags = (db.query(AG)
           .filter(AG.date.isnot(None), AG.date >= maintenant.date(), AG.rappel_jours > 0,
                   AG.convocation_envoyee == False)  # noqa: E712
           .all())
    for ag in ags:
        date_rappel = ag.date - timedelta(days=ag.rappel_jours)
        if maintenant.date() < date_rappel:
            continue  # pas encore le moment
        copro = db.query(Copropriete).filter(Copropriete.id == ag.copropriete_id).first()
        if not copro:
            continue
        syndic_nom = "Le syndic"
        syndic = (db.query(User).filter(User.copropriete_id == copro.id, User.role == "syndic").first())
        if syndic and syndic.nom:
            syndic_nom = syndic.nom
        res = envoyer_convocations(db, ag, copro, syndic_nom, marquer_envoyee=True)
        stats["ag_rappel"] += 1
        stats["convocations"] += res.envoyes
        stats["sans_email"] += res.sans_email
        stats["erreurs"].extend(res.erreurs)
    return stats


def run_rappels_sondage(db: Session, maintenant: datetime | None = None) -> dict:
    """Rappel automatique au syndic quand la date limite d'un sondage est passée et qu'il est encore ouvert.

    Un seul envoi par sondage (anti-doublon via ag_sondages.rappel_syndic_envoye_le). L'e-mail rappelle de
    choisir le début, avec le meilleur début calculé et un lien vers l'AG.

    Retour : {"sondages": n, "envoyes": n, "sans_email": n, "erreurs": [...]}
    """
    maintenant = maintenant or datetime.now()
    stats = {"sondages": 0, "envoyes": 0, "sans_email": 0, "erreurs": []}
    sondages = (db.query(AgSondage)
                .filter(AgSondage.statut == "ouvert", AgSondage.date_limite <= maintenant,
                        AgSondage.rappel_syndic_envoye_le.is_(None))
                .all())
    for sondage in sondages:
        ag = db.get(AG, sondage.ag_id)
        copro = db.get(Copropriete, ag.copropriete_id) if ag is not None else None
        if ag is None or copro is None:
            continue
        syndic = db.query(User).filter(User.copropriete_id == copro.id, User.role == "syndic").first()
        if syndic is None or not (syndic.email or "").strip():
            stats["sans_email"] += 1
            continue
        meilleur = sondage_ag.meilleur_debut(db, ag)
        try:
            emailer.envoyer_email(
                copro, syndic.email,
                emailer.rappel_sondage_syndic_sujet(copro, ag),
                emailer.rappel_sondage_syndic_texte(copro, ag, syndic.prenom or "", meilleur),
            )
        except emailer.EmailError as e:
            stats["erreurs"].append(f"{copro.nom}: {e}")
            continue
        sondage.rappel_syndic_envoye_le = maintenant
        detail = (f"Sondage du {sondage.date_limite:%d/%m/%Y %H:%M} : "
                  f"meilleur début {meilleur.debut:%d/%m/%Y %H:%M}" if meilleur is not None
                  else f"Sondage du {sondage.date_limite:%d/%m/%Y %H:%M} : aucune disponibilité")
        audit.enregistrer(db, "sondage_rappel_syndic_envoye", copro_id=copro.id, detail=detail)
        stats["sondages"] += 1
        stats["envoyes"] += 1
    db.commit()
    return stats
