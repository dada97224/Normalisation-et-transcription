"""File d'attente in-process (ThreadPool) : même contrat qu'un worker Redis plus tard."""

from __future__ import annotations

import json
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.domain.profiles import get_profile
from app.models import Asset, ClipSuggestion, Export, Job, TranscriptSegment
from app.services import captions as captions_svc
from app.services import ffmpeg as ff
from app.services import ingest as ingest_svc
from app.services import leveler
from app.services import reframe as reframe_svc
from app.services import transcribe as transcribe_svc
from app.services.clips import parse_loudness_map, search_segments, suggest_clips
from app.services.srt import parse_srt
from app.storage import storage

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="reperes")


def submit(job_id: str, fn: Callable, *args, **kwargs) -> None:
    """Lance un job en arrière-plan."""
    _pool.submit(_run, job_id, fn, args, kwargs)


def _run(job_id: str, fn: Callable, args, kwargs) -> None:
    db = SessionLocal()
    try:
        job = db.get(Job, job_id)
        if not job:
            return
        job.status = "running"
        job.progress = 0.05
        job.message = "Démarrage…"
        db.commit()

        def progress(value: float, message: str | None = None) -> None:
            row = db.get(Job, job_id)
            if not row:
                return
            row.progress = max(0.0, min(1.0, value))
            if message:
                row.message = message
            db.commit()

        kwargs = {**kwargs, "db": db, "progress": progress, "job_id": job_id}
        fn(*args, **kwargs)
        job = db.get(Job, job_id)
        if job and job.status != "error":
            job.status = "done"
            job.progress = 1.0
            job.message = "Terminé"
            db.commit()
    except Exception as exc:
        db.rollback()
        job = db.get(Job, job_id)
        if job:
            job.status = "error"
            job.error = str(exc)
            job.message = str(exc)
            db.commit()
        traceback.print_exc()
    finally:
        db.close()


def create_job(db: Session, type_: str, asset_id: str | None = None) -> Job:
    job = Job(type=type_, asset_id=asset_id, status="queued")
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def job_ingest_file(asset_id: str, src_path: str, **kw) -> None:
    """Analyse un fichier déjà copié dans le dossier de l'asset."""
    db: Session = kw["db"]
    progress = kw["progress"]
    progress(0.15, "Sonde du média…")
    _analyze_asset(db, asset_id, Path(src_path), progress)


def job_make_proxy(asset_id: str, **kw) -> None:
    """Génère un proxy H.264 pour un rush déjà analysé (lecteur noir)."""
    db: Session = kw["db"]
    progress = kw["progress"]
    asset = db.get(Asset, asset_id)
    src = Path(asset.original_path)
    if not src.exists():
        raise FileNotFoundError("Fichier source introuvable.")
    progress(0.15, "Proxy de lecture H.264…")
    meta = {}
    try:
        meta = ff.probe(src)
    except Exception:
        meta = {}
    _write_proxy(
        db,
        asset,
        src,
        storage.work_dir(asset_id) / "source.wav",
        progress,
        0.15,
        0.95,
        height=asset.height or meta.get("height"),
        width=asset.width or meta.get("width"),
        duration=asset.duration or meta.get("duration") or 0.0,
        codec=meta.get("video_codec"),
        pix_fmt=meta.get("pix_fmt"),
    )


def job_ingest_url(asset_id: str, url: str, **kw) -> None:
    db: Session = kw["db"]
    progress = kw["progress"]
    dest = storage.asset_dir(asset_id)

    def cb(p: float) -> None:
        progress(0.05 + p * 0.45, "Téléchargement…")

    progress(0.05, "Téléchargement…")
    path = ingest_svc.download_url(url, dest, progress_cb=cb)
    asset = db.get(Asset, asset_id)
    asset.original_path = str(path)
    asset.title = path.stem
    db.commit()
    _analyze_asset(db, asset_id, path, progress)


def job_level(asset_id: str, profile_id: str, **kw) -> None:
    db: Session = kw["db"]
    progress = kw["progress"]
    job_id = kw["job_id"]
    asset = db.get(Asset, asset_id)
    profile = get_profile(profile_id)
    work = storage.work_dir(asset_id)
    src = Path(asset.original_path)
    wav = work / "source.wav"
    progress(0.1, "Extraction audio…")
    ff.extract_wav(src, wav, sample_rate=48000)
    progress(0.3, "Nivellement par zones…")
    leveled = work / "leveled.wav"
    report = leveler.level_wav(wav, leveled, profile)
    progress(0.65, "Conformité plateforme…")
    trimmed = work / "trimmed.wav"
    measured = leveler.apply_platform_trim(leveled, trimmed, profile)
    progress(0.8, "Encapsulage…")
    out_dir = storage.export_dir(asset_id)
    dest = out_dir / f"{profile.id}_full.mp4"
    has_video = asset.kind == "video"
    if has_video:
        ff.mux_replace_audio(
            src,
            trimmed,
            dest,
            has_video=True,
            audio_codec=profile.audio_codec,
            audio_bitrate=profile.audio_bitrate,
            sample_rate=profile.sample_rate,
            aspect="keep",
            width=asset.width,
            height=asset.height,
        )
    else:
        if profile.aspect == "9:16":
            ff.render_waveform_video(trimmed, dest, asset.duration)
        else:
            dest = out_dir / f"{profile.id}_full.m4a"
            ff.run(
                [
                    ff.ffmpeg_bin(),
                    "-y",
                    "-i",
                    str(trimmed),
                    "-c:a",
                    profile.audio_codec,
                    "-b:a",
                    profile.audio_bitrate,
                    "-ar",
                    str(profile.sample_rate),
                    str(dest),
                ]
            )
    extra = []
    if profile.export_audio_extra:
        wav_out = out_dir / f"{profile.id}.wav"
        mp3_out = out_dir / f"{profile.id}.mp3"
        ff.export_wav_mp3(trimmed, wav_out, mp3_out)
        extra = [str(wav_out), str(mp3_out)]
    export = Export(
        asset_id=asset_id,
        profile_id=profile_id,
        kind="full",
        path=str(dest),
        extra_paths=json.dumps(extra) if extra else None,
        after_lufs=measured.get("integrated_lufs"),
    )
    db.add(export)
    db.flush()
    job = db.get(Job, job_id)
    job.result = json.dumps(
        {
            "export_id": export.id,
            "path": str(dest),
            "extra": extra,
            "after": measured,
            "gains_db": report.get("gains_db"),
            "profile_id": profile_id,
        }
    )
    db.commit()


def job_transcribe(asset_id: str, engine: str, clip_count: int = 4, **kw) -> None:
    db: Session = kw["db"]
    progress = kw["progress"]
    job_id = kw["job_id"]
    asset = db.get(Asset, asset_id)
    work = storage.work_dir(asset_id)
    wav = work / "source.wav"
    if not wav.exists():
        progress(0.1, "Extraction audio…")
        ff.extract_wav(Path(asset.original_path), wav)
    progress(0.25, f"Transcription {transcribe_svc.runtime_label()} (1er lancement : telechargement du modele)")
    segments = transcribe_svc.transcribe(wav, engine=engine)
    db.query(TranscriptSegment).filter(TranscriptSegment.asset_id == asset_id).delete()
    for seg in segments:
        db.add(
            TranscriptSegment(
                asset_id=asset_id,
                start=seg["start"],
                end=seg["end"],
                text=seg["text"],
            )
        )
    db.commit()
    progress(0.8, "Proposition d'extraits…")
    _refresh_clips(db, asset, segments, keywords=None, count=clip_count)
    job = db.get(Job, job_id)
    job.result = json.dumps({"segments": len(segments)})
    db.commit()


def job_export_clip(
    asset_id: str,
    profile_id: str,
    start: float,
    end: float,
    subtitle_style: str = "none",
    reframe_faces: bool = False,
    trackers: list | None = None,
    **kw,
) -> None:
    db: Session = kw["db"]
    progress = kw["progress"]
    job_id = kw["job_id"]
    asset = db.get(Asset, asset_id)
    profile = get_profile(profile_id)
    progress(0.2, "Préparation de l'audio nivelé…")
    work = storage.work_dir(asset_id)
    src = Path(asset.original_path)
    wav = work / "source.wav"
    if not wav.exists():
        ff.extract_wav(src, wav)
    trimmed = work / f"trimmed_{profile_id}.wav"
    if not trimmed.exists():
        leveled = work / "leveled.wav"
        leveler.level_wav(wav, leveled, profile)
        leveler.apply_platform_trim(leveled, trimmed, profile)

    progress(0.6, "Coupe de l'extrait…")
    out_dir = storage.export_dir(asset_id)
    dest = out_dir / f"{profile.id}_clip_{int(start)}_{int(end)}.mp4"
    has_video = asset.kind == "video"
    want_faces = bool(reframe_faces) and has_video and profile.aspect == "9:16"
    # Mux d'abord un master nivelé temporaire puis coupe
    master = out_dir / f"{profile.id}_master_tmp.mp4"
    if has_video and want_faces:
        progress(0.55, "Coupe (cadrage original)…")
        full = work / f"clip_full_{int(start)}_{int(end)}.mp4"
        ff.extract_clip_keep_frame(
            src,
            trimmed,
            full,
            start,
            end,
            audio_codec=profile.audio_codec,
            audio_bitrate=profile.audio_bitrate,
            sample_rate=profile.sample_rate,
        )
        dest = _apply_face_reframe(
            full,
            dest,
            trimmed,
            start,
            end,
            progress,
            _clip_anchors(asset, trackers, start, end),
        )
        full.unlink(missing_ok=True)
    elif has_video:
        ff.mux_replace_audio(
            src,
            trimmed,
            master,
            has_video=True,
            audio_codec=profile.audio_codec,
            audio_bitrate=profile.audio_bitrate,
            sample_rate=profile.sample_rate,
            aspect=profile.aspect,
            width=asset.width,
            height=asset.height,
        )
        ff.cut_clip(
            master,
            dest,
            start,
            end,
            has_video=True,
            audio_codec=profile.audio_codec,
            audio_bitrate=profile.audio_bitrate,
            aspect="keep",
            width=asset.width,
            height=asset.height,
        )
        master.unlink(missing_ok=True)
    else:
        if profile.aspect == "9:16":
            full = out_dir / f"{profile.id}_wave_tmp.mp4"
            ff.render_waveform_video(trimmed, full, asset.duration)
            ff.cut_clip(
                full,
                dest,
                start,
                end,
                has_video=True,
                audio_codec=profile.audio_codec,
                audio_bitrate=profile.audio_bitrate,
                aspect="keep",
                width=1080,
                height=1920,
            )
            full.unlink(missing_ok=True)
        else:
            dest = out_dir / f"{profile.id}_clip_{int(start)}_{int(end)}.m4a"
            ff.run(
                [
                    ff.ffmpeg_bin(),
                    "-y",
                    "-ss",
                    f"{start:.3f}",
                    "-i",
                    str(trimmed),
                    "-t",
                    f"{max(0.2, end - start):.3f}",
                    "-c:a",
                    profile.audio_codec,
                    "-b:a",
                    profile.audio_bitrate,
                    str(dest),
                ]
            )
    dest = _maybe_burn_captions(
        db,
        asset,
        dest,
        start,
        end,
        subtitle_style,
        profile,
        progress,
    )
    extra = []
    if profile.export_audio_extra:
        wav_out = out_dir / f"{profile.id}_clip.wav"
        mp3_out = out_dir / f"{profile.id}_clip.mp3"
        ff.run(
            [
                ff.ffmpeg_bin(),
                "-y",
                "-ss",
                f"{start:.3f}",
                "-i",
                str(trimmed),
                "-t",
                f"{max(0.2, end - start):.3f}",
                "-c:a",
                "pcm_s16le",
                str(wav_out),
            ]
        )
        ff.run(
            [
                ff.ffmpeg_bin(),
                "-y",
                "-i",
                str(wav_out),
                "-c:a",
                "libmp3lame",
                "-q:a",
                "2",
                str(mp3_out),
            ]
        )
        extra = [str(wav_out), str(mp3_out)]
    export = Export(
        asset_id=asset_id,
        profile_id=profile_id,
        kind="clip",
        path=str(dest),
        extra_paths=json.dumps(extra) if extra else None,
        clip_start=start,
        clip_end=end,
    )
    db.add(export)
    db.flush()
    job = db.get(Job, job_id)
    job.result = json.dumps({"export_id": export.id, "path": str(dest), "extra": extra})
    db.commit()


def _clip_anchors(asset: Asset, trackers: list | None, start: float, end: float) -> list[dict]:
    """Pins dont le temps tombe dans l'extrait, en temps clip (0 = début)."""
    raw = trackers
    if not raw:
        try:
            raw = json.loads(asset.trackers or "[]")
        except json.JSONDecodeError:
            raw = []
    dur = max(0.2, end - start)
    out = []
    for item in raw or []:
        try:
            nx = float(item.get("nx", 0.5))
            ny = float(item.get("ny", 0.5))
            t_rel = float(item.get("t", 0.0)) - start
        except (TypeError, ValueError, AttributeError):
            continue
        if t_rel < -0.45 or t_rel > dur + 0.45:
            continue
        out.append({"nx": nx, "ny": ny, "t": max(0.0, min(dur, t_rel))})
    return out


def _apply_face_reframe(
    full: Path,
    dest: Path,
    wav: Path,
    start: float,
    end: float,
    progress,
    anchors: list[dict] | None = None,
) -> Path:
    """Analyse visages/lèvres puis crop 9:16 ; repli centre en cas d'échec."""
    duration = max(0.2, end - start)
    try:
        shots = reframe_svc.analyze_speakers(
            full, wav, start, duration, progress, anchors=anchors or None
        )
        if shots:
            n_jump = sum(1 for s in shots if s.get("jump"))
            progress(0.78, f"Recadrage (suivi fluide, {n_jump} cut{'s' if n_jump != 1 else ''})…")
            ff.render_speaker_shots(full, shots, dest)
        else:
            progress(0.78, "Aucun visage — crop centré…")
            ff.scale_916(full, dest)
        return dest
    except Exception:
        traceback.print_exc()
        progress(0.78, "Recadrage visages indisponible, crop centré…")
        if dest.exists():
            dest.unlink()
        ff.scale_916(full, dest)
        return dest


def _maybe_burn_captions(db, asset, dest: Path, start: float, end: float, style_id: str, profile, progress) -> Path:
    """Incruste les sous-titres du transcript si un style est choisi."""
    if not style_id or style_id == "none" or dest.suffix.lower() not in {".mp4", ".mov", ".mkv", ".webm"}:
        return dest
    segs = [
        {"start": s.start, "end": s.end, "text": s.text}
        for s in db.query(TranscriptSegment).filter(TranscriptSegment.asset_id == asset.id).all()
    ]
    if not segs:
        return dest
    progress(0.82, "Incrustation des sous-titres…")
    work = storage.work_dir(asset.id)
    ass = work / f"clip_{int(start)}_{int(end)}_{style_id}.ass"
    # Résolution de sortie (9:16 social vs native)
    if profile.aspect == "9:16":
        width, height = 1080, 1920
    elif profile.aspect == "1:1":
        width, height = 1080, 1080
    else:
        width, height = asset.width or 1920, asset.height or 1080
    if not captions_svc.write_ass(ass, segs, start, end, style_id, width, height):
        return dest
    burned = dest.with_name(dest.stem + "_subs" + dest.suffix)
    ff.burn_subtitles(dest, ass, burned)
    dest.unlink(missing_ok=True)
    burned.rename(dest)
    return dest


def job_import_srt(asset_id: str, srt_text: str, clip_count: int = 4, **kw) -> None:
    """Remplace le transcript par un .srt puis relance le scoring d'extraits."""
    db: Session = kw["db"]
    progress = kw["progress"]
    job_id = kw["job_id"]
    asset = db.get(Asset, asset_id)
    progress(0.2, "Lecture du SRT…")
    segments = parse_srt(srt_text)
    if not segments:
        raise ValueError("Aucun sous-titre lisible dans ce fichier .srt.")
    db.query(TranscriptSegment).filter(TranscriptSegment.asset_id == asset_id).delete()
    for seg in segments:
        db.add(
            TranscriptSegment(
                asset_id=asset_id,
                start=seg["start"],
                end=seg["end"],
                text=seg["text"],
            )
        )
    db.commit()
    progress(0.7, "Proposition d'extraits…")
    _refresh_clips(db, asset, segments, keywords=None, count=clip_count)
    job = db.get(Job, job_id)
    job.result = json.dumps({"segments": len(segments), "source": "srt"})
    db.commit()


def _analyze_asset(db: Session, asset_id: str, path: Path, progress) -> None:
    progress(0.55, "Métadonnées…")
    meta = ff.probe(path)
    work = storage.work_dir(asset_id)
    wav = work / "source.wav"
    progress(0.62, "Extraction audio (rush lourd : quelques minutes)…")
    ff.extract_wav(path, wav)
    asset = db.get(Asset, asset_id)
    if meta["kind"] == "video":
        size = path.stat().st_size
        if not ff.is_browser_playable(meta, path, size):
            try:
                _write_proxy(
                    db,
                    asset,
                    path,
                    wav,
                    progress,
                    0.70,
                    0.84,
                    height=meta.get("height"),
                    width=meta.get("width"),
                    duration=meta.get("duration") or 0.0,
                    codec=meta.get("video_codec"),
                    pix_fmt=meta.get("pix_fmt"),
                )
            except Exception:
                traceback.print_exc()
                progress(0.84, "Proxy impossible pour l’instant — bouton « Préparer le lecteur » ensuite.")
            asset = db.get(Asset, asset_id)
        poster = storage.asset_dir(asset_id) / "poster.jpg"
        ff.thumbnail(path, poster, min(1.2, max(0.2, (meta.get("duration") or 1) * 0.05)))
    progress(0.86, "Carte loudness par zones…")
    analysis = leveler.analyze_wav(wav)
    asset = db.get(Asset, asset_id)
    asset.kind = meta["kind"]
    asset.duration = meta["duration"] or analysis["duration"]
    asset.width = meta["width"]
    asset.height = meta["height"]
    asset.sample_rate = meta["sample_rate"]
    asset.integrated_lufs = analysis.get("integrated_lufs")
    asset.true_peak = analysis.get("true_peak")
    asset.lra = analysis.get("lra")
    asset.loudness_map = leveler.serialize_map(analysis)
    asset.waveform = json.dumps(analysis.get("waveform") or [])
    asset.status = "ready"
    if not asset.title or asset.title in {"Sans titre", path.stem}:
        asset.title = meta.get("title") or path.stem
    db.commit()


def _write_proxy(
    db: Session,
    asset: Asset,
    src: Path,
    wav: Path,
    progress,
    p0: float,
    p1: float,
    height: int | None = None,
    width: int | None = None,
    duration: float = 0.0,
    codec: str | None = None,
    pix_fmt: str | None = None,
) -> None:
    """Encode un MP4 720p lisible par le navigateur, sans toucher au rush original."""
    pix = (pix_fmt or "").lower()
    if "422" in pix or "444" in pix:
        progress(
            p0,
            "Proxy HEVC 4:2:2 10-bit : décode CPU (NVDEC incompatible) + scale/NVENC GPU…",
        )
    else:
        progress(p0, "Proxy GPU (NVDEC + NVENC)…")

    def tick(ratio: float, label: str = "") -> None:
        pct = int(ratio * 100)
        tag = {"nvdec": "NVDEC", "cuda-scale": "NVENC", "nvenc": "NVENC", "cpu": "CPU"}.get(label, label)
        progress(p0 + (p1 - p0) * ratio, f"Proxy {tag} {pct} %")

    dest = storage.asset_dir(asset.id) / "proxy.mp4"
    h = 720
    src_h = height or asset.height
    if src_h and src_h < 720:
        h = max(360, int(src_h) // 2 * 2)
    ff.make_proxy(
        src,
        dest,
        wav if wav.exists() else None,
        height=h,
        width=width or asset.width,
        src_height=src_h,
        duration=duration or asset.duration or 0.0,
        codec=codec,
        pix_fmt=pix_fmt,
        on_progress=tick,
    )
    asset.proxy_path = str(dest)
    db.commit()
    progress(p1, "Proxy prêt.")


def _refresh_clips(
    db: Session,
    asset: Asset,
    segments: list[dict],
    keywords: list[dict] | None,
    count: int = 4,
) -> None:
    db.query(ClipSuggestion).filter(ClipSuggestion.asset_id == asset.id).delete()
    loud = parse_loudness_map(asset.loudness_map)
    clips = suggest_clips(segments, asset.duration, loud, keyword_hits=keywords, count=count)
    src = Path(asset.original_path)
    thumbs = storage.asset_dir(asset.id) / "thumbs"
    thumbs.mkdir(exist_ok=True)
    for clip in clips:
        thumb_path = None
        if asset.kind == "video":
            dest = thumbs / f"{int(clip['start'] * 10)}.jpg"
            got = ff.thumbnail(src, dest, clip["start"] + 0.4)
            thumb_path = str(got) if got else None
        db.add(
            ClipSuggestion(
                asset_id=asset.id,
                start=clip["start"],
                end=clip["end"],
                score=clip["score"],
                hook=clip["hook"],
                excerpt=clip["excerpt"],
                thumbnail_path=thumb_path,
            )
        )
    db.commit()


def rescore_with_query(db: Session, asset: Asset, query: str, count: int = 4) -> None:
    segments = [
        {"start": s.start, "end": s.end, "text": s.text}
        for s in db.query(TranscriptSegment).filter(TranscriptSegment.asset_id == asset.id).all()
    ]
    hits = search_segments(segments, query) if query else []
    _refresh_clips(db, asset, segments, keywords=hits or None, count=count)
