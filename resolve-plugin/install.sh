#!/usr/bin/env bash
# Copie le plugin dans le dossier Workflow Integration de Resolve.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
CANDIDATES=(
  "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Workflow Integration Plugins"
  "$HOME/Library/Application Support/Blackmagic Design/DaVinci Resolve/Workflow Integration Plugins"
  "$HOME/.local/share/DaVinciResolve/Support/Workflow Integration Plugins"
  "/opt/resolve/Workflow Integration Plugins"
  "/home/resolve/Workflow Integration Plugins"
)

DEST=""
for path in "${CANDIDATES[@]}"; do
  parent="$(dirname "$path")"
  if [[ -d "$parent" || -d "$path" ]]; then
    DEST="$path"
    break
  fi
done

if [[ -z "$DEST" ]]; then
  DEST="${CANDIDATES[2]}"
  echo "Resolve non détecté ; installation vers $DEST"
fi

mkdir -p "$DEST"
cp -R "$ROOT/RepereClips.py" "$ROOT/repere_lib" "$DEST/"
echo "Installé dans : $DEST"
echo "Redémarrez DaVinci Resolve Studio, puis Workspace → Workflow Integrations → RepereClips."
