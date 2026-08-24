"""Routes HTTP de l'atelier."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.domain.profiles import list_profiles
from app.models import Asset, ClipSuggestion, Export, Job, TranscriptSegment
from app.config import settings
from app.services import captions as captions_svc
from app.services import ffmpeg as ff
from app.services.accel import nvenc_available, whisper_runtime
from app.services.clips import search_segments
from app.services.ingest import IngestError, inspect_url
from app.storage import storage
from app.workers import (
    create_job,
    job_export_clip,
    job_import_srt,
    job_ingest_file,
    job_ingest_url,
    job_level,
    job_make_proxy,
    job_transcribe,
    rescore_with_query,
    submit,
)

router = APIRouter(prefix="/api")

ALLOWED_EXT = {
    ".mp4",
    ".mov",
    ".mkv",
    ".webm",
    ".avi",
    ".m4v",
    ".mp3",
    ".wav",
    ".flac",
    ".aac",
    ".m4a",
    ".ogg",
    ".opus",
    ".aiff",
    ".mxf",
    ".mts",
    ".m2ts",
    ".ts",
    ".mpg",
    ".mpeg",
    ".wmv",
}


class UrlBody(BaseModel):
    url: str


class PathBody(BaseModel):
    path: str


class InspectBody(BaseModel):
    url: str


class LevelBody(BaseModel):
    profile_id: str


class TranscribeBody(BaseModel):
    engine: str = "local"
    clip_count: int = 4


class ClipExportBody(BaseModel):
    profile_id: str
    start: float
    end: float
    subtitle_style: str = "none"
    reframe_faces: bool = False
    trackers: list[dict] | None = None


class TrackersBody(BaseModel):
    trackers: list[dict]


class RescoreBody(BaseModel):
    query: str = ""
    clip_count: int = 4


class SegmentEditBody(BaseModel):
    text: str


class ClipBoundsBody(BaseModel):
    start: float
    end: float


@router.get("/health")
def health():
    rt = whisper_runtime()
    return {
        "ok": True,
        "ffmpeg": ff.ffmpeg_available(),
        "nvenc": nvenc_available(),
        "whisper": {
            "device": rt["device"],
            "compute_type": rt["compute_type"],
            "label": rt["label"],
            "model": settings.whisper_model,
        },
    }


@router.get("/subtitle-styles")
def subtitle_styles():
    return captions_svc.list_styles()


@router.get("/profiles")
def profiles():
    return list_profiles()


@router.post("/ingest/inspect")
def ingest_inspect(body: InspectBody):
    try:
        return inspect_url(body.url.strip())
    except IngestError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/assets/upload")
def upload_asset(file: UploadFile = File(...), db: Session = Depends(get_db)):
    suffix = Path(file.filename or "media.bin").suffix.lower()
    if suffix not in ALLOWED_EXT:
        raise HTTPException(400, f"Format non pris en charge ({suffix}).")
    asset = Asset(title=file.filename or "Import", source="upload", original_path="", status="processing")
    db.add(asset)
    db.commit()
    db.refresh(asset)
    dest = storage.asset_dir(asset.id) / (file.filename or f"source{suffix}")
    with dest.open("wb") as handle:
        shutil.copyfileobj(file.file, handle)
    asset.original_path = str(dest)
    db.commit()
    job = create_job(db, "analyze", asset.id)
    submit(job.id, job_ingest_file, asset.id, str(dest))
    return {"asset_id": asset.id, "job_id": job.id}


@router.post("/assets/from-path")
def asset_from_path(body: PathBody, db: Session = Depends(get_db)):
    """Importe un rush déjà sur le disque, sans le recopier (fichiers 10 Go+)."""
    raw = (body.path or "").strip().strip('"').strip("'")
    path = Path(raw).expanduser()
    try:
        path = path.resolve()
    except OSError as exc:
        raise HTTPException(400, f"Chemin illisible : {exc}") from exc
    if not path.is_file():
        raise HTTPException(400, f"Fichier introuvable : {path}")
    suffix = path.suffix.lower()
    if suffix not in ALLOWED_EXT:
        raise HTTPException(400, f"Format non pris en charge ({suffix}).")
    asset = Asset(
        title=path.name,
        source="upload",
        original_path=str(path),
        status="processing",
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    job = create_job(db, "analyze", asset.id)
    submit(job.id, job_ingest_file, asset.id, str(path))
    return {"asset_id": asset.id, "job_id": job.id}


@router.post("/assets/from-url")
def asset_from_url(body: UrlBody, db: Session = Depends(get_db)):
    url = body.url.strip()
    if not url.startswith("http"):
        raise HTTPException(400, "L'URL doit commencer par http:// ou https://")
    asset = Asset(title=url, source="url", source_url=url, original_path="", status="processing")
    db.add(asset)
    db.commit()
    db.refresh(asset)
    job = create_job(db, "ingest", asset.id)
    submit(job.id, job_ingest_url, asset.id, url)
    return {"asset_id": asset.id, "job_id": job.id}


@router.post("/assets/from-rss")
def asset_from_rss(body: UrlBody, db: Session = Depends(get_db)):
    """Import d'une enclosure d'épisode (URL directe du média)."""
    url = body.url.strip()
    asset = Asset(title="Épisode podcast", source="rss", source_url=url, original_path="", status="processing")
    db.add(asset)
    db.commit()
    db.refresh(asset)
    job = create_job(db, "ingest", asset.id)
    submit(job.id, job_ingest_url, asset.id, url)
    return {"asset_id": asset.id, "job_id": job.id}


@router.get("/assets/{asset_id}")
def get_asset(asset_id: str, db: Session = Depends(get_db)):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(404, "Média introuvable.")
    return serialize_asset(db, asset)


@router.get("/jobs/{job_id}")
def get_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(404, "Tâche introuvable.")
    result = None
    if job.result:
        try:
            result = json.loads(job.result)
        except json.JSONDecodeError:
            result = job.result
    return {
        "id": job.id,
        "asset_id": job.asset_id,
        "type": job.type,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "error": job.error,
        "result": result,
    }


@router.post("/assets/{asset_id}/level")
def level_asset(asset_id: str, body: LevelBody, db: Session = Depends(get_db)):
    asset = _ready_asset(db, asset_id)
    job = create_job(db, "level", asset.id)
    submit(job.id, job_level, asset.id, body.profile_id)
    return {"job_id": job.id}


@router.post("/assets/{asset_id}/transcribe")
def transcribe_asset(asset_id: str, body: TranscribeBody, db: Session = Depends(get_db)):
    asset = _ready_asset(db, asset_id)
    if body.engine not in {"local", "openai"}:
        raise HTTPException(400, "Moteur : local ou openai.")
    job = create_job(db, "transcribe", asset.id)
    submit(job.id, job_transcribe, asset.id, body.engine, _clip_count(body.clip_count))
    return {"job_id": job.id}


@router.post("/assets/{asset_id}/transcript/srt")
def import_srt(
    asset_id: str,
    file: UploadFile = File(...),
    clip_count: int = Form(4),
    db: Session = Depends(get_db),
):
    """Importe un .srt (DaVinci, YouTube…) puis propose des extraits."""
    _ready_asset(db, asset_id)
    name = (file.filename or "captions.srt").lower()
    if not name.endswith(".srt"):
        raise HTTPException(400, "Fichier .srt attendu.")
    raw = file.file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    job = create_job(db, "import_srt", asset_id)
    submit(job.id, job_import_srt, asset_id, text, _clip_count(clip_count))
    return {"job_id": job.id}


@router.get("/assets/{asset_id}/search")
def search_asset(asset_id: str, q: str = "", db: Session = Depends(get_db)):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(404, "Média introuvable.")
    segments = [
        {"start": s.start, "end": s.end, "text": s.text}
        for s in db.query(TranscriptSegment).filter(TranscriptSegment.asset_id == asset_id).all()
    ]
    return {"hits": search_segments(segments, q)}


@router.post("/assets/{asset_id}/clips/rescore")
def rescore(asset_id: str, body: RescoreBody, db: Session = Depends(get_db)):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(404, "Média introuvable.")
    rescore_with_query(db, asset, body.query, _clip_count(body.clip_count))
    return serialize_asset(db, asset)


@router.patch("/assets/{asset_id}/segments/{segment_id}")
def edit_segment(asset_id: str, segment_id: int, body: SegmentEditBody, db: Session = Depends(get_db)):
    """Corrige le texte d'un segment transcrit."""
    seg = db.get(TranscriptSegment, segment_id)
    if not seg or seg.asset_id != asset_id:
        raise HTTPException(404, "Segment introuvable.")
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Le texte ne peut pas être vide.")
    seg.text = text
    _refresh_clips_text(db, asset_id)
    db.commit()
    asset = db.get(Asset, asset_id)
    return serialize_asset(db, asset)


@router.patch("/clips/{clip_id}")
def edit_clip_bounds(clip_id: str, body: ClipBoundsBody, db: Session = Depends(get_db)):
    """Déplace / recadre un extrait sur la timeline."""
    clip = db.get(ClipSuggestion, clip_id)
    if not clip:
        raise HTTPException(404, "Extrait introuvable.")
    if body.end - body.start < 1.0:
        raise HTTPException(400, "L'extrait doit durer au moins une seconde.")
    asset = db.get(Asset, clip.asset_id)
    start = max(0.0, min(body.start, (asset.duration if asset else body.start)))
    end = max(start + 1.0, body.end)
    if asset:
        end = min(end, asset.duration)
    clip.start = round(start, 3)
    clip.end = round(end, 3)
    _refresh_one_clip_text(db, clip)
    db.commit()
    return serialize_asset(db, asset)


@router.post("/assets/{asset_id}/clips/export")
def export_clip(asset_id: str, body: ClipExportBody, db: Session = Depends(get_db)):
    _ready_asset(db, asset_id)
    if body.end <= body.start:
        raise HTTPException(400, "Plage d'extrait invalide.")
    job = create_job(db, "export_clip", asset_id)
    submit(
        job.id,
        job_export_clip,
        asset_id,
        body.profile_id,
        body.start,
        body.end,
        body.subtitle_style,
        body.reframe_faces,
        body.trackers,
    )
    return {"job_id": job.id}


@router.patch("/assets/{asset_id}/trackers")
def save_trackers(asset_id: str, body: TrackersBody, db: Session = Depends(get_db)):
    """Enregistre les points de tracking visages posés sur le lecteur."""
    asset = _ready_asset(db, asset_id)
    clean = []
    for item in body.trackers:
        try:
            nx = float(item.get("nx"))
            ny = float(item.get("ny"))
            t = float(item.get("t", 0))
        except (TypeError, ValueError, AttributeError):
            continue
        if not (0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0):
            continue
        tid = str(item.get("id") or f"t{len(clean) + 1}")[:40]
        clean.append({"id": tid, "nx": round(nx, 4), "ny": round(ny, 4), "t": round(max(0.0, t), 3)})
    asset.trackers = json.dumps(clean[:12])
    db.commit()
    return serialize_asset(db, asset)


@router.post("/assets/{asset_id}/proxy")
def rebuild_proxy(asset_id: str, db: Session = Depends(get_db)):
    """Force un proxy H.264 si le lecteur affiche du noir (rush déjà importé)."""
    asset = _ready_asset(db, asset_id)
    if asset.kind != "video":
        raise HTTPException(400, "Pas de proxy pour un fichier audio.")
    if asset.proxy_path and Path(asset.proxy_path).exists():
        return {"job_id": None, "ready": True}
    job = create_job(db, "proxy", asset.id)
    submit(job.id, job_make_proxy, asset.id)
    return {"job_id": job.id, "ready": False}


@router.get("/assets/{asset_id}/media")
def stream_media(asset_id: str, db: Session = Depends(get_db)):
    asset = db.get(Asset, asset_id)
    if not asset or not asset.original_path:
        raise HTTPException(404, "Fichier introuvable.")
    proxy = Path(asset.proxy_path) if asset.proxy_path else None
    if proxy and proxy.exists():
        # Pas de filename : évite Content-Disposition: attachment (lecteur noir).
        return FileResponse(proxy, media_type="video/mp4")
    path = Path(asset.original_path)
    if not path.exists():
        raise HTTPException(404, "Fichier introuvable.")
    suffix = path.suffix.lower()
    types = {
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".mkv": "video/x-matroska",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
    }
    media_type = types.get(suffix, "video/mp4" if asset.kind == "video" else "audio/mpeg")
    return FileResponse(path, media_type=media_type)


@router.get("/assets/{asset_id}/poster")
def asset_poster(asset_id: str, db: Session = Depends(get_db)):
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(404, "Média introuvable.")
    poster = storage.asset_dir(asset_id) / "poster.jpg"
    if not poster.exists():
        raise HTTPException(404, "Poster introuvable.")
    return FileResponse(poster, media_type="image/jpeg")


@router.get("/clips/{clip_id}/thumb")
def clip_thumb(clip_id: str, db: Session = Depends(get_db)):
    clip = db.get(ClipSuggestion, clip_id)
    if not clip or not clip.thumbnail_path:
        raise HTTPException(404, "Vignette introuvable.")
    path = Path(clip.thumbnail_path)
    if not path.exists():
        raise HTTPException(404, "Vignette introuvable.")
    return FileResponse(path, media_type="image/jpeg")


@router.get("/exports/{export_id}/file")
def download_export(export_id: str, db: Session = Depends(get_db)):
    export = db.get(Export, export_id)
    if not export:
        raise HTTPException(404, "Export introuvable.")
    path = Path(export.path)
    if not path.exists():
        raise HTTPException(404, "Fichier d'export introuvable.")
    return FileResponse(path, filename=path.name)


@router.get("/exports/{export_id}/extra/{index}")
def download_export_extra(export_id: str, index: int, db: Session = Depends(get_db)):
    export = db.get(Export, export_id)
    if not export or not export.extra_paths:
        raise HTTPException(404, "Fichier secondaire introuvable.")
    try:
        extras = json.loads(export.extra_paths)
    except json.JSONDecodeError:
        raise HTTPException(404, "Fichier secondaire introuvable.")
    if index < 0 or index >= len(extras):
        raise HTTPException(404, "Fichier secondaire introuvable.")
    path = Path(extras[index])
    if not path.exists():
        raise HTTPException(404, "Fichier secondaire introuvable.")
    return FileResponse(path, filename=path.name)


def _clip_count(n: int) -> int:
    return max(1, min(30, int(n)))


def _ready_asset(db: Session, asset_id: str) -> Asset:
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(404, "Média introuvable.")
    if asset.status != "ready":
        raise HTTPException(409, "Le média n'est pas encore analysé.")
    return asset


def _clip_texts(db: Session, asset_id: str, start: float, end: float) -> tuple[str, str]:
    segs = (
        db.query(TranscriptSegment)
        .filter(TranscriptSegment.asset_id == asset_id)
        .order_by(TranscriptSegment.start)
        .all()
    )
    texts = [s.text.strip() for s in segs if s.end > start and s.start < end and s.text.strip()]
    if not texts:
        return "", ""
    return texts[0][:140], " ".join(texts)[:320]


def _refresh_one_clip_text(db: Session, clip: ClipSuggestion) -> None:
    hook, excerpt = _clip_texts(db, clip.asset_id, clip.start, clip.end)
    if hook:
        clip.hook = hook
    if excerpt:
        clip.excerpt = excerpt


def _refresh_clips_text(db: Session, asset_id: str) -> None:
    clips = db.query(ClipSuggestion).filter(ClipSuggestion.asset_id == asset_id).all()
    for clip in clips:
        _refresh_one_clip_text(db, clip)


def _extra_urls(export: Export) -> list[str]:
    if not export.extra_paths:
        return []
    try:
        extras = json.loads(export.extra_paths)
    except json.JSONDecodeError:
        return []
    return [f"/api/exports/{export.id}/extra/{i}" for i in range(len(extras))]


def serialize_asset(db: Session, asset: Asset) -> dict:
    segments = (
        db.query(TranscriptSegment)
        .filter(TranscriptSegment.asset_id == asset.id)
        .order_by(TranscriptSegment.start)
        .all()
    )
    clips = (
        db.query(ClipSuggestion)
        .filter(ClipSuggestion.asset_id == asset.id)
        .order_by(ClipSuggestion.start)
        .all()
    )
    exports = (
        db.query(Export).filter(Export.asset_id == asset.id).order_by(Export.created_at.desc()).all()
    )
    loud = None
    if asset.loudness_map:
        try:
            loud = json.loads(asset.loudness_map)
        except json.JSONDecodeError:
            loud = None
    waveform = []
    if asset.waveform:
        try:
            waveform = json.loads(asset.waveform)
        except json.JSONDecodeError:
            waveform = []
    trackers = []
    if asset.trackers:
        try:
            trackers = json.loads(asset.trackers)
        except json.JSONDecodeError:
            trackers = []
    poster = storage.asset_dir(asset.id) / "poster.jpg"
    proxy_ok = bool(asset.proxy_path and Path(asset.proxy_path).exists())
    return {
        "id": asset.id,
        "title": asset.title,
        "kind": asset.kind,
        "source": asset.source,
        "source_url": asset.source_url,
        "status": asset.status,
        "duration": asset.duration,
        "width": asset.width,
        "height": asset.height,
        "integrated_lufs": asset.integrated_lufs,
        "true_peak": asset.true_peak,
        "lra": asset.lra,
        "loudness": loud,
        "waveform": waveform,
        "media_url": f"/api/assets/{asset.id}/media",
        "poster_url": f"/api/assets/{asset.id}/poster" if poster.exists() else None,
        "has_proxy": proxy_ok,
        "trackers": trackers,
        "segments": [{"id": s.id, "start": s.start, "end": s.end, "text": s.text} for s in segments],
        "clips": [
            {
                "id": c.id,
                "start": c.start,
                "end": c.end,
                "score": c.score,
                "hook": c.hook,
                "excerpt": c.excerpt,
                "thumb_url": f"/api/clips/{c.id}/thumb" if c.thumbnail_path else None,
            }
            for c in clips
        ],
        "exports": [
            {
                "id": e.id,
                "profile_id": e.profile_id,
                "kind": e.kind,
                "download_url": f"/api/exports/{e.id}/file",
                "extra_urls": _extra_urls(e),
                "after_lufs": e.after_lufs,
                "clip_start": e.clip_start,
                "clip_end": e.clip_end,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in exports
        ],
    }
