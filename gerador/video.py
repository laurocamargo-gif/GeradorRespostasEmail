"""Extração de áudio e de telas do vídeo usando o ffmpeg."""
import json
import os
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

SEM_JANELA = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW no Windows


def _rodar(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, creationflags=SEM_JANELA, **kw)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg falhou ({r.returncode}): {r.stderr.decode(errors='ignore')[-800:]}")
    return r


def duracao(ffmpeg: str, video: Path) -> float:
    ffprobe = str(Path(ffmpeg).with_name(Path(ffmpeg).name.replace("ffmpeg", "ffprobe")))
    try:
        r = _rodar([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(video)])
        return float(json.loads(r.stdout)["format"]["duration"])
    except Exception:
        # Sem ffprobe: o ffmpeg informa a duração no stderr.
        r = subprocess.run([ffmpeg, "-i", str(video)], capture_output=True, creationflags=SEM_JANELA)
        txt = r.stderr.decode(errors="ignore")
        i = txt.find("Duration: ")
        h, m, s = txt[i + 10:i + 21].split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)


def extrair_audio(ffmpeg: str, video: Path, destino: Path) -> Path:
    """Áudio mono 16 kHz em PCM 16 bits (formato que o Whisper usa)."""
    _rodar([ffmpeg, "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
            "-f", "s16le", str(destino)])
    return destino


def _miniaturas(ffmpeg: str, video: Path, fps: float, w=480, h=270) -> np.ndarray:
    r = _rodar([ffmpeg, "-i", str(video), "-vf", f"fps={fps},scale={w}:{h},format=gray",
                "-f", "rawvideo", "-"])
    dados = np.frombuffer(r.stdout, dtype=np.uint8)
    return dados[: len(dados) // (w * h) * (w * h)].reshape(-1, h, w)  # uint8: economiza memória


def selecionar_momentos(ffmpeg: str, video: Path, max_telas: int = 24,
                        intervalo_max: float = 8.0, fps: float = 2.0) -> list[float]:
    """Escolhe os instantes em que a tela muda de forma relevante.

    Mede a fração de pixels que mudou em relação ao último quadro guardado. Assim até um
    menu suspenso abrindo (~0,5% da tela) é detectado, enquanto o movimento do mouse
    (~0,05%) é ignorado. Também guarda um quadro quando passa `intervalo_max` segundos
    sem guardar nenhum. Espera 0,5 s após a mudança para a tela terminar de abrir.
    """
    if duracao(ffmpeg, video) > 300:   # vídeos longos: 1 quadro/s para poupar memória
        fps = 1.0
    mini = _miniaturas(ffmpeg, video, fps)
    if len(mini) == 0:
        return [0.0]
    limiar = 0.15   # % de pixels alterados
    for _ in range(6):
        momentos, ultimo, t_ultimo = [0.0], mini[0].astype(np.int16), 0.0
        pendente = None
        for i in range(1, len(mini)):
            t = i / fps
            diff = float((np.abs(mini[i].astype(np.int16) - ultimo) > 30).mean() * 100)
            if pendente is not None and t - pendente >= 0.5:
                momentos.append(t)
                ultimo, t_ultimo, pendente = mini[i].astype(np.int16), t, None
                continue
            if pendente is None and (diff > limiar or t - t_ultimo >= intervalo_max):
                pendente = t
        ultimo_t = (len(mini) - 1) / fps
        if ultimo_t - momentos[-1] > 1.5:
            momentos.append(ultimo_t)
        if len(momentos) <= max_telas:
            return momentos
        limiar *= 1.5
        intervalo_max *= 1.5
    return momentos[:max_telas]


def _fonte(tam: int):
    for nome in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(nome, tam)
        except OSError:
            continue
    return ImageFont.load_default()


def grade(img: Image.Image, passo: int = 100) -> Image.Image:
    """Cópia da tela com régua de coordenadas, para a IA indicar regiões em pixels."""
    g = img.convert("RGB").copy()
    d = ImageDraw.Draw(g)
    f = _fonte(14)
    w, h = g.size
    for x in range(0, w, passo):
        d.line([(x, 0), (x, h)], fill=(255, 0, 0), width=1)
        d.text((x + 2, 2), str(x), fill=(255, 0, 0), font=f)
    for y in range(0, h, passo):
        d.line([(0, y), (w, y)], fill=(0, 0, 255), width=1)
        d.text((2, y + 2), str(y), fill=(0, 0, 255), font=f)
    return g


def extrair_telas(ffmpeg: str, video: Path, pasta_telas: Path, pasta_grade: Path,
                  momentos: list[float]) -> list[dict]:
    telas = []
    for t in momentos:
        nome = f"tela_{int(t * 10):05d}.png"   # décimos de segundo no nome
        destino = pasta_telas / nome
        _rodar([ffmpeg, "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", str(destino)])
        with Image.open(destino) as im:
            largura, altura = im.size
            grade(im).save(pasta_grade / nome)
        telas.append({"arquivo": nome, "tempo": round(t, 1), "largura": largura, "altura": altura})
    return telas


def miniatura(ffmpeg: str, video: Path, destino: Path, largura: int = 480) -> Path | None:
    """Quadro do vídeo (em ~1 s) para mostrar na tela de nova resposta."""
    try:
        _rodar([ffmpeg, "-y", "-ss", "1", "-i", str(video), "-frames:v", "1",
                "-vf", f"scale={largura}:-2", str(destino)], timeout=20)
        return destino if destino.exists() else None
    except Exception:
        return None
