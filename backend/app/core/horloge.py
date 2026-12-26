"""Horloge de l'application : un seul point d'accès à l'heure courante.

Les services qui mémorisent une date (idempotence, journal des échéanciers) passent par
`maintenant()` : un test peut alors simuler le temps en remplaçant `horloge.maintenant`.
"""
from datetime import date, datetime


def maintenant() -> datetime:
    return datetime.now()


def aujourd_hui() -> date:
    return maintenant().date()
