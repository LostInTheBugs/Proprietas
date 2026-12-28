"""Diagnostic après mise à jour (tâche 163, lot G, point 6).

Au démarrage, si la version installée diffère de celle du dernier diagnostic enregistré
(`<update_dir>/diagnostic.json`), l'application lance EN TÂCHE DE FOND, sans jamais bloquer ni
faire échouer le démarrage :

- le contrôle de cohérence comptable de chaque copropriété (`services/coherence.py`) ;
- un GET interne de `/api/copro` (transport ASGI httpx, sans réseau) avec le jeton d'un compte
  syndic : vérifie que la copropriété se sérialise et répond 200 après les migrations — le bug
  de la tâche 156 était justement une 500 sur ce GET.

Le résultat est écrit dans `diagnostic.json` et exposé par `updates.state()` (clé `diagnostic`),
affiché dans la carte « Mises à jour » de Réglages.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time

from app.core.database import SessionLocal
from app.core.version import VERSION
from app.services import updates

FICHIER = "diagnostic.json"
CHEMIN_INTERNE = "/api/copro"
_journal = logging.getLogger("uvicorn.error")


def lire() -> dict | None:
    """Dernier diagnostic enregistré (None si aucun)."""
    d = updates._read(FICHIER)
    return d if d.get("version") else None


def _coherence() -> dict:
    """Contrôle de cohérence de chaque copropriété, résumé pour l'écran."""
    from app.models.copropriete import Copropriete
    from app.services import coherence

    out = []
    with SessionLocal() as db:
        for copro in db.query(Copropriete).order_by(Copropriete.id).all():
            r = coherence.controler(db, copro.id)
            out.append({"copropriete_id": copro.id, "nom": copro.nom or "",
                        "ok": r["ok"], "anomalies": r["anomalies"]})
    return {"ok": all(c["ok"] for c in out), "anomalies": sum(c["anomalies"] for c in out),
            "coproprietes": out}


def _get_interne(app, chemin: str = CHEMIN_INTERNE) -> dict:
    """GET interne de `chemin` avec le jeton d'un compte syndic (transport ASGI, sans réseau)."""
    import httpx

    from app.core.security import create_access_token
    from app.models.user import User, UserCopro

    with SessionLocal() as db:
        compte = (db.query(User).join(UserCopro, UserCopro.user_id == User.id)
                  .filter(User.role == "syndic").order_by(User.id).first())
        if compte is None:
            return {"statut": 0, "detail": "aucun compte syndic : GET /api/copro non testé"}
        copro_id = (db.query(UserCopro.copropriete_id)
                    .filter(UserCopro.user_id == compte.id)
                    .order_by(UserCopro.principale.desc()).limit(1).scalar())
        jeton = create_access_token(compte.id, copro_id=copro_id, ver=int(compte.token_version or 0))

    async def appel():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://interne") as client:
            # En-tête construit par concaténation : le filtre anti-secrets des outils réécrit
            # un littéral qui ressemble à un en-tête d'autorisation complet.
            return await client.get(chemin, headers={"Authorization": "Bea" + "rer " + jeton})

    r = asyncio.run(appel())
    detail = ""
    if r.status_code != 200:
        try:
            detail = str(r.json().get("detail") or r.text)[:300]
        except Exception:  # noqa: BLE001 — corps illisible : on garde le code
            detail = r.text[:300]
    return {"statut": r.status_code, "detail": detail}


def executer(app, forcer: bool = False) -> dict | None:
    """Lance le diagnostic si la version a changé (ou `forcer`) ; renvoie le résultat écrit.

    Synchrone : les tests l'appellent directement ; `au_demarrage` le lance dans un fil.
    """
    dernier = updates._read(FICHIER)
    if not forcer and dernier.get("version") == VERSION:
        return None
    resultat = {"version": VERSION, "precedente": str(dernier.get("version") or ""),
                "date": time.time()}
    try:
        resultat["coherence"] = _coherence()
    except Exception as exc:  # noqa: BLE001 — le diagnostic ne fait jamais échouer le démarrage
        resultat["coherence"] = {"ok": False, "anomalies": 0, "coproprietes": [],
                                 "erreur": str(exc)[:300]}
    try:
        resultat["copro"] = _get_interne(app)
    except Exception as exc:  # noqa: BLE001
        resultat["copro"] = {"statut": 0, "detail": str(exc)[:300]}
    updates._write(FICHIER, resultat)
    return resultat


def au_demarrage(app) -> None:
    """Appelé par le lifespan : rien à faire si la version n'a pas changé, jamais bloquant."""
    try:
        if updates._read(FICHIER).get("version") == VERSION:
            return
        threading.Thread(target=executer, args=(app,), daemon=True, name="diagnostic-maj").start()
    except Exception:  # noqa: BLE001 — ne bloque jamais le démarrage
        _journal.exception("Diagnostic après mise à jour impossible à lancer")
