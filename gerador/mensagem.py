"""Monta o e-mail de resposta ao cliente a partir do JSON da IA.

Saídas (pasta saida/ do projeto):
- email.html  prévia no navegador, com as figuras em ../figuras;
- <assunto>.eml  mensagem pronta (HTML + texto + imagens embutidas). Abre no Outlook como um
  novo e-mail editável (cabeçalho X-Unsent), é só informar o destinatário e enviar;
- email.txt  versão em texto puro, para sistemas que não aceitam formatação.

O HTML usa tabelas e estilos em linha, que é o que o Outlook (motor do Word) entende bem.
"""
import html
import re
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw

from . import marca

LARGURA_EMAIL = 640          # largura máxima do corpo (px)
LARGURA_IMAGEM = 600         # largura máxima exibida das figuras (px)
LARGURA_ARQUIVO = 1200       # largura máxima gravada (2x, nítida em telas de alta resolução)

FONTE_CSS = "Arial, Helvetica, sans-serif"
VERMELHO = "#" + marca.VERMELHO
TEXTO = "#" + marca.TEXTO


# ---------------------------------------------------------------- figuras
def montar_figura(tela: Path, figura: dict, destino: Path) -> Path:
    """Recorta a tela e contorna as regiões de destaque em vermelho TID."""
    im = Image.open(tela).convert("RGB")
    w, h = im.size
    cor = tuple(int(marca.VERMELHO[i:i + 2], 16) for i in (0, 2, 4))

    def limitar(r):
        x1, y1, x2, y2 = r
        x1, x2 = sorted((max(0, min(w, x1)), max(0, min(w, x2))))
        y1, y2 = sorted((max(0, min(h, y1)), max(0, min(h, y2))))
        return x1, y1, x2, y2

    d = ImageDraw.Draw(im)
    esp = max(3, w // 400)
    for r in figura.get("destaques") or []:
        x1, y1, x2, y2 = limitar(r)
        if x2 - x1 > 4 and y2 - y1 > 4:
            d.rounded_rectangle((x1 - esp, y1 - esp, x2 + esp, y2 + esp), radius=esp * 2, outline=cor, width=esp)
    rec = figura.get("recorte")
    if rec:
        x1, y1, x2, y2 = limitar(rec)
        if x2 - x1 > 50 and y2 - y1 > 50:
            m = 8
            im = im.crop((max(0, x1 - m), max(0, y1 - m), min(w, x2 + m), min(h, y2 + m)))
    if im.width > LARGURA_ARQUIVO:            # e-mail mais leve, sem perder a leitura
        im = im.resize((LARGURA_ARQUIVO, round(im.height * LARGURA_ARQUIVO / im.width)), Image.LANCZOS)
    destino.parent.mkdir(parents=True, exist_ok=True)
    im.save(destino, optimize=True)
    return destino


def montar_figuras(email: dict, pasta_telas: Path, pasta_figuras: Path) -> dict[int, Path]:
    """Gera as figuras dos passos. Devolve {índice do passo: arquivo}. Telas ausentes são ignoradas."""
    pasta_figuras.mkdir(parents=True, exist_ok=True)
    for antiga in pasta_figuras.glob("passo_*.png"):
        antiga.unlink()
    figs = {}
    for i, passo in enumerate(email.get("passos", [])):
        f = passo.get("figura")
        if not f or not (pasta_telas / f["tela"]).exists():
            continue
        figs[i] = montar_figura(pasta_telas / f["tela"], f, arquivo_figura(pasta_figuras, i))
    return figs


def arquivo_figura(pasta_figuras: Path, indice_passo: int) -> Path:
    return pasta_figuras / f"passo_{indice_passo + 1:02d}.png"


# ---------------------------------------------------------------- texto
def _e(txt: str) -> str:
    """Escapa o texto e transforma "termos entre aspas" em negrito (nomes de botões, campos, menus)."""
    t = html.escape(txt or "", quote=False)
    t = re.sub(r'"([^"\n]{1,60})"', r"<b>\1</b>", t)
    t = re.sub(r"“([^”\n]{1,60})”", r"<b>\1</b>", t)
    return t.replace("\n", "<br>")


def _assinatura_html(assinatura: str) -> str:
    linhas = [l.strip() for l in (assinatura or "").splitlines() if l.strip()]
    if not linhas:
        return ""
    primeira = f'<b style="color:{TEXTO}">{html.escape(linhas[0])}</b>'
    resto = "".join(f'<br><span style="color:#666666">{html.escape(l)}</span>' for l in linhas[1:])
    return f'<p style="margin:0 0 12px 0">{primeira}{resto}</p>'


def gerar_html(email: dict, assinatura: str, figuras: dict[int, Path],
               src: Callable[[int, Path], str]) -> str:
    """Corpo do e-mail em HTML. `src(n, arquivo)` diz como referenciar a n-ésima figura
    (caminho relativo, file:/// ou cid:)."""
    P = f'style="margin:0 0 12px 0"'
    partes = [f"<p {P}>{_e(email.get('saudacao', ''))}</p>"]
    if email.get("introducao"):
        partes.append(f"<p {P}>{_e(email['introducao'])}</p>")
    if email.get("caminho"):
        partes.append(
            f'<p style="margin:0 0 16px 0;padding:8px 12px;background:#F5F5F5;border-left:3px solid {VERMELHO}">'
            f'<span style="color:#666666">Caminho no sistema:</span> <b>{html.escape(email["caminho"])}</b></p>')

    n_fig = 0
    linhas = []
    for i, passo in enumerate(email.get("passos", []), 1):
        celula = f'<p style="margin:0 0 8px 0">{_e(passo["texto"])}</p>'
        arq = figuras.get(i - 1)
        if arq:
            n_fig += 1
            with Image.open(arq) as im:
                w, h = im.size
            lw = min(LARGURA_IMAGEM, w)
            lh = round(h * lw / w)
            legenda = html.escape((passo.get("figura") or {}).get("legenda") or "")
            celula += (f'<img src="{html.escape(src(n_fig, arq))}" width="{lw}" height="{lh}" alt="{legenda}" '
                       f'style="display:block;width:{lw}px;max-width:100%;height:auto;border:1px solid #DDDDDD">')
            if legenda:
                celula += (f'<p style="margin:4px 0 0 0;font-size:9pt;color:#888888">'
                           f'Figura {n_fig}: {legenda}</p>')
        linhas.append(
            '<tr>'
            f'<td width="34" valign="top" style="padding:0 10px 18px 0">'
            f'<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td width="26" height="26" align="center" valign="middle" bgcolor="{VERMELHO}" '
            f'style="background:{VERMELHO};color:#FFFFFF;font-weight:bold;font-size:10pt;'
            f'border-radius:13px;font-family:{FONTE_CSS}">{i}</td></tr></table></td>'
            f'<td valign="top" style="padding:3px 0 18px 0;font-family:{FONTE_CSS};font-size:11pt;'
            f'color:{TEXTO};line-height:1.5">{celula}</td>'
            '</tr>')
    if linhas:
        partes.append('<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
                      f'style="border-collapse:collapse;margin:4px 0 4px 0">{"".join(linhas)}</table>')

    obs = [o for o in email.get("observacoes", []) if o.strip()]
    if obs:
        itens = "".join(f'<li style="margin:0 0 4px 0">{_e(o)}</li>' for o in obs)
        partes.append(
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="margin:4px 0 16px 0"><tr><td bgcolor="#FBF3F2" '
            f'style="background:#FBF3F2;border-left:3px solid {VERMELHO};padding:10px 14px;'
            f'font-family:{FONTE_CSS};font-size:11pt;color:{TEXTO};line-height:1.5">'
            f'<b style="color:{VERMELHO}">Importante</b>'
            f'<ul style="margin:6px 0 0 0;padding-left:20px">{itens}</ul></td></tr></table>')

    if email.get("encerramento"):
        partes.append(f"<p {P}>{_e(email['encerramento'])}</p>")
    partes.append(f'<p style="margin:0 0 4px 0">Atenciosamente,</p>')
    partes.append(_assinatura_html(assinatura))
    corpo = "\n".join(p for p in partes if p)
    return (f'<div style="font-family:{FONTE_CSS};font-size:11pt;color:{TEXTO};line-height:1.5;'
            f'max-width:{LARGURA_EMAIL}px">\n{corpo}\n</div>')


def gerar_texto(email: dict, assinatura: str) -> str:
    l = [email.get("saudacao", ""), ""]
    if email.get("introducao"):
        l += [email["introducao"], ""]
    if email.get("caminho"):
        l += [f"Caminho no sistema: {email['caminho']}", ""]
    for i, passo in enumerate(email.get("passos", []), 1):
        l.append(f"{i}. {passo['texto']}")
    if email.get("passos"):
        l.append("")
    obs = [o for o in email.get("observacoes", []) if o.strip()]
    if obs:
        l += ["Importante:"] + [f"- {o}" for o in obs] + [""]
    if email.get("encerramento"):
        l += [email["encerramento"], ""]
    l.append("Atenciosamente,")
    l += [x.strip() for x in (assinatura or "").splitlines() if x.strip()]
    return "\n".join(l).strip() + "\n"


def documento_html(corpo: str, assunto: str) -> str:
    return ("<!DOCTYPE html>\n<html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(assunto)}</title></head>\n"
            f"<body style=\"margin:0;padding:24px;background:#FFFFFF\">\n{corpo}\n</body></html>\n")


def gerar_eml(email: dict, assinatura: str, figuras: dict[int, Path], destino: Path,
              para: str = "") -> Path:
    """Mensagem MIME completa. X-Unsent faz o Outlook abri-la como e-mail novo, pronto para enviar."""
    msg = EmailMessage()
    msg["Subject"] = email.get("assunto", "")
    if para:
        msg["To"] = para
    msg["X-Unsent"] = "1"
    msg.set_content(gerar_texto(email, assinatura))
    cids: dict[int, str] = {}

    def src(n: int, _arq: Path) -> str:
        cids[n] = make_msgid(domain="tid.local")
        return "cid:" + cids[n][1:-1]

    corpo = gerar_html(email, assinatura, figuras, src)
    msg.add_alternative(documento_html(corpo, email.get("assunto", "")), subtype="html")
    parte_html = msg.get_payload()[1]
    for n, arq in enumerate(figuras.values(), 1):
        parte_html.add_related(arq.read_bytes(), "image", "png", cid=cids[n],
                               filename=arq.name, disposition="inline")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(bytes(msg))
    return destino


def nome_arquivo(assunto: str) -> str:
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", assunto).strip().rstrip(".")
    return (re.sub(r"\s+", " ", n)[:90] or "Resposta")


def gerar(email: dict, pasta_telas: Path, pasta_figuras: Path, assinatura: str, saida: Path,
          para: str = "") -> dict[str, Path]:
    """Gera figuras, prévia HTML, .eml e .txt. Devolve os caminhos gerados."""
    figuras = montar_figuras(email, pasta_telas, pasta_figuras)
    saida.mkdir(parents=True, exist_ok=True)
    for antigo in saida.glob("*.eml"):            # o assunto pode ter mudado
        antigo.unlink()
    rel = lambda _n, arq: Path("..", arq.parent.name, arq.name).as_posix()
    corpo = gerar_html(email, assinatura, figuras, rel)
    prev = saida / "email.html"
    prev.write_text(documento_html(corpo, email.get("assunto", "")), encoding="utf-8")
    txt = saida / "email.txt"
    txt.write_text(f"Assunto: {email.get('assunto', '')}\n\n" + gerar_texto(email, assinatura), encoding="utf-8")
    eml = gerar_eml(email, assinatura, figuras, saida / f"{nome_arquivo(email.get('assunto', ''))}.eml", para)
    return {"html": prev, "texto": txt, "eml": eml, "figuras": list(figuras.values())}


def html_para_copiar(email: dict, assinatura: str, pasta_figuras: Path) -> str:
    """HTML com as figuras referenciadas por file:///, para colar no Outlook/Gmail (as imagens
    são incorporadas na colagem)."""
    mapa = {i: arquivo_figura(pasta_figuras, i) for i, passo in enumerate(email.get("passos", []))
            if passo.get("figura") and arquivo_figura(pasta_figuras, i).exists()}
    return gerar_html(email, assinatura, mapa, lambda _n, arq: arq.resolve().as_uri())
