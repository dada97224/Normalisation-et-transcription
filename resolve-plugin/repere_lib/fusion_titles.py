"""Sous-titres stylés via une comp Fusion (Text+ + Merge) sur le clip vidéo."""

from __future__ import annotations

from typing import Any, Sequence

from .captions import get_style


def apply_fusion_captions(video_item: Any, cues: Sequence[dict], style_id: str, fps: float, log) -> bool:
    """
    Ajoute un Text+ keyframé sur le clip (durée = clip entier).

    Si Fusion refuse les outils, on retourne False : le pipeline
    gardera les sous-titres Resolve + incrustation Deliver.
    """
    if not cues:
        return False
    style = get_style(style_id)
    try:
        comp = video_item.AddFusionComp()
    except Exception as exc:
        log("AddFusionComp : {0}".format(exc))
        return False
    if not comp:
        log("Pas de composition Fusion sur le clip.")
        return False
    try:
        media_in = _find_tool(comp, ("MediaIn1", "MediaIn"))
        media_out = _find_tool(comp, ("MediaOut1", "MediaOut"))
        text = comp.AddTool("TextPlus")
        merge = comp.AddTool("Merge")
        if text is None or merge is None:
            log("Outils TextPlus/Merge indisponibles.")
            return False
        _style_textplus(text, style)
        _keyframe_cues(text, cues, fps)
        _wire_overlay(media_in, text, merge, media_out)
        log("Sous-titres Fusion ({0}) : {1} cue(s).".format(style["label"], len(cues)))
        return True
    except Exception as exc:
        log("Fusion titres : {0}".format(exc))
        return False


def _find_tool(comp: Any, names) -> Any:
    for name in names:
        try:
            tool = comp.FindTool(name)
        except Exception:
            tool = None
        if tool:
            return tool
    try:
        tools = comp.GetToolList(False)
    except Exception:
        tools = None
    if isinstance(tools, dict):
        for tool in tools.values():
            try:
                ident = tool.GetAttrs()["TOOLS_Name"]
            except Exception:
                ident = ""
            if ident in names:
                return tool
    return None


def _style_textplus(text: Any, style: dict) -> None:
    size = float(style["size"])
    fill = style["fill"]
    outline = style["outline"]
    y = float(style["y"])
    _set(text, "StyledText", "")
    _set(text, "Font", style["font"])
    _set(text, "Style", "Bold" if style["bold"] else "Regular")
    _set(text, "Size", size)
    _set(text, "VerticalJustificationNew", 0)
    _set(text, "HorizontalJustificationNew", 1)
    _set(text, "Center", {1: 0.5, 2: y, 3: 0.0})
    _set(text, "Red1", fill[0])
    _set(text, "Green1", fill[1])
    _set(text, "Blue1", fill[2])
    _set(text, "Enabled2", 1)
    _set(text, "Red2", outline[0])
    _set(text, "Green2", outline[1])
    _set(text, "Blue2", outline[2])
    _set(text, "Thickness2", float(style["outline_w"]))
    if style.get("box"):
        _set(text, "Enabled4", 1)
        _set(text, "Red4", 0.0)
        _set(text, "Green4", 0.0)
        _set(text, "Blue4", 0.0)
        _set(text, "Alpha4", 0.55)


def _keyframe_cues(text: Any, cues: Sequence[dict], fps: float) -> None:
    rate = fps if fps > 1 else 25.0
    # Vide avant la première cue
    _set_at(text, "StyledText", 0, "")
    last_end = 0
    for cue in cues:
        f0 = max(0, int(round(float(cue["start"]) * rate)))
        f1 = max(f0 + 1, int(round(float(cue["end"]) * rate)))
        if f0 > last_end:
            _set_at(text, "StyledText", last_end, "")
        _set_at(text, "StyledText", f0, cue["text"])
        last_end = f1
    _set_at(text, "StyledText", last_end, "")


def _wire_overlay(media_in: Any, text: Any, merge: Any, media_out: Any) -> None:
    if media_in is not None:
        try:
            merge.Background = media_in.Output
        except Exception:
            _connect(merge, "Background", media_in)
    try:
        merge.Foreground = text.Output
    except Exception:
        _connect(merge, "Foreground", text)
    if media_out is not None:
        try:
            media_out.Input = merge.Output
        except Exception:
            _connect(media_out, "Input", merge)


def _connect(dst: Any, input_name: str, src: Any) -> None:
    try:
        dst.ConnectInput(input_name, src)
    except Exception:
        pass


def _set(tool: Any, name: str, value: Any) -> None:
    try:
        tool.SetInput(name, value)
        return
    except Exception:
        pass
    try:
        setattr(tool, name, value)
    except Exception:
        pass
    try:
        tool[name] = value
    except Exception:
        pass


def _set_at(tool: Any, name: str, frame: int, value: Any) -> None:
    try:
        tool.SetInput(name, value, frame)
        return
    except Exception:
        pass
    try:
        tool[name][frame] = value
    except Exception:
        pass
    try:
        getattr(tool, name)[frame] = value
    except Exception:
        _set(tool, name, value)
