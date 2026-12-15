"""Obtém o vídeo a partir de um link da web, com o yt-dlp.

Funciona com links diretos para o arquivo (.mp4 etc.), com páginas que exibem um vídeo
(o yt-dlp procura o vídeo no HTML) e com as plataformas que o yt-dlp conhece
(YouTube, Vimeo, Loom, SharePoint/Stream etc.).
"""
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse


class ErroDownload(RuntimeError):
    pass


def link_valido(url: str) -> bool:
    try:
        u = urlparse(url.strip())
    except ValueError:
        return False
    return u.scheme in ("http", "https") and bool(u.netloc)


class _Silencioso:
    """O yt-dlp escreve no console mesmo com quiet; os erros já são tratados aqui."""
    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


def _opcoes(ffmpeg: str | None) -> dict:
    op = {
        "logger": _Silencioso(),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "noprogress": True,
        "socket_timeout": 30,
        "retries": 5,
        "fragment_retries": 5,
        "continuedl": True,          # retoma um download interrompido (.part)
        # Até 1440p: telas nítidas no e-mail sem deixar o download e a análise pesados.
        "format": "bv*[height<=1440]+ba/b[height<=1440]/bv*+ba/b",
        "merge_output_format": "mp4",
    }
    if ffmpeg:
        op["ffmpeg_location"] = ffmpeg
    return op


def _traduzir(e: Exception) -> ErroDownload:
    msg = str(e)
    baixo = msg.lower()
    if "404" in baixo or "not found" in baixo:
        dica = "O endereço não foi encontrado (erro 404). Confira se o link está completo e ainda é válido."
    elif any(k in baixo for k in ("401", "403", "login", "sign in", "private", "cookies", "authentication")):
        dica = ("O link parece exigir login ou não é público. Gere um link de compartilhamento "
                "público/sem senha na ferramenta, ou baixe o vídeo e use a opção de arquivo.")
    elif "unsupported url" in baixo or "no video formats" in baixo:
        dica = ("Não encontrei um vídeo nesse endereço. Confira se o link abre o vídeo direto no navegador, "
                "ou baixe o vídeo e use a opção de arquivo.")
    elif any(k in baixo for k in ("timed out", "getaddrinfo", "connection", "network", "resolve")):
        dica = "Não foi possível acessar o endereço. Verifique a internet ou o proxy da empresa."
    else:
        dica = "Não foi possível obter o vídeo desse link."
    detalhe = msg.replace("ERROR: ", "").strip()
    return ErroDownload(f"{dica}\n\nDetalhe técnico: {detalhe[:400]}")


def informacoes(url: str, ffmpeg: str | None = None) -> dict:
    """Título, duração e miniatura do vídeo, sem baixar."""
    import yt_dlp
    if not link_valido(url):
        raise ErroDownload("Informe um link completo, começando com http:// ou https://.")
    try:
        with yt_dlp.YoutubeDL(_opcoes(ffmpeg)) as ydl:
            info = ydl.extract_info(url.strip(), download=False)
    except Exception as e:  # yt_dlp.utils.DownloadError e afins
        raise _traduzir(e) from e
    if info.get("_type") == "playlist":
        entradas = [x for x in info.get("entries") or [] if x]
        if not entradas:
            raise ErroDownload("O link não contém nenhum vídeo.")
        titulo_pagina = info.get("title")
        info = dict(entradas[0])
        if len(entradas) == 1 and titulo_pagina:   # evita o "Título (1)" das páginas genéricas
            info["title"] = titulo_pagina
    titulo = info.get("title") or ""
    if (info.get("extractor_key") or "").lower() in ("generic", "html5mediaembed") and titulo.endswith(" (1)"):
        titulo = titulo[:-4]          # o extrator genérico numera o 1º vídeo da página
    return {
        "titulo": titulo,
        "duracao": info.get("duration"),
        "miniatura": info.get("thumbnail"),
        "site": info.get("extractor_key") or "",
    }


def baixar(url: str, pasta: Path, ffmpeg: str | None = None,
           progresso: Callable[[float | None, str], None] | None = None,
           cancelado: Callable[[], bool] | None = None) -> Path:
    """Baixa o vídeo para `pasta/video.<ext>` e devolve o caminho."""
    import yt_dlp
    pasta.mkdir(parents=True, exist_ok=True)
    op = _opcoes(ffmpeg)
    op["outtmpl"] = str(pasta / "video.%(ext)s")

    def gancho(d):
        if cancelado and cancelado():
            raise ErroDownload("Download cancelado.")
        if progresso and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            feito = d.get("downloaded_bytes") or 0
            mb = f"{feito / 1e6:.0f} MB" + (f" de {total / 1e6:.0f} MB" if total else "")
            progresso(feito / total if total else None, mb)

    op["progress_hooks"] = [gancho]
    try:
        with yt_dlp.YoutubeDL(op) as ydl:
            info = ydl.extract_info(url.strip(), download=True)
            if info.get("_type") == "playlist":
                info = next(x for x in info.get("entries") or [] if x)
            caminho = Path(info.get("requested_downloads", [{}])[0].get("filepath")
                           or ydl.prepare_filename(info))
    except ErroDownload:
        raise
    except Exception as e:
        raise _traduzir(e) from e
    if not caminho.exists():
        candidatos = sorted(p for p in pasta.glob("video.*") if not p.name.endswith((".part", ".ytdl")))
        if not candidatos:
            raise ErroDownload("O download terminou, mas o arquivo de vídeo não foi encontrado.")
        caminho = candidatos[0]
    return caminho
