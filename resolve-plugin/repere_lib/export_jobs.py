"""File Deliver : un master 9:16 puis copies par réseau."""

from __future__ import annotations

import os
import shutil
import time
from typing import Any, List, Sequence

from .platforms import master_social_settings


def queue_and_render(
    project: Any,
    timeline: Any,
    export_dir: str,
    base_name: str,
    platforms: Sequence[str],
    fps: float,
    wait: bool,
    log,
) -> List[str]:
    """
    Encode la timeline courante en H.264 1080×1920, puis duplique
    le fichier dans instagram/ tiktok/ facebook/ linkedin/.
    """
    if not platforms:
        log("Aucun réseau sélectionné : pas d'export.")
        return []
    os.makedirs(export_dir, exist_ok=True)
    master_dir = os.path.join(export_dir, "_masters")
    os.makedirs(master_dir, exist_ok=True)
    project.SetCurrentTimeline(timeline)
    _select_h264(project, log)
    try:
        project.SetCurrentRenderMode(1)
    except Exception:
        pass
    settings = master_social_settings(master_dir, base_name, fps)
    try:
        project.SetRenderSettings(settings)
    except Exception as exc:
        log("SetRenderSettings : {0}".format(exc))
    job_id = project.AddRenderJob()
    if not job_id:
        log("Impossible d'ajouter le job Deliver ({0}).".format(base_name))
        return []
    log("Job Deliver {0} → {1}".format(job_id, base_name))
    if not wait:
        log("Job en file. Lancez le rendu depuis Deliver (ou cochez Attendre).")
        return [str(job_id)]
    try:
        project.StartRendering([job_id], True)
    except TypeError:
        project.StartRendering(job_id)
    except Exception as exc:
        log("StartRendering : {0}".format(exc))
        return [str(job_id)]
    _wait_render(project, log)
    master = _find_master(master_dir, base_name)
    if not master:
        log("Fichier master introuvable après rendu ({0}).".format(base_name))
        return [str(job_id)]
    copied = _copy_to_platforms(master, export_dir, base_name, platforms, log)
    log("{0} copie(s) réseaux.".format(len(copied)))
    return [str(job_id)]


def _select_h264(project: Any, log) -> None:
    try:
        formats = project.GetRenderFormats() or {}
    except Exception:
        formats = {}
    fmt = "mp4"
    if isinstance(formats, dict):
        for key, ext in formats.items():
            if str(ext).lower() == "mp4" or str(key).lower() == "mp4":
                fmt = key
                break
    codec = "H264"
    try:
        codecs = project.GetRenderCodecs(fmt) or {}
    except Exception:
        codecs = {}
    if isinstance(codecs, dict):
        for label, name in codecs.items():
            blob = "{0} {1}".format(label, name).lower()
            if "h264" in blob or "h.264" in blob:
                codec = name
                break
    try:
        ok = project.SetCurrentRenderFormatAndCodec(fmt, codec)
        if not ok:
            log("Codec {0}/{1} refusé, preset Deliver courant conservé.".format(fmt, codec))
    except Exception as exc:
        log("Format/codec : {0}".format(exc))


def _wait_render(project: Any, log) -> None:
    log("Rendu en cours…")
    idle = 0
    while True:
        try:
            busy = bool(project.IsRenderingInProgress())
        except Exception:
            break
        if not busy:
            idle += 1
            if idle >= 2:
                break
        else:
            idle = 0
        time.sleep(0.8)
    log("Rendu terminé.")


def _find_master(master_dir: str, base_name: str) -> str:
    if not os.path.isdir(master_dir):
        return ""
    candidates = []
    for name in os.listdir(master_dir):
        lower = name.lower()
        if not lower.endswith((".mp4", ".mov", ".mxf")):
            continue
        if base_name.lower() in lower or os.path.splitext(name)[0] == base_name:
            path = os.path.join(master_dir, name)
            candidates.append((os.path.getmtime(path), path))
    if not candidates:
        return ""
    candidates.sort(reverse=True)
    return candidates[0][1]


def _copy_to_platforms(
    master: str,
    export_dir: str,
    base_name: str,
    platforms: Sequence[str],
    log,
) -> List[str]:
    ext = os.path.splitext(master)[1] or ".mp4"
    out_paths: List[str] = []
    for plat in platforms:
        folder = os.path.join(export_dir, plat)
        os.makedirs(folder, exist_ok=True)
        dest = os.path.join(folder, base_name + ext)
        try:
            shutil.copy2(master, dest)
            out_paths.append(dest)
            log("  {0}".format(dest))
        except Exception as exc:
            log("Copie {0} : {1}".format(plat, exc))
    return out_paths
