"""Lance un service FastAPI SciLens choisi par SCILENS_APP_MODULE.

Point d'entrée par défaut de l'image backend, utilisé par Azure Container Apps.
Compose et Kubernetes peuvent continuer à préciser leur commande uvicorn.
"""
from __future__ import annotations

import os

import uvicorn


def main() -> None:
    module = os.environ.get("SCILENS_APP_MODULE", "service_gestion.main:app")
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(module, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
