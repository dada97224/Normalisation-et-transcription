"""Configuration de l'atelier local (chemins, Whisper, CORS)."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Réglages lus depuis l'environnement ou un fichier .env."""

    model_config = SettingsConfigDict(
        env_file=_BACKEND_ROOT / ".env",
        extra="ignore",
    )

    data_dir: Path = _BACKEND_ROOT / "data"
    whisper_model: str = "large-v3"
    whisper_device: str = "auto"
    whisper_compute: str = ""
    whisper_batch: int = 8
    openai_api_key: str | None = None
    cors_origins: str = "http://localhost:5173"
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def work_dir(self) -> Path:
        return self.data_dir / "work"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "reperes.db"


settings = Settings()
