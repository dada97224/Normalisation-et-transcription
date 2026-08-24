"""Tables SQLite : assets, jobs, transcript, extraits, exports."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class Asset(Base):
    """Média ingéré (vidéo ou audio), quelle que soit la source."""

    __tablename__ = "assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(500), default="Sans titre")
    kind: Mapped[str] = mapped_column(String(16), default="video")  # video | audio
    source: Mapped[str] = mapped_column(String(16), default="upload")  # upload | url | rss
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_path: Mapped[str] = mapped_column(Text)
    proxy_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    trackers: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON points de tracking
    duration: Mapped[float] = mapped_column(Float, default=0.0)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sample_rate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    integrated_lufs: Mapped[float | None] = mapped_column(Float, nullable=True)
    true_peak: Mapped[float | None] = mapped_column(Float, nullable=True)
    lra: Mapped[float | None] = mapped_column(Float, nullable=True)
    loudness_map: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON
    waveform: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON
    status: Mapped[str] = mapped_column(String(32), default="processing")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    jobs: Mapped[list["Job"]] = relationship(back_populates="asset")
    segments: Mapped[list["TranscriptSegment"]] = relationship(back_populates="asset")
    clips: Mapped[list["ClipSuggestion"]] = relationship(back_populates="asset")
    exports: Mapped[list["Export"]] = relationship(back_populates="asset")


class Job(Base):
    """Tâche asynchrone (ingest, analyse, nivellement, transcription, export)."""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    asset_id: Mapped[str | None] = mapped_column(ForeignKey("assets.id"), nullable=True)
    type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued|running|done|error
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    asset: Mapped["Asset | None"] = relationship(back_populates="jobs")


class TranscriptSegment(Base):
    """Un segment de parole horodaté."""

    __tablename__ = "transcript_segments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"))
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    text: Mapped[str] = mapped_column(Text)

    asset: Mapped["Asset"] = relationship(back_populates="segments")


class ClipSuggestion(Base):
    """Proposition d'extrait (3–4 par asset)."""

    __tablename__ = "clip_suggestions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"))
    start: Mapped[float] = mapped_column(Float)
    end: Mapped[float] = mapped_column(Float)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    hook: Mapped[str] = mapped_column(String(300), default="")
    excerpt: Mapped[str] = mapped_column(Text, default="")
    thumbnail_path: Mapped[str | None] = mapped_column(Text, nullable=True)

    asset: Mapped["Asset"] = relationship(back_populates="clips")


class Export(Base):
    """Fichier livré (média nivelé ou extrait)."""

    __tablename__ = "exports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"))
    profile_id: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16), default="full")  # full | clip
    path: Mapped[str] = mapped_column(Text)
    extra_paths: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON liste
    clip_start: Mapped[float | None] = mapped_column(Float, nullable=True)
    clip_end: Mapped[float | None] = mapped_column(Float, nullable=True)
    after_lufs: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    asset: Mapped["Asset"] = relationship(back_populates="exports")
