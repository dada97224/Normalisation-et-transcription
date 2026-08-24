"""Fenêtre UIManager du Workflow Integration Repère."""

from __future__ import annotations

import os
import traceback
from typing import Any, List

from . import captions as captions_mod
from . import classify
from . import pipeline

WINDOW_ID = "RepereClipsWindow"


def launch(resolve: Any, project: Any, fusion: Any, bmd: Any) -> int:
    """Construit la fenêtre et entre dans la boucle d'événements."""
    ui = fusion.UIManager
    dispatcher = bmd.UIDispatcher(ui)
    win = dispatcher.AddWindow(
        {
            "ID": WINDOW_ID,
            "WindowTitle": "Repère — extraits sociaux",
            "Geometry": [120, 80, 860, 720],
        },
        _layout(ui),
    )
    items = win.GetItems()
    _fill_combos(items)
    state = {"moments": [], "analysis": None, "built": [], "ui": ui}

    def log(message: str) -> None:
        box = items.get("log")
        if box is None:
            return
        line = message + "\n"
        try:
            box.Append(message)
            return
        except Exception:
            pass
        prev = ""
        try:
            prev = box.PlainText or ""
        except Exception:
            try:
                prev = box.Text or ""
            except Exception:
                prev = ""
        text = prev + line
        try:
            box.PlainText = text
        except Exception:
            try:
                box.Text = text
            except Exception:
                pass

    def on_close(_ev) -> None:
        dispatcher.ExitLoop()

    def on_analyze(_ev) -> None:
        _run_guarded(log, lambda: _do_analyze(resolve, project, items, state, log))

    def on_build(_ev) -> None:
        _run_guarded(log, lambda: _do_build(resolve, project, items, state, log))

    def on_export(_ev) -> None:
        _run_guarded(log, lambda: _do_export(project, items, state, log))

    def on_all(_ev) -> None:
        _run_guarded(log, lambda: _do_all(resolve, project, items, state, log))

    win.On[WINDOW_ID].Close = on_close
    win.On["btnAnalyze"].Clicked = on_analyze
    win.On["btnBuild"].Clicked = on_build
    win.On["btnExport"].Clicked = on_export
    win.On["btnAll"].Clicked = on_all
    log("Ouvrez la timeline source, puis Analyse.")
    win.Show()
    dispatcher.RunLoop()
    win.Hide()
    return 0


def _layout(ui) -> Any:
    return ui.VGroup(
        [
            ui.Label(
                {
                    "Text": "<b>Repère</b> — transcription FR → extraits 9:16 → Smart Reframe → sous-titres → audio → réseaux",
                    "Weight": 0,
                }
            ),
            ui.HGroup(
                {"Weight": 0},
                [
                    ui.VGroup(
                        {"Weight": 1},
                        [
                            ui.Label({"Text": "Catégories", "Weight": 0}),
                            ui.CheckBox({"ID": "catViral", "Text": "Viral", "Checked": True}),
                            ui.CheckBox({"ID": "catInter", "Text": "Intéressant", "Checked": True}),
                            ui.CheckBox({"ID": "catPromo", "Text": "Promotionnel", "Checked": True}),
                            ui.CheckBox({"ID": "catEduc", "Text": "Éducatif", "Checked": True}),
                        ],
                    ),
                    ui.VGroup(
                        {"Weight": 1},
                        [
                            ui.Label({"Text": "Réseaux", "Weight": 0}),
                            ui.CheckBox({"ID": "platIG", "Text": "Instagram Reels", "Checked": True}),
                            ui.CheckBox({"ID": "platTT", "Text": "TikTok", "Checked": True}),
                            ui.CheckBox({"ID": "platFB", "Text": "Facebook Reels", "Checked": True}),
                            ui.CheckBox({"ID": "platLI", "Text": "LinkedIn", "Checked": True}),
                        ],
                    ),
                    ui.VGroup(
                        {"Weight": 1},
                        [
                            ui.Label({"Text": "Extraits par catégorie", "Weight": 0}),
                            ui.SpinBox({"ID": "perCat", "Value": 3, "Minimum": 1, "Maximum": 8}),
                            ui.Label({"Text": "Style sous-titres", "Weight": 0}),
                            ui.ComboBox({"ID": "styleBox"}),
                            ui.Label({"Text": "Voice Isolation (0–100)", "Weight": 0}),
                            ui.Slider(
                                {
                                    "ID": "isoAmount",
                                    "Value": 75,
                                    "Minimum": 0,
                                    "Maximum": 100,
                                    "Orientation": "Horizontal",
                                }
                            ),
                        ],
                    ),
                ],
            ),
            ui.HGroup(
                {"Weight": 0},
                [
                    ui.Label({"Text": "Preset Fairlight (optionnel)", "Weight": 0}),
                    ui.LineEdit(
                        {
                            "ID": "fairlight",
                            "Text": "Repère Social",
                            "PlaceholderText": "Nom du preset Normalize −14 LUFS",
                        }
                    ),
                ],
            ),
            ui.HGroup(
                {"Weight": 0},
                [
                    ui.Label({"Text": "Dossier export", "Weight": 0}),
                    ui.LineEdit({"ID": "exportDir", "Text": _default_export_dir()}),
                    ui.CheckBox({"ID": "waitRender", "Text": "Attendre le rendu", "Checked": True}),
                ],
            ),
            ui.Label({"Text": "Extraits détectés (décochez pour ignorer)", "Weight": 0}),
            ui.Tree(
                {
                    "ID": "clipTree",
                    "Weight": 2,
                    "AlternatingRowColors": True,
                    "RootIsDecorated": False,
                    "SelectionMode": "ExtendedSelection",
                }
            ),
            ui.HGroup(
                {"Weight": 0},
                [
                    ui.Button({"ID": "btnAnalyze", "Text": "1. Analyser"}),
                    ui.Button({"ID": "btnBuild", "Text": "2. Timelines 9:16"}),
                    ui.Button({"ID": "btnExport", "Text": "3. Exporter"}),
                    ui.Button({"ID": "btnAll", "Text": "Tout enchaîner"}),
                ],
            ),
            ui.TextEdit({"ID": "log", "ReadOnly": True, "Weight": 1}),
        ]
    )


def _fill_combos(items) -> None:
    box = items.get("styleBox")
    if box is None:
        return
    try:
        box.Clear()
    except Exception:
        pass
    for style in captions_mod.list_styles():
        try:
            box.AddItem(style["label"])
        except Exception:
            pass
    tree = items.get("clipTree")
    if tree is None:
        return
    try:
        tree.SetHeaderLabels(["OK", "Catégorie", "In", "Durée", "Accroche"])
        tree.ColumnWidth[0] = 40
        tree.ColumnWidth[1] = 130
        tree.ColumnWidth[2] = 80
        tree.ColumnWidth[3] = 70
    except Exception:
        pass


def _default_export_dir() -> str:
    home = os.path.expanduser("~")
    for name in ("Videos", "Movies", "Vidéos"):
        candidate = os.path.join(home, name, "Repere")
        parent = os.path.join(home, name)
        if os.path.isdir(parent):
            return candidate
    return os.path.join(home, "Repere")


def _enabled_categories(items) -> List[str]:
    mapping = (
        ("catViral", "viral"),
        ("catInter", "interessant"),
        ("catPromo", "promotionnel"),
        ("catEduc", "educatif"),
    )
    out = []
    for widget_id, cat in mapping:
        w = items.get(widget_id)
        checked = True
        if w is not None:
            try:
                checked = bool(w.Checked)
            except Exception:
                checked = True
        if checked:
            out.append(cat)
    return out or list(classify.CATEGORY_ORDER)


def _selected_platforms(items) -> List[str]:
    mapping = (
        ("platIG", "instagram"),
        ("platTT", "tiktok"),
        ("platFB", "facebook"),
        ("platLI", "linkedin"),
    )
    out = []
    for widget_id, plat in mapping:
        w = items.get(widget_id)
        checked = True
        if w is not None:
            try:
                checked = bool(w.Checked)
            except Exception:
                checked = True
        if checked:
            out.append(plat)
    return out


def _style_id(items) -> str:
    box = items.get("styleBox")
    idx = 0
    if box is not None:
        try:
            idx = int(box.CurrentIndex)
        except Exception:
            idx = 0
    order = captions_mod.STYLE_ORDER
    if idx < 0 or idx >= len(order):
        return "clean"
    return order[idx]


def _options(items) -> dict:
    per = 3
    spin = items.get("perCat")
    if spin is not None:
        try:
            per = int(spin.Value)
        except Exception:
            per = 3
    iso = 75
    slider = items.get("isoAmount")
    if slider is not None:
        try:
            iso = int(slider.Value)
        except Exception:
            iso = 75
    fair = "Repère Social"
    line = items.get("fairlight")
    if line is not None:
        try:
            fair = line.Text or fair
        except Exception:
            pass
    export_dir = _default_export_dir()
    dest = items.get("exportDir")
    if dest is not None:
        try:
            export_dir = dest.Text or export_dir
        except Exception:
            pass
    wait = True
    chk = items.get("waitRender")
    if chk is not None:
        try:
            wait = bool(chk.Checked)
        except Exception:
            wait = True
    return {
        "enabled": _enabled_categories(items),
        "per_category": per,
        "style_id": _style_id(items),
        "iso_amount": iso,
        "fairlight_preset": fair,
        "export_dir": export_dir,
        "platforms": _selected_platforms(items),
        "wait_render": wait,
    }


def _populate_tree(items, moments: List[dict], ui=None) -> None:
    tree = items.get("clipTree")
    if tree is None:
        return
    try:
        tree.Clear()
    except Exception:
        pass
    for moment in moments:
        row = None
        try:
            row = tree.NewItem()
        except Exception:
            row = None
        if row is None and ui is not None:
            try:
                row = ui.TreeItem()
            except Exception:
                row = None
        if row is None:
            continue
        label = classify.CATEGORY_LABELS.get(moment["category"], moment["category"])
        dur = max(0.0, float(moment["end"]) - float(moment["start"]))
        try:
            row.CheckState[0] = "Checked"
            row.Text[0] = ""
            row.Text[1] = label
            row.Text[2] = _fmt_tc(moment["start"])
            row.Text[3] = "{0:.0f}s".format(dur)
            row.Text[4] = moment.get("hook") or ""
            tree.AddTopLevelItem(row)
        except Exception:
            continue


def _checked_moments(items, moments: List[dict]) -> List[dict]:
    tree = items.get("clipTree")
    if tree is None:
        return list(moments)
    selected = []
    try:
        count = int(tree.TopLevelItemCount())
    except Exception:
        return list(moments)
    for i in range(count):
        if i >= len(moments):
            break
        try:
            row = tree.TopLevelItem(i)
            state = str(row.CheckState[0])
            if state.lower() in ("unchecked", "0", "false"):
                continue
        except Exception:
            pass
        selected.append(moments[i])
    return selected


def _fmt_tc(seconds: float) -> str:
    s = max(0, int(seconds))
    return "{0:d}:{1:02d}".format(s // 60, s % 60)


def _run_guarded(log, fn) -> None:
    try:
        fn()
    except Exception as exc:
        log("Erreur : {0}".format(exc))
        log(traceback.format_exc())



def _do_analyze(resolve, project, items, state, log) -> None:
    opts = _options(items)
    log("Analyse de la timeline courante…")
    analysis = pipeline.analyze_source(resolve, project, log, opts["enabled"], opts["per_category"])
    state["analysis"] = analysis
    state["moments"] = analysis["moments"]
    state["built"] = []
    _populate_tree(items, analysis["moments"], state.get("ui"))
    log("Cochez les extraits puis Timelines 9:16.")


def _do_build(resolve, project, items, state, log) -> None:
    analysis = state.get("analysis")
    if not analysis:
        raise RuntimeError("Lancez d'abord Analyse.")
    opts = _options(items)
    selected = _checked_moments(items, state.get("moments") or [])
    if not selected:
        raise RuntimeError("Aucun extrait coché.")
    log("Construction des timelines 1080×1920…")
    built = pipeline.build_extracts(
        resolve,
        project,
        analysis,
        selected,
        opts["style_id"],
        opts["iso_amount"],
        opts["fairlight_preset"],
        log,
    )
    state["built"] = built


def _do_export(project, items, state, log) -> None:
    built = state.get("built") or []
    if not built:
        raise RuntimeError("Aucune timeline construite. Étape 2 d'abord.")
    opts = _options(items)
    log("Export réseaux…")
    pipeline.export_extracts(project, built, opts["export_dir"], opts["platforms"], opts["wait_render"], log)


def _do_all(resolve, project, items, state, log) -> None:
    opts = _options(items)
    log("Pipeline complet…")
    result = pipeline.run_all(resolve, project, opts, log)
    state["analysis"] = result["analysis"]
    state["moments"] = result["analysis"]["moments"]
    state["built"] = result["built"]
    _populate_tree(items, state["moments"], state.get("ui"))
