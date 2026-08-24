"""Orchestration Resolve : extraits 9:16, Smart Reframe, titres, audio, export."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Sequence

from . import audio_norm
from . import captions as captions_mod
from . import classify
from . import export_jobs
from . import extract
from . import fusion_titles
from . import transcript

VERTICAL_W = "1080"
VERTICAL_H = "1920"

LogFn = Callable[[str], None]


def analyze_source(resolve: Any, project: Any, log: LogFn, enabled, per_category: int) -> Dict[str, Any]:
    """Transcription FR + scoring des moments. Pose des marqueurs sur la source."""
    timeline = project.GetCurrentTimeline()
    if not timeline:
        raise RuntimeError("Aucune timeline ouverte. Ouvrez le rush source.")
    fps = transcript.timeline_fps(timeline)
    duration = _timeline_duration_sec(timeline, fps)
    segments = transcript.ensure_french_subtitles(resolve, timeline, log)
    if not segments:
        raise RuntimeError(
            "Pas de transcription lisible. Dans Studio : transcrivez la timeline "
            "(Workspace ou sous-titres auto FR) puis relancez."
        )
    moments = classify.suggest_moments(segments, duration, enabled, per_category)
    log("{0} extrait(s) proposé(s).".format(len(moments)))
    _mark_source(timeline, moments, fps, log)
    return {
        "timeline": timeline,
        "fps": fps,
        "duration": duration,
        "segments": segments,
        "moments": moments,
        "name": timeline.GetName() if hasattr(timeline, "GetName") else "Source",
    }


def build_extracts(
    resolve: Any,
    project: Any,
    analysis: Dict[str, Any],
    selected: Sequence[dict],
    style_id: str,
    iso_amount: int,
    fairlight_preset: str,
    log: LogFn,
) -> List[dict]:
    """Crée une timeline verticale par extrait, recadre, sous-titre, normalise."""
    source_tl = analysis["timeline"]
    fps = analysis["fps"]
    segments = analysis["segments"]
    media_pool = project.GetMediaPool()
    folder = _ensure_folder(media_pool, "Repère")
    built: List[dict] = []
    counters: Dict[str, int] = {}
    for moment in selected:
        cat = moment["category"]
        counters[cat] = counters.get(cat, 0) + 1
        name = extract.safe_timeline_name(cat, counters[cat], moment.get("hook") or "")
        log("— Timeline {0}".format(name))
        try:
            media_pool.SetCurrentFolder(folder)
        except Exception:
            pass
        tl = _make_vertical_timeline(media_pool, project, name, fps, log)
        if not tl:
            continue
        pieces = _append_range(media_pool, project, source_tl, tl, moment["start"], moment["end"], fps, log)
        if not pieces:
            log("  aucun clip vidéo dans la plage.")
            continue
        _smart_reframe(tl, log)
        local_cues = captions_mod.cues_for_clip(segments, moment["start"], moment["end"], style_id)
        _captions_on_timeline(resolve, tl, pieces, local_cues, style_id, fps, log)
        audio_norm.normalize_timeline_audio(project, tl, iso_amount, fairlight_preset, log)
        built.append(
            {
                "timeline": tl,
                "name": name,
                "moment": moment,
                "fps": fps,
            }
        )
    log("{0} timeline(s) verticale(s) prête(s).".format(len(built)))
    return built


def export_extracts(
    project: Any,
    built: Sequence[dict],
    export_dir: str,
    platforms: Sequence[str],
    wait: bool,
    log: LogFn,
) -> None:
    """Rendu master + copies par réseau."""
    if not built:
        log("Rien à exporter.")
        return
    if not export_dir:
        raise RuntimeError("Indiquez un dossier d'export.")
    for item in built:
        export_jobs.queue_and_render(
            project,
            item["timeline"],
            export_dir,
            item["name"],
            platforms,
            item["fps"],
            wait,
            log,
        )


def run_all(
    resolve: Any,
    project: Any,
    options: dict,
    log: LogFn,
) -> Dict[str, Any]:
    """Analyse → construction → export (bouton Tout enchaîner)."""
    analysis = analyze_source(
        resolve,
        project,
        log,
        options.get("enabled"),
        int(options.get("per_category") or 3),
    )
    built = build_extracts(
        resolve,
        project,
        analysis,
        analysis["moments"],
        options.get("style_id") or "clean",
        int(options.get("iso_amount") or 75),
        options.get("fairlight_preset") or "Repère Social",
        log,
    )
    export_extracts(
        project,
        built,
        options.get("export_dir") or "",
        options.get("platforms") or [],
        bool(options.get("wait_render")),
        log,
    )
    return {"analysis": analysis, "built": built}


def _timeline_duration_sec(timeline: Any, fps: float) -> float:
    try:
        start = float(timeline.GetStartFrame())
        end = float(timeline.GetEndFrame())
        return max(0.0, (end - start) / fps)
    except Exception:
        return 0.0


def _mark_source(timeline: Any, moments: Sequence[dict], fps: float, log: LogFn) -> None:
    _clear_repere_markers(timeline)
    added = 0
    for m in moments:
        frame = extract.seconds_to_frame(m["start"], fps)
        dur = max(1, extract.seconds_to_frame(m["end"] - m["start"], fps))
        color = classify.CATEGORY_MARKER.get(m["category"], "Green")
        label = classify.CATEGORY_LABELS.get(m["category"], m["category"])
        note = (m.get("excerpt") or "")[:200]
        custom = "repere:{0}:{1}".format(m["category"], frame)
        try:
            if timeline.AddMarker(frame, color, label, note, dur, custom):
                added += 1
        except TypeError:
            try:
                if timeline.AddMarker(frame, color, label, note, dur):
                    added += 1
            except Exception:
                continue
        except Exception:
            continue
    if added:
        log("Marqueurs source : {0}.".format(added))


def _clear_repere_markers(timeline: Any) -> None:
    """Enlève seulement les marqueurs posés par Repère, pas ceux de l'utilisateur."""
    try:
        markers = timeline.GetMarkers() or {}
    except Exception:
        return
    if not isinstance(markers, dict):
        return
    for _frame, info in list(markers.items()):
        if not isinstance(info, dict):
            continue
        data = str(info.get("customData") or "")
        if data.startswith("repere:"):
            try:
                timeline.DeleteMarkerByCustomData(data)
            except Exception:
                continue


def _ensure_folder(media_pool: Any, name: str) -> Any:
    try:
        root = media_pool.GetRootFolder()
        for sub in root.GetSubFolderList() or []:
            if sub.GetName() == name:
                return sub
        created = media_pool.AddSubFolder(root, name)
        return created or root
    except Exception:
        return None


def _make_vertical_timeline(media_pool: Any, project: Any, name: str, fps: float, log: LogFn) -> Any:
    try:
        tl = media_pool.CreateEmptyTimeline(name)
    except Exception as exc:
        log("CreateEmptyTimeline : {0}".format(exc))
        return None
    if not tl:
        # Collision de nom
        tl = media_pool.CreateEmptyTimeline(name + "_2")
    if not tl:
        return None
    try:
        project.SetCurrentTimeline(tl)
    except Exception:
        pass
    for key, value in (
        ("useCustomSettings", "1"),
        ("timelineResolutionWidth", VERTICAL_W),
        ("timelineResolutionHeight", VERTICAL_H),
        ("timelineFrameRate", str(fps)),
    ):
        try:
            tl.SetSetting(key, value)
        except Exception:
            pass
    return tl


def _append_range(
    media_pool: Any,
    project: Any,
    source_tl: Any,
    dest_tl: Any,
    start_sec: float,
    end_sec: float,
    fps: float,
    log: LogFn,
) -> List[Any]:
    """Copie les plans vidéo qui recouvrent la plage, dans l'ordre."""
    project.SetCurrentTimeline(dest_tl)
    pieces: List[Any] = []
    try:
        tracks = int(source_tl.GetTrackCount("video") or 0)
    except Exception:
        tracks = 0
    infos: List[dict] = []
    for track in range(1, tracks + 1):
        items = source_tl.GetItemListInTrack("video", track) or []
        for item in items:
            rng = _item_source_range(item, start_sec, end_sec, fps)
            if rng is None:
                continue
            try:
                mpi = item.GetMediaPoolItem()
            except Exception:
                mpi = None
            if mpi is None:
                continue
            infos.append(
                {
                    "mediaPoolItem": mpi,
                    "startFrame": rng[0],
                    "endFrame": rng[1],
                    "recordFrame": rng[2],
                    "trackIndex": 1,
                }
            )
    infos.sort(key=lambda i: i["recordFrame"])
    # recordFrame relatif à l'extrait
    if infos:
        origin = infos[0]["recordFrame"]
        for info in infos:
            info["recordFrame"] = max(0, info["recordFrame"] - origin)
    for info in infos:
        clip_info = {
            "mediaPoolItem": info["mediaPoolItem"],
            "startFrame": info["startFrame"],
            "endFrame": info["endFrame"],
            "recordFrame": info["recordFrame"],
        }
        added = None
        try:
            added = media_pool.AppendToTimeline([clip_info])
        except Exception:
            added = None
        if not added:
            try:
                added = media_pool.AppendToTimeline([info["mediaPoolItem"]])
            except Exception as exc:
                log("  AppendToTimeline : {0}".format(exc))
                added = None
        if added:
            if isinstance(added, (list, tuple)):
                pieces.extend([x for x in added if x])
            else:
                pieces.append(added)
    return pieces


def _item_source_range(item: Any, start_sec: float, end_sec: float, fps: float):
    try:
        item_start = float(item.GetStart())
        duration = float(item.GetDuration())
        src_start = float(item.GetSourceStartFrame())
    except Exception:
        return None
    rng = extract.clamp_source_range(item_start, duration, src_start, start_sec, end_sec, fps)
    if rng is None:
        return None
    record = int(round(max(0.0, start_sec) * fps))
    # Position sur la source timeline, pour conserver l'ordre
    overlap_start_sec = max(item_start / fps, start_sec)
    record = int(round(overlap_start_sec * fps))
    return rng[0], rng[1], record


def _smart_reframe(timeline: Any, log: LogFn) -> None:
    try:
        n = int(timeline.GetTrackCount("video") or 0)
    except Exception:
        return
    ok = 0
    fail = 0
    for track in range(1, n + 1):
        items = timeline.GetItemListInTrack("video", track) or []
        for item in items:
            try:
                if item.SmartReframe():
                    ok += 1
                else:
                    fail += 1
            except Exception:
                fail += 1
    log("  Smart Reframe : {0} ok, {1} échec(s).".format(ok, fail))
    if fail:
        log("  Échecs : Studio + Neural Engine requis, timeline déjà en 9:16.")


def _captions_on_timeline(
    resolve: Any,
    timeline: Any,
    video_items: Sequence[Any],
    cues: Sequence[dict],
    style_id: str,
    fps: float,
    log: LogFn,
) -> None:
    fusion_ok = False
    if video_items:
        fusion_ok = fusion_titles.apply_fusion_captions(video_items[0], cues, style_id, fps, log)
    if fusion_ok:
        return
    log("  Fallback sous-titres Resolve (incrustation Deliver).")
    try:
        settings = None
        try:
            settings = {
                resolve.SUBTITLE_LANGUAGE: resolve.AUTO_CAPTION_FRENCH,
                resolve.SUBTITLE_CAPTION_PRESET: resolve.AUTO_CAPTION_SUBTITLE_DEFAULT,
                resolve.SUBTITLE_CHARS_PER_LINE: 28,
                resolve.SUBTITLE_LINE_BREAK: resolve.AUTO_CAPTION_LINE_DOUBLE,
            }
        except Exception:
            settings = None
        if settings:
            timeline.CreateSubtitlesFromAudio(settings)
        else:
            timeline.CreateSubtitlesFromAudio()
    except Exception as exc:
        log("  Sous-titres extraits : {0}".format(exc))
