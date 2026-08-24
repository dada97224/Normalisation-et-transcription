"""Connexion SQLite et session SQLAlchemy."""

from collections.abc import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """Classe de base des tables."""


def _url() -> str:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{settings.db_path.as_posix()}"


engine = create_engine(_url(), connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db() -> Generator[Session, None, None]:
    """Fournit une session par requête HTTP."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema() -> None:
    """Ajoute les colonnes manquantes (SQLite create_all n'altère pas les tables)."""
    insp = inspect(engine)
    if "assets" not in insp.get_table_names():
        return
    cols = {c["name"] for c in insp.get_columns("assets")}
    extra = []
    if "proxy_path" not in cols:
        extra.append("ALTER TABLE assets ADD COLUMN proxy_path TEXT")
    if "trackers" not in cols:
        extra.append("ALTER TABLE assets ADD COLUMN trackers TEXT")
    if not extra:
        return
    with engine.begin() as conn:
        for sql in extra:
            conn.execute(text(sql))
