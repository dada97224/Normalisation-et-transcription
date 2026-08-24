"""Cibles de livraison par plateforme (LUFS intégré, true-peak, encapsulage)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class DeliveryProfile:
    """Un profil décrit la cible sonore et le fichier de sortie."""

    id: str
    label: str
    description: str
    target_lufs: float
    true_peak: float
    # 0 = on préserve la dynamique, 1 = nivellement serré des zones parlées
    leveling_amount: float
    max_boost_db: float
    max_cut_db: float
    sample_rate: int
    audio_codec: str
    audio_bitrate: str
    container: str
    aspect: str  # keep | 9:16 | 1:1
    export_audio_extra: bool  # WAV/MP3 en plus de la vidéo


PROFILES: dict[str, DeliveryProfile] = {
    "youtube": DeliveryProfile(
        id="youtube",
        label="YouTube",
        description="Cible streaming −14 LUFS, true peak −1 dBTP.",
        target_lufs=-14.0,
        true_peak=-1.0,
        leveling_amount=0.85,
        max_boost_db=18.0,
        max_cut_db=12.0,
        sample_rate=48000,
        audio_codec="aac",
        audio_bitrate="192k",
        container="mp4",
        aspect="keep",
        export_audio_extra=False,
    ),
    "spotify": DeliveryProfile(
        id="spotify",
        label="Spotify",
        description="Livraison −14 LUFS (vidéo + fichiers audio WAV/MP3).",
        target_lufs=-14.0,
        true_peak=-1.0,
        leveling_amount=0.8,
        max_boost_db=18.0,
        max_cut_db=12.0,
        sample_rate=44100,
        audio_codec="aac",
        audio_bitrate="256k",
        container="mp4",
        aspect="keep",
        export_audio_extra=True,
    ),
    "apple_podcasts": DeliveryProfile(
        id="apple_podcasts",
        label="Apple Podcasts",
        description="Parole −16 LUFS, true peak −1 dBTP.",
        target_lufs=-16.0,
        true_peak=-1.0,
        leveling_amount=0.8,
        max_boost_db=18.0,
        max_cut_db=12.0,
        sample_rate=44100,
        audio_codec="aac",
        audio_bitrate="192k",
        container="mp4",
        aspect="keep",
        export_audio_extra=True,
    ),
    "tv_ebu": DeliveryProfile(
        id="tv_ebu",
        label="TV Europe (EBU R128)",
        description="−23 LUFS ±0,5, 48 kHz, nivellement plus doux.",
        target_lufs=-23.0,
        true_peak=-1.0,
        leveling_amount=0.45,
        max_boost_db=12.0,
        max_cut_db=10.0,
        sample_rate=48000,
        audio_codec="aac",
        audio_bitrate="256k",
        container="mp4",
        aspect="keep",
        export_audio_extra=False,
    ),
    "tv_atsc": DeliveryProfile(
        id="tv_atsc",
        label="TV US (ATSC A/85)",
        description="−24 LKFS, true peak −2 dBTP.",
        target_lufs=-24.0,
        true_peak=-2.0,
        leveling_amount=0.45,
        max_boost_db=12.0,
        max_cut_db=10.0,
        sample_rate=48000,
        audio_codec="aac",
        audio_bitrate="256k",
        container="mp4",
        aspect="keep",
        export_audio_extra=False,
    ),
    "social": DeliveryProfile(
        id="social",
        label="Reels / TikTok / Shorts",
        description="−14 LUFS, nivellement serré, option 9:16.",
        target_lufs=-14.0,
        true_peak=-1.0,
        leveling_amount=0.95,
        max_boost_db=18.0,
        max_cut_db=12.0,
        sample_rate=48000,
        audio_codec="aac",
        audio_bitrate="192k",
        container="mp4",
        aspect="9:16",
        export_audio_extra=False,
    ),
}


def get_profile(profile_id: str) -> DeliveryProfile:
    """Retourne un profil ou lève une erreur explicite."""
    if profile_id not in PROFILES:
        connus = ", ".join(PROFILES)
        raise KeyError(f"Profil inconnu: {profile_id}. Disponibles: {connus}")
    return PROFILES[profile_id]


def list_profiles() -> list[dict]:
    """Sérialise les profils pour l'API."""
    out = []
    for p in PROFILES.values():
        out.append(
            {
                "id": p.id,
                "label": p.label,
                "description": p.description,
                "target_lufs": p.target_lufs,
                "true_peak": p.true_peak,
                "leveling_amount": p.leveling_amount,
                "aspect": p.aspect,
                "export_audio_extra": p.export_audio_extra,
            }
        )
    return out
