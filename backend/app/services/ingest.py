"""Ingest unifié : fichier local, URL yt-dlp, RSS podcast, média HTTP direct."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

import feedparser
import httpx

from app.services import ffmpeg as ff

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
AUDIO_EXT = {".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg", ".opus", ".aiff", ".wma"}
DIRECT_EXT = VIDEO_EXT | AUDIO_EXT

# Sites que yt-dlp sait extraire (v1)
KNOWN_HOSTS = (
    "youtube.com",
    "youtu.be",
    "vimeo.com",
    "dailymotion.com",
    "twitch.tv",
    "tiktok.com",
    "instagram.com",
)


class IngestError(RuntimeError):
    """Échec d'import (lien privé, format, réseau)."""


def classify_url(url: str) -> str:
    """Devine le type d'entrée : rss, extractor, direct, unknown."""
    parsed = urlparse(url)
    path = (parsed.path or "").lower()
    host = (parsed.netloc or "").lower()
    suffix = Path(path).suffix
    if suffix in {".xml", ".rss", ".atom"} or "rss" in path or "/feed" in path:
        return "rss"
    if any(h in host for h in KNOWN_HOSTS):
        return "extractor"
    if suffix in DIRECT_EXT:
        return "direct"
    return "unknown"


def inspect_url(url: str) -> dict:
    """Prévisualise une URL sans tout télécharger."""
    kind = classify_url(url)
    if kind == "rss" or kind == "unknown":
        rss = try_parse_rss(url)
        if rss:
            return rss
    if kind in {"extractor", "unknown"}:
        info = yt_dlp_info(url)
        if info:
            return info
    if kind == "direct":
        return {
            "type": "direct",
            "title": Path(urlparse(url).path).name or url,
            "url": url,
        }
    raise IngestError(
        "URL non reconnue. Collez un lien YouTube, un fichier média direct, "
        "ou l'adresse d'un flux RSS de podcast."
    )


def try_parse_rss(url: str) -> dict | None:
    """Liste les épisodes si l'URL est un flux RSS."""
    parsed = feedparser.parse(url)
    if parsed.bozo and not parsed.entries:
        return None
    if not parsed.entries:
        return None
    feed_title = (parsed.feed.get("title") or "Podcast").strip()
    episodes = []
    for entry in parsed.entries[:80]:
        enclosure = _enclosure(entry)
        if not enclosure:
            continue
        duration = _entry_duration(entry)
        episodes.append(
            {
                "title": (entry.get("title") or "Épisode").strip(),
                "url": enclosure,
                "published": entry.get("published") or entry.get("updated"),
                "duration": duration,
            }
        )
    if not episodes:
        return None
    return {"type": "rss", "title": feed_title, "episodes": episodes}


def _enclosure(entry) -> str | None:
    for enc in entry.get("enclosures") or []:
        href = enc.get("href") or enc.get("url")
        if href:
            return href
    for link in entry.get("links") or []:
        if link.get("rel") == "enclosure" and link.get("href"):
            return link["href"]
        href = link.get("href") or ""
        if Path(urlparse(href).path).suffix.lower() in DIRECT_EXT:
            return href
    return None


def _entry_duration(entry) -> float | None:
    itunes = entry.get("itunes_duration")
    if not itunes:
        return None
    parts = str(itunes).split(":")
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return None
    if len(nums) == 3:
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    if len(nums) == 2:
        return nums[0] * 60 + nums[1]
    if len(nums) == 1:
        return float(nums[0])
    return None


def yt_dlp_info(url: str) -> dict | None:
    """Métadonnées sans téléchargement (yt-dlp)."""
    try:
        from yt_dlp import YoutubeDL
    except ImportError as exc:
        raise IngestError("yt-dlp n'est pas installé.") from exc
    opts = {"quiet": True, "noplaylist": True, "skip_download": True, "no_warnings": True}
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception:
        return None
    if not info:
        return None
    return {
        "type": "extractor",
        "title": info.get("title") or url,
        "duration": info.get("duration"),
        "extractor": info.get("extractor_key") or info.get("extractor"),
        "url": url,
        "thumbnail": info.get("thumbnail"),
    }


def download_url(url: str, dest_dir: Path, progress_cb=None) -> Path:
    """Télécharge via yt-dlp (extracteur) ou HTTP (fichier direct)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    kind = classify_url(url)
    if kind == "direct":
        return download_http(url, dest_dir, progress_cb=progress_cb)
    # On tente yt-dlp d'abord, HTTP en secours
    try:
        return download_ytdlp(url, dest_dir, progress_cb=progress_cb)
    except IngestError:
        if kind == "extractor":
            raise
        return download_http(url, dest_dir, progress_cb=progress_cb)


def download_ytdlp(url: str, dest_dir: Path, progress_cb=None) -> Path:
    """Télécharge une page média (YouTube, Vimeo, …) en fichier local."""
    from yt_dlp import YoutubeDL

    template = str(dest_dir / "%(id)s.%(ext)s")

    def hook(d):
        if not progress_cb:
            return
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            if total:
                progress_cb(min(0.9, done / total))
        if d.get("status") == "finished":
            progress_cb(0.95)

    opts = {
        "outtmpl": template,
        "noplaylist": True,
        "merge_output_format": "mp4",
        "format": "bv*+ba/b",
        "progress_hooks": [hook],
        "quiet": True,
        "no_warnings": True,
        "ffmpeg_location": str(Path(ff.ffmpeg_bin()).parent),
    }
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
    except Exception as exc:
        raise IngestError(_humanize_ytdlp(exc)) from exc
    path = Path(filename)
    if not path.exists():
        # Fusion mp4 possible
        mp4 = path.with_suffix(".mp4")
        if mp4.exists():
            return mp4
        files = list(dest_dir.glob("*"))
        files = [f for f in files if f.is_file() and f.suffix.lower() in DIRECT_EXT]
        if files:
            return max(files, key=lambda p: p.stat().st_mtime)
        raise IngestError("Téléchargement terminé mais aucun fichier média trouvé.")
    return path


def download_http(url: str, dest_dir: Path, progress_cb=None) -> Path:
    """Télécharge un .mp4 / .mp3 (ou enclosure de podcast)."""
    parsed = urlparse(url)
    name = Path(parsed.path).name or "media.bin"
    name = re.sub(r"[^\w.\-]+", "_", name)[:120]
    dest = dest_dir / name
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=120.0) as resp:
            if resp.status_code >= 400:
                raise IngestError(f"Téléchargement HTTP {resp.status_code}.")
            ctype = (resp.headers.get("content-type") or "").lower()
            if "html" in ctype:
                raise IngestError("Cette URL pointe vers une page HTML, pas un fichier média.")
            total = int(resp.headers.get("content-length") or 0)
            done = 0
            with dest.open("wb") as handle:
                for chunk in resp.iter_bytes(1024 * 256):
                    handle.write(chunk)
                    done += len(chunk)
                    if progress_cb and total:
                        progress_cb(min(0.95, done / total))
    except IngestError:
        raise
    except Exception as exc:
        raise IngestError(f"Échec du téléchargement : {exc}") from exc
    if dest.stat().st_size < 100:
        raise IngestError("Fichier téléchargé vide ou trop petit.")
    return dest


def _humanize_ytdlp(exc: Exception) -> str:
    msg = str(exc)
    lower = msg.lower()
    if "private" in lower:
        return "Cette vidéo est privée."
    if "geo" in lower or "not available" in lower:
        return "Contenu indisponible (géoblocage ou suppression)."
    if "sign in" in lower or "login" in lower:
        return "Ce lien exige une connexion. Utilisez un fichier local."
    return f"Import impossible : {msg[:400]}"
