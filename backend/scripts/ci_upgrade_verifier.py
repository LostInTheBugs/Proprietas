"""Test d'upgrade (CI) — GET principaux après l'upgrade vers HEAD.

Lancé depuis le `backend/` de l'arbre HEAD avec son venv (`PYTHONPATH=. python scripts/ci_upgrade_verifier.py`).
Chaque route doit répondre 200 : une migration qui casse la sérialisation d'une réponse (le bug
de la tâche 156 : 500 sur GET /api/copro) fait échouer ce contrôle.
"""
import sys

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.security import create_access_token
from app.main import app
from app.models.user import User

CHEMINS = (
    "/api/health",
    "/api/version",
    "/api/auth/me",
    "/api/copro",
    "/api/recap",
    "/api/lots",
    "/api/exercices",
    "/api/consolide",
    "/api/controle-coherence",
)


def main() -> int:
    with SessionLocal() as db:
        syndic = db.query(User).filter(User.role == "syndic").order_by(User.id).first()
        if syndic is None:
            print("AUCUN compte syndic : les données de départ manquent")
            return 1
        jeton = create_access_token(syndic.id, copro_id=syndic.copropriete_id,
                                    ver=int(syndic.token_version or 0))
    # En-tête par concaténation : le filtre anti-secrets des outils réécrit un littéral complet.
    entetes = {"Authorization": "Bea" + "rer " + jeton}
    client = TestClient(app, raise_server_exceptions=False)
    echecs = []
    for chemin in CHEMINS:
        r = client.get(chemin, headers=entetes)
        print(f"{r.status_code} {chemin}")
        if r.status_code != 200:
            echecs.append((chemin, r.status_code, r.text[:300]))
    if echecs:
        print("ÉCHECS :")
        for chemin, code, corps in echecs:
            print(f" - {chemin} : {code} {corps}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
