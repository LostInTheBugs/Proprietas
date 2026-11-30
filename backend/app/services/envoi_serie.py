"""Envois d'e-mails en série sans tenir de connexion à la base pendant le SMTP (issue #125).

Chaque envoi se déroule en trois temps, séparés par des transactions courtes :

1. **lecture** (`charger`) — destinataires, textes et pièces jointes déjà générés, réglages
   d'envoi copiés en données simples ;
2. **envoi** — hors session, sur ces seules données (`envoyer` : SMTP réel ou simulé) ;
3. **enregistrement** (`enregistrer`) — invitations, journal d'audit, dates d'envoi.

Aucun objet ORM ne franchit la phase 1 : un attribut non chargé lèverait
`DetachedInstanceError` une fois la session fermée. La session de l'appelant est
`commit`ée avant les envois, ce qui rend sa connexion au pool ; les écritures de la
phase 3 passent par une nouvelle session courte sur le même moteur.
"""
from dataclasses import dataclass, field
from types import SimpleNamespace

from sqlalchemy.orm import sessionmaker

from app.services import emailer


@dataclass(frozen=True)
class Expedition:
    """Réglages SMTP copiés hors ORM : exactement ce que `emailer.config_smtp` lit sur une copropriété."""
    nom: str
    smtp_host: str = ""
    smtp_port: int | None = None
    smtp_user: str = ""
    smtp_password: str = ""
    email_expediteur: str = ""
    source: str = "copropriete"


def expedition_de(copro) -> Expedition:
    """Copie des réglages d'envoi d'une copropriété, utilisable sans session ouverte."""
    return Expedition(
        nom=copro.nom or "",
        smtp_host=copro.smtp_host or "",
        smtp_port=copro.smtp_port,
        smtp_user=copro.smtp_user or "",
        smtp_password=copro.smtp_password or "",
        email_expediteur=copro.email_expediteur or "",
        source=getattr(copro, "source", "copropriete"),
    )


def acteur_de(user):
    """Identité minimale pour le journal d'audit, lisible hors session (None : envoi automatique)."""
    if user is None:
        return None
    return SimpleNamespace(id=user.id, email=user.email or "", nom=user.nom or "")


@dataclass(frozen=True)
class Destinataire:
    personne_id: int | None
    nom: str
    email: str


@dataclass
class Courriel:
    """Un message prêt à partir : données simples uniquement (pas d'objet ORM)."""
    destinataire: Destinataire
    sujet: str
    corps: str
    pieces_jointes: tuple = ()
    donnees: dict = field(default_factory=dict)   # valeurs propres à la route (jeton, lot, solde…)


@dataclass
class Preparation:
    """Résultat de la phase de lecture : de quoi envoyer, sans toucher à la base."""
    expedition: Expedition
    courriels: list[Courriel]
    contexte: dict = field(default_factory=dict)   # compteurs et identifiants propres à la route


@dataclass(frozen=True)
class Envoi:
    """Résultat d'un envoi : statut « envoye » ou « erreur » (message d'erreur)."""
    courriel: Courriel
    statut: str
    message: str = ""


def session_courte(db):
    """Nouvelle session sur le moteur de la session appelante (en test : le moteur de test).

    Sert aux unités de travail du planificateur : une session par copropriété, par sondage,
    par AG ou par fichier, fermée dès l'unité finie. Elle ne tient aucune connexion tant
    qu'aucune requête n'est lancée et rend la sienne à chaque `commit`.
    """
    return sessionmaker(bind=db.get_bind(), autocommit=False, autoflush=False)()


_session_courte = session_courte      # nom historique, utilisé dans ce module


def envoyer_en_serie(db, charger, enregistrer, envoyer):
    """Déroule un envoi en série en trois transactions courtes.

    - `charger(db)` lit tout ce qu'il faut et renvoie une `Preparation` (données simples) ;
    - `envoyer(expedition, destinataire, sujet, corps[, pieces_jointes])` envoie hors session ;
    - `enregistrer(session, preparation, envois)` écrit invitations, audit et dates d'envoi.

    La connexion de `db` est rendue au pool après la lecture (`commit`) et n'est reprise
    qu'à la phase d'enregistrement, dans une session courte séparée.
    """
    preparation = charger(db)
    db.commit()                      # fin de la lecture : la connexion retourne au pool

    envois = []
    for courriel in preparation.courriels:
        try:
            if courriel.pieces_jointes:
                envoyer(preparation.expedition, courriel.destinataire.email, courriel.sujet,
                        courriel.corps, list(courriel.pieces_jointes))
            else:
                envoyer(preparation.expedition, courriel.destinataire.email, courriel.sujet, courriel.corps)
        except emailer.EmailError as e:
            envois.append(Envoi(courriel, "erreur", str(e)))
        else:
            envois.append(Envoi(courriel, "envoye", ""))

    court = _session_courte(db)
    try:
        resultat = enregistrer(court, preparation, envois)
        court.commit()
        return resultat
    except Exception:
        court.rollback()
        raise
    finally:
        court.close()
