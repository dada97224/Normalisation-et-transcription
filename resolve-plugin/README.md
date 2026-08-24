# Workflow Integration Resolve — Repère

Plugin **DaVinci Resolve Studio** : à partir de la timeline ouverte, il repère des extraits (viral, intéressant, promotionnel, éducatif) sur la **transcription française**, les pose en **1080×1920**, lance **Smart Reframe**, habitue les **sous-titres**, **équilibre l’audio**, puis prépare l’export **Instagram / TikTok / Facebook / LinkedIn**.

Studio uniquement (Neural Engine : transcription, Smart Reframe, Voice Isolation).

## Installation

Copiez **tout** le dossier `resolve-plugin` (le fichier `RepereClips.py` **et** le dossier `repere_lib`) dans :

| OS | Dossier |
|---|---|
| Windows | `%PROGRAMDATA%\Blackmagic Design\DaVinci Resolve\Support\Workflow Integration Plugins\` |
| macOS | `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Workflow Integration Plugins/` |
| Linux | scripts OK : `~/.local/share/DaVinciResolve/Support/Workflow Integration Plugins/` (Electron non supporté) |

Scripts fournis :

```bash
# macOS / Linux
bash resolve-plugin/install.sh
```

```powershell
# Windows (PowerShell en admin si ProgramData est protégé)
.\resolve-plugin\install.ps1
```

Redémarrez Resolve. Menu **Workspace → Workflow Integrations → RepereClips**.

## Prérequis dans Resolve

1. Projet **Studio**, timeline source ouverte (rush horizontal).
2. Préférences → **Général** → scripting externe au moins **Local**.
3. Extras IA (transcription) installés si CreateSubtitlesFromAudio refuse.
4. Optionnel : un preset Fairlight nommé **Repère Social** (Normalize vers −14 LUFS, limiteur). L’API n’a pas de loudnorm LUFS natif : sans preset, le plugin active **Voice Isolation**.

## Usage

1. **Analyser** — sous-titres FR si absents, scoring, marqueurs colorés sur la source.
2. Décochez les extraits à ignorer.
3. **Timelines 9:16** — une timeline par extrait, Smart Reframe, titres Fusion (ou sous-titres Resolve), audio.
4. **Exporter** — un master H.264 1080×1920, recopié dans `instagram/`, `tiktok/`, `facebook/`, `linkedin/`.
5. **Tout enchaîner** fait les trois étapes.

## Limites API (honnêtes)

- Smart Reframe = mode **Auto** (pas de point de référence manuel).
- Styles de sous-titres = Text+ Fusion ; si Fusion refuse, incrustation Deliver des sous-titres Resolve.
- Nivellement LUFS précis = preset Fairlight ; Voice Isolation seul n’est pas un EBU R128.
- Un encode master, copies par réseau (mêmes specs 9:16). LinkedIn vise −16 LUFS via le preset si vous en créez un dédié.

## Dossier d’export

Par défaut `~/Videos/Repere` (ou `~/Movies/Repere`). Structure :

```text
Repere/
  _masters/Repere_viral_01_….mp4
  instagram/
  tiktok/
  facebook/
  linkedin/
```
