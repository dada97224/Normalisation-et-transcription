# Repère

Studio web **local** pour importer un média, le niveler **par zones** (pas un seul gain LUFS), le transcrire, puis extraire des extraits sociaux dans la même fenêtre.

```powershell
git clone https://github.com/dada97224/Normalisation-et-transcription.git
cd Normalisation-et-transcription
```

## Prérequis

- Python 3.12 (`py`)
- Node 24
- FFmpeg dans le PATH (`winget install Gyan.FFmpeg`, puis **rouvrir le terminal**)
- GPU NVIDIA optionnel : Whisper tourne en CUDA et l’export vidéo en NVENC si une RTX est détectée

## Lancement

### API (terminal 1)

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
.\.venv\Scripts\uvicorn app.main:app --reload --port 8000
```

### Interface (terminal 2)

```powershell
cd frontend
npm install
npm run dev
```

Ouvrez [http://localhost:5173](http://localhost:5173).

## Usage

1. Glissez un fichier (vidéo ou audio) **ou** collez un lien YouTube / URL directe / flux RSS podcast.
2. L’analyse affiche le LUFS intégré et les min/max par zones.
3. **Nivellement** sur un profil (YouTube, Spotify, TV EBU, Shorts…) : correction locale des passages trop faibles ou trop forts, puis trim à la cible + limiteur true-peak.
4. **Transcrire** (Whisper local par défaut, ou API OpenAI si `OPENAI_API_KEY` dans `backend/.env`).
5. Trois ou quatre cartes sous le lecteur : un clic lance **ce même lecteur** sur la plage. Exportez l’extrait actif.

## Plugin DaVinci Resolve Studio

Le dossier `resolve-plugin/` contient un **Workflow Integration** (Workspace → Workflow Integrations → RepereClips) : extraits viral / intéressant / promotionnel / éducatif à partir de la transcription française, timelines 1080×1920, Smart Reframe, sous-titres, Voice Isolation, export Instagram / TikTok / Facebook / LinkedIn.

Voir [resolve-plugin/README.md](resolve-plugin/README.md).

## Notes

- Premier lancement de Whisper : téléchargement du modèle `large-v3` (sur RTX 3090, CUDA/NVENC sont détectés automatiquement).
- Pas d’import de catalogues DRM (Spotify / Apple Music). Le profil Spotify sert à **livrer** votre fichier à −14 LUFS.
- Les données restent dans `backend/data/`.
