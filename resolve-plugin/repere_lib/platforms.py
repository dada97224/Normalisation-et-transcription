"""Profils d'export réseaux sociaux (1080×1920)."""

from __future__ import annotations

from typing import Dict, List, Tuple

PLATFORM_ORDER: Tuple[str, ...] = ("instagram", "tiktok", "facebook", "linkedin")

PLATFORMS: Dict[str, dict] = {
    "instagram": {
        "id": "instagram",
        "label": "Instagram Reels",
        "folder": "instagram",
        "width": 1080,
        "height": 1920,
        "fps_pref": 30.0,
        "format": "mp4",
        "codec": "H264",
        "quality": "High",
        "audio_codec": "aac",
        "audio_hz": 48000,
        "max_seconds": 90.0,
        "lufs": -14.0,
    },
    "tiktok": {
        "id": "tiktok",
        "label": "TikTok",
        "folder": "tiktok",
        "width": 1080,
        "height": 1920,
        "fps_pref": 30.0,
        "format": "mp4",
        "codec": "H264",
        "quality": "High",
        "audio_codec": "aac",
        "audio_hz": 48000,
        "max_seconds": 180.0,
        "lufs": -14.0,
    },
    "facebook": {
        "id": "facebook",
        "label": "Facebook Reels",
        "folder": "facebook",
        "width": 1080,
        "height": 1920,
        "fps_pref": 30.0,
        "format": "mp4",
        "codec": "H264",
        "quality": "High",
        "audio_codec": "aac",
        "audio_hz": 48000,
        "max_seconds": 90.0,
        "lufs": -14.0,
    },
    "linkedin": {
        "id": "linkedin",
        "label": "LinkedIn",
        "folder": "linkedin",
        "width": 1080,
        "height": 1920,
        "fps_pref": 30.0,
        "format": "mp4",
        "codec": "H264",
        "quality": "Best",
        "audio_codec": "aac",
        "audio_hz": 48000,
        "max_seconds": 90.0,
        "lufs": -16.0,
    },
}


def list_platforms() -> List[dict]:
    """Sérialise les plateformes pour l'UI."""
    return [dict(PLATFORMS[k]) for k in PLATFORM_ORDER]


def get_platform(platform_id: str) -> dict:
    """Retourne un profil ou lève une erreur explicite."""
    if platform_id not in PLATFORMS:
        connues = ", ".join(PLATFORM_ORDER)
        raise KeyError("Plateforme inconnue: {0}. Connues: {1}".format(platform_id, connues))
    return PLATFORMS[platform_id]


def render_settings(platform_id: str, target_dir: str, custom_name: str, fps: float) -> dict:
    """Réglages Deliver pour un export 9:16."""
    p = get_platform(platform_id)
    rate = fps if fps and fps > 1 else p["fps_pref"]
    return {
        "SelectAllFrames": True,
        "TargetDir": target_dir,
        "CustomName": custom_name,
        "ExportVideo": True,
        "ExportAudio": True,
        "FormatWidth": p["width"],
        "FormatHeight": p["height"],
        "FrameRate": float(rate),
        "PixelAspectRatio": "square",
        "VideoQuality": p["quality"],
        "AudioCodec": p["audio_codec"],
        "AudioSampleRate": p["audio_hz"],
        "EncodingProfile": "High",
        "NetworkOptimization": True,
        "ExportSubtitle": True,
        "SubtitleFormat": "BurnIn",
        "ReplaceExistingFilesInPlace": True,
    }


def master_social_settings(target_dir: str, custom_name: str, fps: float) -> dict:
    """Un encodeur commun Reels/TikTok (copies ensuite par réseau)."""
    return render_settings("instagram", target_dir, custom_name, fps)
