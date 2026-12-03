"""Identidade visual da TID Software (extraída de tidsoftware.com.br)."""
import sys
from pathlib import Path

VERMELHO = "A6241D"       # cor principal do logo e do site
VERMELHO_ESCURO = "7E1B16"
CINZA = "AAA9A9"          # cinza do logo
CINZA_CLARO = "EDEDED"
CINZA_FUNDO = "F5F5F5"
TEXTO = "333333"
BRANCO = "FFFFFF"

FONTE = "Arial"           # o logo usa uma sans-serif no estilo Arial/Helvetica


def pasta_assets() -> Path:
    # No executável gerado pelo PyInstaller os arquivos ficam em sys._MEIPASS.
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets"


def logo(escuro: bool = False) -> Path:
    return pasta_assets() / ("logo_tid_escuro.png" if escuro else "logo_tid.png")


def icone() -> Path:
    return pasta_assets() / "icone_tid.png"
