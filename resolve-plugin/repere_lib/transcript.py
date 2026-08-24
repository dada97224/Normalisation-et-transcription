"""Lecture / génération de la transcription Resolve (sous-titres FR)."""

from __future__ import annotations

from typing import Any, List

from .extract import frames_to_seconds, parse_fps


def timeline_fps(timeline: Any) -> float:
    """Framerate de la timeline courante."""
    try:
        return parse_fps(timeline.GetSetting("timelineFrameRate"))
    except Exception:
        return 25.0


def read_subtitle_segments(timeline: Any) -> List[dict]:
    """Lit les clips de piste sous-titre (GetName = texte)."""
    fps = timeline_fps(timeline)
    segments: List[dict] = []
    try:
        track_count = int(timeline.GetTrackCount("subtitle") or 0)
    except Exception:
        return segments
    for track in range(1, track_count + 1):
        try:
            items = timeline.GetItemListInTrack("subtitle", track) or []
        except Exception:
            continue
        for item in items:
            text = ""
            try:
                text = (item.GetName() or "").strip()
            except Exception:
                text = ""
            if not text:
                continue
            try:
                start_f = float(item.GetStart())
                dur_f = float(item.GetDuration())
            except Exception:
                continue
            start = frames_to_seconds(start_f, fps)
            end = frames_to_seconds(start_f + dur_f, fps)
            if end <= start:
                continue
            segments.append({"start": start, "end": end, "text": text})
    segments.sort(key=lambda s: s["start"])
    return segments


def ensure_french_subtitles(resolve: Any, timeline: Any, log) -> List[dict]:
    """
    Crée des sous-titres FR via Neural Engine si la piste est vide,
    puis relit les segments.
    """
    existing = read_subtitle_segments(timeline)
    if existing:
        log("Transcription déjà présente : {0} cue(s).".format(len(existing)))
        return existing
    log("Génération des sous-titres (français, Neural Engine)…")
    settings = _caption_settings(resolve)
    ok = False
    try:
        if settings is not None:
            ok = bool(timeline.CreateSubtitlesFromAudio(settings))
        else:
            ok = bool(timeline.CreateSubtitlesFromAudio())
    except Exception as exc:
        log("CreateSubtitlesFromAudio a échoué : {0}".format(exc))
        ok = False
    if not ok:
        log("Tentative TranscribeAudio sur les clips source…")
        _transcribe_media_items(timeline, log)
        try:
            if settings is not None:
                timeline.CreateSubtitlesFromAudio(settings)
            else:
                timeline.CreateSubtitlesFromAudio()
        except Exception as exc:
            log("Seconde passe sous-titres échouée : {0}".format(exc))
    segments = read_subtitle_segments(timeline)
    if not segments:
        log("Aucune cue lisible. Vérifiez Studio + extras de transcription.")
    else:
        log("{0} cue(s) de transcription lus.".format(len(segments)))
    return segments


def _caption_settings(resolve: Any):
    """Dictionnaire Auto Caption FR si les constantes existent."""
    try:
        return {
            resolve.SUBTITLE_LANGUAGE: resolve.AUTO_CAPTION_FRENCH,
            resolve.SUBTITLE_CAPTION_PRESET: resolve.AUTO_CAPTION_SUBTITLE_DEFAULT,
            resolve.SUBTITLE_CHARS_PER_LINE: 32,
            resolve.SUBTITLE_LINE_BREAK: resolve.AUTO_CAPTION_LINE_DOUBLE,
        }
    except Exception:
        return None


def _transcribe_media_items(timeline: Any, log) -> None:
    """Déclenche TranscribeAudio sur les MediaPoolItem de la timeline."""
    seen = set()
    try:
        n = int(timeline.GetTrackCount("video") or 0)
    except Exception:
        return
    for track in range(1, n + 1):
        items = timeline.GetItemListInTrack("video", track) or []
        for item in items:
            try:
                mpi = item.GetMediaPoolItem()
            except Exception:
                mpi = None
            if mpi is None:
                continue
            try:
                uid = mpi.GetUniqueId()
            except Exception:
                uid = id(mpi)
            if uid in seen:
                continue
            seen.add(uid)
            try:
                mpi.TranscribeAudio(True)
            except TypeError:
                try:
                    mpi.TranscribeAudio()
                except Exception as exc:
                    log("TranscribeAudio : {0}".format(exc))
            except Exception as exc:
                log("TranscribeAudio : {0}".format(exc))
