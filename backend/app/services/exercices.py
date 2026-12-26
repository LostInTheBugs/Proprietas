"""Garde unique d'écriture sur les exercices comptables.

Un exercice clôturé ou dont les comptes sont approuvés par l'AG est verrouillé : plus aucune
écriture (mouvement, appel, transfert) ne peut y être créée, modifiée, supprimée ou déplacée.

Règle de date : la date d'une opération appartient à l'année de son exercice. Seule exception,
explicite : un appel de provisions de l'exercice N peut être émis en N−1 (tâche 151 — émission
au 1er du mois précédant la période, jusqu'à 3 mois avant le début de la période).
"""
from datetime import date

from fastapi import HTTPException


def est_verrouille(ex) -> bool:
    return bool(ex is not None and (ex.cloture or ex.comptes_approuves_le is not None))


def exiger_ouvert(ex) -> None:
    """Refuse en 422 toute écriture sur un exercice clôturé ou dont les comptes sont approuvés."""
    if ex is None:
        return
    if ex.cloture and ex.comptes_approuves_le is not None:
        raise HTTPException(422, f"L'exercice {ex.annee} est clôturé et ses comptes sont approuvés.")
    if ex.comptes_approuves_le is not None:
        raise HTTPException(422, f"Les comptes de l'exercice {ex.annee} sont approuvés.")
    if ex.cloture:
        raise HTTPException(422, f"L'exercice {ex.annee} est clôturé.")


def exiger_date_dans_exercice(ex, jour: date, *, provisions: bool = False) -> None:
    """La date d'une opération appartient à l'année de son exercice (422 sinon).

    Exception explicite : un appel de provisions de l'exercice N peut être émis en N−1.
    """
    if jour is None or ex is None or jour.year == ex.annee:
        return
    if provisions and jour.year == ex.annee - 1:
        return
    raise HTTPException(
        422,
        f"La date du {jour:%d/%m/%Y} n'appartient pas à l'exercice {ex.annee} : "
        f"enregistrez l'opération dans l'exercice {jour.year} ou changez la date.",
    )
