"""Voice Isolation + preset Fairlight (nivellement Studio)."""

from __future__ import annotations

from typing import Any


def normalize_timeline_audio(project: Any, timeline: Any, amount: int, preset_name: str, log) -> None:
    """
    Équilibre la parole sur la timeline extraite.

    L'API n'expose pas un loudnorm LUFS : on active Voice Isolation
    (Neural Engine) et on applique un preset Fairlight s'il existe.
    """
    amt = max(0, min(100, int(amount)))
    _voice_isolation_tracks(timeline, amt, log)
    _voice_isolation_clips(timeline, amt, log)
    name = (preset_name or "").strip()
    if not name:
        return
    try:
        presets = list(project.GetFairlightPresets() or [])
    except Exception:
        presets = []
    match = _match_preset(name, presets)
    if not match:
        log(
            "Preset Fairlight « {0} » introuvable. "
            "Créez-le (Normalize / Dynamics) pour un vrai nivellement LUFS.".format(name)
        )
        return
    try:
        project.SetCurrentTimeline(timeline)
        ok = project.ApplyFairlightPresetToCurrentTimeline(match)
        if ok:
            log("Preset Fairlight appliqué : {0}".format(match))
        else:
            log("Preset Fairlight refusé : {0}".format(match))
    except Exception as exc:
        log("Fairlight : {0}".format(exc))


def _voice_isolation_tracks(timeline: Any, amount: int, log) -> None:
    try:
        n = int(timeline.GetTrackCount("audio") or 0)
    except Exception:
        return
    state = {"isEnabled": True, "amount": amount}
    applied = 0
    for idx in range(1, n + 1):
        try:
            if timeline.SetVoiceIsolationState(idx, state):
                applied += 1
        except Exception:
            continue
    if applied:
        log("Voice Isolation pistes audio : {0} (intensité {1}).".format(applied, amount))


def _voice_isolation_clips(timeline: Any, amount: int, log) -> None:
    state = {"isEnabled": True, "amount": amount}
    try:
        n = int(timeline.GetTrackCount("audio") or 0)
    except Exception:
        return
    count = 0
    for idx in range(1, n + 1):
        items = timeline.GetItemListInTrack("audio", idx) or []
        for item in items:
            try:
                if item.SetVoiceIsolationState(state):
                    count += 1
            except Exception:
                continue
    if count:
        log("Voice Isolation clips : {0}.".format(count))


def _match_preset(wanted: str, presets) -> str:
    folded = wanted.strip().lower()
    names = []
    for entry in presets:
        if isinstance(entry, str):
            names.append(entry)
        elif isinstance(entry, dict):
            names.append(str(entry.get("name") or entry.get("Name") or ""))
        else:
            names.append(str(entry))
    for name in names:
        if name.lower() == folded:
            return name
    for name in names:
        if folded in name.lower():
            return name
    return ""
