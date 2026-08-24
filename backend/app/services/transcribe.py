"""Transcription : Whisper local (faster-whisper) ou API OpenAI optionnelle."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.config import settings
from app.services.accel import ensure_cuda_dlls, force_cpu_runtime, whisper_runtime


class TranscriptionEngine(Protocol):
    def transcribe(self, audio_path: Path) -> list[dict]: ...


_local_model = None
_local_pipeline = None
_local_runtime: dict | None = None


def transcribe(audio_path: Path, engine: str = "local") -> list[dict]:
    """Retourne des segments {start, end, text}."""
    if engine == "openai":
        return OpenAIEngine().transcribe(audio_path)
    return LocalWhisperEngine().transcribe(audio_path)


def runtime_label() -> str:
    rt = whisper_runtime()
    return f"{rt['label']} · {settings.whisper_model} · {rt['compute_type']}"


def reset_model() -> None:
    """Décharge le modèle (changement CPU/GPU)."""
    global _local_model, _local_pipeline, _local_runtime
    _local_model = None
    _local_pipeline = None
    _local_runtime = None


class LocalWhisperEngine:
    """Whisper via faster-whisper, CUDA (RTX) si cuBLAS est présent."""

    def transcribe(self, audio_path: Path) -> list[dict]:
        ensure_cuda_dlls()
        try:
            return self._run(audio_path)
        except RuntimeError as exc:
            msg = str(exc).lower()
            if "cublas" not in msg and "cuda" not in msg and "cudnn" not in msg:
                raise
            # GPU annoncé mais libs CUDA incomplètes → CPU
            force_cpu_runtime()
            reset_model()
            return self._run(audio_path)

    def _run(self, audio_path: Path) -> list[dict]:
        global _local_model, _local_pipeline, _local_runtime
        from faster_whisper import BatchedInferencePipeline, WhisperModel

        rt = whisper_runtime()
        if _local_model is None or _local_runtime != rt:
            _local_model = WhisperModel(
                settings.whisper_model,
                device=rt["device"],
                compute_type=rt["compute_type"],
            )
            _local_pipeline = None
            if rt["device"] == "cuda":
                _local_pipeline = BatchedInferencePipeline(model=_local_model)
            _local_runtime = rt

        if _local_pipeline is not None:
            segments_iter, _info = _local_pipeline.transcribe(
                str(audio_path),
                batch_size=rt["batch_size"],
                vad_filter=True,
                without_timestamps=False,
            )
        else:
            segments_iter, _info = _local_model.transcribe(
                str(audio_path),
                vad_filter=True,
                word_timestamps=False,
            )

        # Matérialise tout de suite (l'inférence CUDA échoue ici, pas à la construction)
        out = []
        for seg in segments_iter:
            text = (seg.text or "").strip()
            if not text:
                continue
            out.append({"start": float(seg.start), "end": float(seg.end), "text": text})
        return out


class OpenAIEngine:
    """Whisper cloud si une clé OPENAI_API_KEY est configurée."""

    def transcribe(self, audio_path: Path) -> list[dict]:
        key = settings.openai_api_key
        if not key:
            raise RuntimeError(
                "Aucune clé OpenAI. Renseignez OPENAI_API_KEY ou utilisez Whisper local."
            )
        from openai import OpenAI

        client = OpenAI(api_key=key)
        with audio_path.open("rb") as handle:
            result = client.audio.transcriptions.create(
                model="whisper-1",
                file=handle,
                response_format="verbose_json",
                timestamp_granularities=["segment"],
            )
        segments = getattr(result, "segments", None) or []
        out = []
        for seg in segments:
            text = (getattr(seg, "text", None) or "").strip()
            if not text:
                continue
            out.append(
                {
                    "start": float(getattr(seg, "start", 0)),
                    "end": float(getattr(seg, "end", 0)),
                    "text": text,
                }
            )
        if not out and getattr(result, "text", None):
            out.append({"start": 0.0, "end": 0.0, "text": result.text.strip()})
        return out
