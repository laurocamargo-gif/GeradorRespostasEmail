"""Transcrição local do áudio com faster-whisper (nada sai da máquina)."""
from pathlib import Path
from typing import Callable

import numpy as np


def transcrever(audio_pcm: Path, modelo: str, pasta_modelos: str,
                progresso: Callable[[float], None] | None = None) -> list[dict]:
    from faster_whisper import WhisperModel  # import tardio: é pesado

    audio = np.fromfile(audio_pcm, dtype=np.int16).astype(np.float32) / 32768.0
    total = len(audio) / 16000 or 1
    m = WhisperModel(modelo, device="cpu", compute_type="int8", download_root=pasta_modelos)
    segmentos, _ = m.transcribe(audio, language="pt", beam_size=5, vad_filter=True)
    saida = []
    for s in segmentos:
        saida.append({"inicio": round(s.start, 1), "fim": round(s.end, 1), "texto": s.text.strip()})
        if progresso:
            progresso(min(s.end / total, 1.0))
    return saida


def como_texto(segmentos: list[dict]) -> str:
    return "\n".join(f"[{_mmss(s['inicio'])}-{_mmss(s['fim'])}] {s['texto']}" for s in segmentos)


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(t % 60):02d}"
