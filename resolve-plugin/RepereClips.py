"""
Repère — Workflow Integration DaVinci Resolve Studio

À copier dans le dossier Workflow Integration Plugins (voir README).
Lancé depuis Workspace → Workflow Integrations → RepereClips
"""

from __future__ import annotations

import os
import sys
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from repere_lib.ui import launch  # noqa: E402


def _missing(name: str) -> None:
    print("Repère : variable {0} absente. Lancez le script depuis Resolve Studio.".format(name))


def main() -> int:
    # Resolve injecte resolve / project / fusion / bmd au lancement.
    res = globals().get("resolve")
    proj = globals().get("project")
    fu = globals().get("fusion")
    bmd_mod = globals().get("bmd")
    if res is None:
        _missing("resolve")
        return 1
    if proj is None:
        try:
            proj = res.GetProjectManager().GetCurrentProject()
        except Exception:
            proj = None
    if proj is None:
        print("Repère : ouvrez un projet Studio.")
        return 1
    if fu is None:
        try:
            fu = res.Fusion()
        except Exception:
            fu = None
    if fu is None or bmd_mod is None:
        _missing("fusion/bmd")
        return 1
    try:
        return launch(res, proj, fu, bmd_mod)
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
