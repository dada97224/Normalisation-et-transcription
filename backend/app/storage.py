"""Stockage fichiers locaux (prêt à être remplacé par S3 plus tard)."""

from pathlib import Path
from typing import Protocol

from app.config import settings


class Storage(Protocol):
    """Contrat de stockage : chemins adressés par identifiants."""

    def asset_dir(self, asset_id: str) -> Path: ...


class LocalStorage:
    """Fichiers sous data/uploads et data/exports."""

    def __init__(self) -> None:
        for folder in (settings.uploads_dir, settings.exports_dir, settings.work_dir):
            folder.mkdir(parents=True, exist_ok=True)

    def asset_dir(self, asset_id: str) -> Path:
        path = settings.uploads_dir / asset_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def export_dir(self, asset_id: str) -> Path:
        path = settings.exports_dir / asset_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def work_dir(self, asset_id: str) -> Path:
        path = settings.work_dir / asset_id
        path.mkdir(parents=True, exist_ok=True)
        return path


storage = LocalStorage()
