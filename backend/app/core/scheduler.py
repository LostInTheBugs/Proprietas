"""Planificateur de tâches de fond (APScheduler, 1 seul process uvicorn)."""
import logging
import random
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.core.database import SessionLocal
from app.services.envoi_serie import session_courte
from app.services.relance_auto import run_relances_auto
from app.services.rappels_ag import run_rappels_ag, run_rappels_sondage, run_relances_sondage

log = logging.getLogger("uvicorn.error")

_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        return
    _scheduler = BackgroundScheduler(timezone="Europe/Paris")
    _scheduler.add_job(
        _tick_relances,
        IntervalTrigger(minutes=30, start_date=None),
        id="relances_auto",
        max_instances=1,
        coalesce=True,
    )
    # Vérification des mises à jour : toutes les 10 min, la cadence réelle (1 h par défaut)
    # est gérée par updates.tick(). Premier passage décalé de 1 à 5 min (jitter) : le
    # démarrage n'attend jamais GitHub, et plusieurs instances ne l'interrogent pas ensemble.
    _scheduler.add_job(
        _tick_updates,
        IntervalTrigger(minutes=10,
                        start_date=datetime.now() + timedelta(seconds=random.randint(60, 300))),
        id="updates",
        max_instances=1,
        coalesce=True,
    )
    # Purge RGPD des journaux (durée COPRO_RETENTION_JOURNAL_MOIS) : une fois par jour.
    _scheduler.add_job(
        _tick_retention,
        IntervalTrigger(hours=24, start_date=datetime.now() + timedelta(minutes=10)),
        id="retention",
        max_instances=1,
        coalesce=True,
    )
    # Dépôts faits pendant une panne du drive (option COPRO_DRIVE_ATTENTE_MO) : rangés dès son retour.
    _scheduler.add_job(
        _tick_drive_attente,
        IntervalTrigger(minutes=5, start_date=datetime.now() + timedelta(minutes=1)),
        id="drive_attente",
        max_instances=1,
        coalesce=True,
    )
    # Supervision : relevé de l'état du serveur et de l'activité, toutes les 5 minutes.
    _scheduler.add_job(
        _tick_supervision,
        IntervalTrigger(minutes=5),
        id="supervision",
        max_instances=1,
        coalesce=True,
    )
    _scheduler.start()
    log.info("Scheduler démarré (relances auto toutes les 30 min, purge des journaux quotidienne)")


def _tick_drive_attente() -> None:
    from app.services.drive_fichiers import run_ranger_en_attente
    db = SessionLocal()
    try:
        # Une session courte par copropriété et par fichier ; le transfert se fait sans session.
        run_ranger_en_attente(db, fabrique=lambda: session_courte(db))
    except Exception:
        log.exception("Erreur pendant le rangement des dépôts en attente du drive")
    finally:
        db.close()


def _tick_supervision() -> None:
    from app.services.alertes_serveur import verifier
    from app.services.supervision import releve
    db = SessionLocal()
    try:
        # Relevé et alertes : deux unités de travail, deux sessions courtes (les alertes
        # rendent leur connexion pendant les envois SMTP).
        court = session_courte(db)
        try:
            releve(court)
        finally:
            court.close()
        court = session_courte(db)
        try:
            bilan = verifier(court)
        finally:
            court.close()
        if any(bilan.values()):
            log.info("Supervision : %s", bilan)
    except Exception:
        log.exception("Erreur pendant le relevé de supervision")
    finally:
        db.close()


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        log.info("Scheduler arrêté")


def _tick_relances() -> None:
    db = SessionLocal()                      # session de base : elle ne sert qu'à créer les sessions courtes
    fabrique = lambda: session_courte(db)    # noqa: E731
    try:
        # Chaque service ouvre une session courte par unité de travail (copropriété, AG, sondage,
        # sauvegarde) et la referme : aucun travail réseau ne tient de connexion au pool.
        stats = run_relances_auto(db, fabrique=fabrique)
        if stats["copros"] > 0 or stats["envoyes"] > 0:
            log.info("Relances auto : %s", stats)
        from app.services.plans_reglement import run_rappels_plans
        stats_plans = run_rappels_plans(db, fabrique=fabrique)
        if stats_plans["envoyes"] or stats_plans["erreurs"]:
            log.info("Rappels des plans de règlement : %s", stats_plans)
        stats_ag = run_rappels_ag(db, fabrique=fabrique)
        if stats_ag["ag_rappel"] > 0:
            log.info("Rappels AG : %s", stats_ag)
        stats_relance = run_relances_sondage(db, fabrique=fabrique)
        if stats_relance["envoyes"] > 0 or stats_relance["erreurs"]:
            log.info("Relances automatiques de sondage : %s", stats_relance)
        stats_sondage = run_rappels_sondage(db, fabrique=fabrique)
        if stats_sondage["envoyes"] > 0 or stats_sondage["erreurs"]:
            log.info("Rappels de sondage : %s", stats_sondage)
        from app.services.factures import run_rappels
        stats_factures = run_rappels(db)
        if stats_factures["avant"] or stats_factures["retard"]:
            log.info("Rappels des factures à payer : %s", stats_factures)
        from app.services.drive_sauvegarde import run_sauvegardes_drive
        stats_drive = run_sauvegardes_drive(db, fabrique=fabrique)
        if stats_drive["sauvegardes"] or stats_drive["echecs"]:
            log.info("Sauvegardes sur le drive : %s", stats_drive)
    except Exception:
        log.exception("Erreur pendant les tâches automatiques")
    finally:
        db.close()


def _tick_retention() -> None:
    from app.services.retention import purger_journaux
    db = SessionLocal()
    try:
        stats = purger_journaux(db)
        if stats["audit"] or stats["connexions"]:
            log.info("Purge RGPD des journaux : %s", stats)
    except Exception:
        log.exception("Erreur pendant la purge des journaux")
    finally:
        db.close()


def _tick_updates() -> None:
    from app.services.updates import tick
    try:
        tick()
    except Exception:
        log.exception("Erreur pendant la vérification des mises à jour")
