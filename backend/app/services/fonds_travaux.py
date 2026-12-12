"""Règles du fonds de travaux applicables à un exercice donné.

« Fonds de travaux depuis l'exercice » (coproprietes.fonds_travaux_depuis) : année de mise en
place du fonds. Vide (NULL) = comportement historique, toutes les années. Pour un exercice
antérieur, aucune cotisation n'est due ni manquante ; les appels déjà émis et les encaissements
existants ne sont jamais modifiés (ils restent comptés comme appelés).
"""
from decimal import Decimal

from app.core.money import D


def taux_fonds_travaux(copro, annee: int) -> Decimal:
    """Taux de cotisation au fonds de travaux pour l'exercice `annee` (0 avant l'année de mise en place)."""
    if copro is None or not copro.fonds_travaux_actif:
        return D(0)
    depuis = getattr(copro, "fonds_travaux_depuis", None)
    if depuis is not None and annee < depuis:
        return D(0)
    return D(copro.fonds_travaux_taux_pct or 0)
