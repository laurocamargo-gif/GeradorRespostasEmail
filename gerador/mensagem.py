"""Monta o e-mail de resposta ao cliente a partir do JSON da IA.

Saídas (pasta saida/ do projeto):
- <assunto>.eml  mensagem pronta (HTML + texto + imagens embutidas). Abre no Outlook como um
  novo e-mail editável (cabeçalho X-Unsent): é só informar o destinatário e enviar;
- email.html  prévia no navegador, com as figuras em ../figuras;
- email.txt  versão em texto puro, para sistemas que não aceitam formatação.

Para a área de transferência ("Copiar e-mail") o e-mail vai em três formatos ao mesmo tempo, e cada
programa usa o que entende melhor:
- HTML com as imagens dentro do próprio HTML (data URI): novo Outlook, Outlook na web, Gmail, sistemas
  de chamados no navegador. Imagens em arquivo local (file:///) são bloqueadas por esses programas;
- RTF com as imagens embutidas: Outlook clássico e Word;
- texto puro.

O HTML não fixa largura nem margens: o corpo ocupa a largura da janela de e-mail, como uma mensagem
escrita no próprio Outlook. Usa tabelas e estilos em linha, que o Outlook (motor do Word) entende.
"""
import base64
import html
import re
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw

from . import marca

LARGURA_MAX_ARQUIVO = 2560   # acima disso (telas 4K) reduz, para o e-mail não ficar pesado
LARGURA_MAX_ASSINATURA = 600

VERMELHO = "#" + marca.VERMELHO
TEXTO = "#" + marca.TEXTO

Src = Callable[[str, Path], str]   # (chave: "fig1", "fig2"… ou "assinatura", arquivo) -> src da imagem


@dataclass
class Formato:
    """Parâmetros visuais do e-mail (vêm das Configurações)."""
    assinatura: str = ""
    assinatura_imagem: Path | None = None
    assinatura_imagem_largura: int = 0      # 0 = tamanho natural (até 600 px)
    fonte: str = "Aptos"                    # fonte padrão do Outlook atual (antes: Calibri)
    tamanho: int = 11                       # pt
    largura_imagem: int = 800               # largura máxima exibida das telas (px)

    @classmethod
    def de_config(cls, cfg) -> "Formato":
        img = Path(cfg.assinatura_imagem) if getattr(cfg, "assinatura_imagem", "") else None
        return cls(assinatura=cfg.assinatura, assinatura_imagem=img if img and img.exists() else None,
                   assinatura_imagem_largura=cfg.assinatura_imagem_largura, fonte=cfg.fonte_email or "Aptos",
                   tamanho=cfg.tamanho_fonte_email, largura_imagem=cfg.largura_imagem_email)

    @property
    def css_fonte(self) -> str:
        return f"'{self.fonte}', Calibri, Arial, Helvetica, sans-serif"

    def tamanho_assinatura(self) -> tuple[int, int] | None:
        if not self.assinatura_imagem:
            return None
        with Image.open(self.assinatura_imagem) as im:
            w, h = im.size
        lw = self.assinatura_imagem_largura or min(w, LARGURA_MAX_ASSINATURA)
        return lw, max(1, round(h * lw / w))

    def tamanho_figura(self, arq: Path) -> tuple[int, int]:
        """Tamanho exibido: o natural (nitidez máxima, sem reamostrar) até a largura máxima."""
        with Image.open(arq) as im:
            w, h = im.size
        lw = min(self.largura_imagem, w)
        return lw, max(1, round(h * lw / w))


# ---------------------------------------------------------------- figuras
def montar_figura(tela: Path, figura: dict, destino: Path) -> Path:
    """Recorta a tela e contorna as regiões de destaque em vermelho TID.

    A figura mantém a resolução original da tela (sem reduzir): o programa de e-mail exibe no
    tamanho definido no HTML e, ao ampliar ou em monitores de alta resolução, continua nítida."""
    im = Image.open(tela).convert("RGB")
    w, h = im.size
    cor = tuple(int(marca.VERMELHO[i:i + 2], 16) for i in (0, 2, 4))

    def limitar(r):
        x1, y1, x2, y2 = r
        x1, x2 = sorted((max(0, min(w, x1)), max(0, min(w, x2))))
        y1, y2 = sorted((max(0, min(h, y1)), max(0, min(h, y2))))
        return x1, y1, x2, y2

    d = ImageDraw.Draw(im)
    esp = max(3, w // 480)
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
    if im.width > LARGURA_MAX_ARQUIVO:
        im = im.resize((LARGURA_MAX_ARQUIVO, round(im.height * LARGURA_MAX_ARQUIVO / im.width)), Image.LANCZOS)
    destino.parent.mkdir(parents=True, exist_ok=True)
    im.save(destino, compress_level=6)      # PNG sem perdas: texto das telas fica nítido
    return destino


def arquivo_figura(pasta_figuras: Path, indice_passo: int) -> Path:
    return pasta_figuras / f"passo_{indice_passo + 1:02d}.png"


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


def figuras_existentes(email: dict, pasta_figuras: Path) -> dict[int, Path]:
    return {i: arquivo_figura(pasta_figuras, i) for i, passo in enumerate(email.get("passos", []))
            if passo.get("figura") and arquivo_figura(pasta_figuras, i).exists()}


# ---------------------------------------------------------------- HTML
_TERMO = re.compile(r'"([^"\n]{1,60})"|“([^”\n]{1,60})”')


def _e(txt: str) -> str:
    """Escapa o texto e transforma "termos entre aspas" em negrito (nomes de botões, campos, menus)."""
    t = html.escape(txt or "", quote=False)
    t = _TERMO.sub(lambda m: f"<b>{m.group(1) or m.group(2)}</b>", t)
    return t.replace("\n", "<br>")


def _assinatura_html(fmt: Formato, src: Src) -> str:
    linhas = [l.strip() for l in (fmt.assinatura or "").splitlines() if l.strip()]
    partes = []
    if linhas:
        primeira = f"<b>{html.escape(linhas[0])}</b>"
        resto = "".join(f'<br><span style="color:#666666">{html.escape(l)}</span>' for l in linhas[1:])
        partes.append(f'<p style="margin:0 0 8px 0">{primeira}{resto}</p>')
    tam = fmt.tamanho_assinatura()
    if tam:
        lw, lh = tam
        partes.append(f'<p style="margin:0"><img src="{html.escape(src("assinatura", fmt.assinatura_imagem))}" '
                      f'width="{lw}" height="{lh}" alt="Assinatura" style="width:{lw}px;height:{lh}px;border:0"></p>')
    return "\n".join(partes)


def gerar_html(email: dict, fmt: Formato, figuras: dict[int, Path], src: Src) -> str:
    """Corpo do e-mail em HTML, sem largura fixa. `src(chave, arquivo)` diz como referenciar cada imagem
    (caminho relativo, file:///, cid: ou data:)."""
    F = f"font-family:{fmt.css_fonte};font-size:{fmt.tamanho}pt;color:{TEXTO}"
    P = 'style="margin:0 0 12px 0"'
    partes = [f"<p {P}>{_e(email.get('saudacao', ''))}</p>"]
    if email.get("introducao"):
        partes.append(f"<p {P}>{_e(email['introducao'])}</p>")
    if email.get("caminho"):
        partes.append(
            f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 14px 0">'
            f'<tr><td bgcolor="#F5F5F5" style="background:#F5F5F5;border-left:3px solid {VERMELHO};'
            f'padding:7px 12px;{F}"><span style="color:#666666">Caminho no sistema:</span> '
            f'<b>{html.escape(email["caminho"])}</b></td></tr></table>')

    n_fig = 0
    linhas = []
    for i, passo in enumerate(email.get("passos", []), 1):
        celula = f'<p style="margin:0 0 8px 0">{_e(passo["texto"])}</p>'
        arq = figuras.get(i - 1)
        if arq:
            n_fig += 1
            lw, lh = fmt.tamanho_figura(arq)
            legenda = html.escape((passo.get("figura") or {}).get("legenda") or "")
            celula += (f'<img src="{html.escape(src(f"fig{n_fig}", arq))}" width="{lw}" height="{lh}" '
                       f'alt="{legenda}" style="display:block;width:{lw}px;height:{lh}px;'
                       f'border:1px solid #DDDDDD">')
            if legenda:
                celula += (f'<p style="margin:4px 0 0 0;font-size:{max(fmt.tamanho - 2, 8)}pt;color:#888888">'
                           f'Figura {n_fig}: {legenda}</p>')
        linhas.append(
            '<tr>'
            f'<td width="30" valign="top" style="padding:0 8px 16px 0">'
            f'<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td width="24" height="24" align="center" valign="middle" bgcolor="{VERMELHO}" '
            f'style="background:{VERMELHO};color:#FFFFFF;font-weight:bold;font-size:{max(fmt.tamanho - 1, 8)}pt;'
            f'border-radius:12px;font-family:{fmt.css_fonte}">{i}</td></tr></table></td>'
            f'<td valign="top" style="padding:2px 0 16px 0;{F}">{celula}</td>'
            '</tr>')
    if linhas:
        partes.append('<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
                      f'style="border-collapse:collapse;margin:2px 0">{"".join(linhas)}</table>')

    obs = [o for o in email.get("observacoes", []) if o.strip()]
    if obs:
        itens = "".join(f'<li style="margin:0 0 4px 0">{_e(o)}</li>' for o in obs)
        partes.append(
            f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
            f'style="margin:2px 0 14px 0"><tr><td bgcolor="#FBF3F2" '
            f'style="background:#FBF3F2;border-left:3px solid {VERMELHO};padding:8px 14px;{F}">'
            f'<b style="color:{VERMELHO}">Importante</b>'
            f'<ul style="margin:6px 0 0 0;padding-left:20px">{itens}</ul></td></tr></table>')

    if email.get("encerramento"):
        partes.append(f"<p {P}>{_e(email['encerramento'])}</p>")
    partes.append('<p style="margin:0 0 4px 0">Atenciosamente,</p>')
    partes.append(_assinatura_html(fmt, src))
    corpo = "\n".join(p for p in partes if p)
    return f'<div style="{F}">\n{corpo}\n</div>'


def documento_html(corpo: str, assunto: str) -> str:
    return ("<!DOCTYPE html>\n<html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(assunto)}</title></head>\n<body>\n{corpo}\n</body></html>\n")


# ---------------------------------------------------------------- texto
def gerar_texto(email: dict, fmt: Formato) -> str:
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
    l += [x.strip() for x in (fmt.assinatura or "").splitlines() if x.strip()]
    return "\n".join(l).strip() + "\n"


# ---------------------------------------------------------------- RTF (Outlook clássico / Word)
_CORES_RTF = ["333333", marca.VERMELHO, "666666", "FBF3F2", "F5F5F5", "888888", "FFFFFF"]
_C = {"texto": 1, "vermelho": 2, "cinza": 3, "rosa": 4, "fundo": 5, "legenda": 6}


def _rtf_esc(txt: str) -> str:
    out = []
    for ch in txt or "":
        o = ord(ch)
        if ch in "\\{}":
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\line ")
        elif ch == "\t":
            out.append("\\tab ")
        elif o < 128:
            out.append(ch)
        elif o <= 0xFFFF:
            out.append(f"\\u{o if o < 32768 else o - 65536}?")
        else:                                   # fora do plano básico: par substituto
            o -= 0x10000
            for u in (0xD800 + (o >> 10), 0xDC00 + (o & 0x3FF)):
                out.append(f"\\u{u - 65536}?")
    return "".join(out)


def _rtf_rico(txt: str) -> str:
    """Como _e, para RTF: "termos" em negrito."""
    partes, pos = [], 0
    for m in _TERMO.finditer(txt or ""):
        partes.append(_rtf_esc(txt[pos:m.start()]))
        partes.append("{\\b " + _rtf_esc(m.group(1) or m.group(2)) + "}")
        pos = m.end()
    partes.append(_rtf_esc((txt or "")[pos:]))
    return "".join(partes)


def _rtf_imagem(arq: Path, largura: int, altura: int) -> str:
    """Imagem PNG embutida. Tamanho exibido em twips (1 px = 15 twips a 96 dpi)."""
    dados = arq.read_bytes()
    with Image.open(arq) as im:
        w, h = im.size
        if im.format != "PNG":
            import io
            b = io.BytesIO(); im.save(b, "PNG"); dados = b.getvalue()
    hexa = dados.hex()
    linhas = "\n".join(hexa[i:i + 128] for i in range(0, len(hexa), 128))
    return (f"{{\\pict\\pngblip\\picw{w}\\pich{h}\\picwgoal{largura * 15}\\pichgoal{altura * 15}\n"
            f"{linhas}}}")


def gerar_rtf(email: dict, fmt: Formato, figuras: dict[int, Path]) -> str:
    fs = fmt.tamanho * 2
    cores = "".join(f"\\red{int(c[0:2], 16)}\\green{int(c[2:4], 16)}\\blue{int(c[4:6], 16)};" for c in _CORES_RTF)
    base = f"\\pard\\plain\\f0\\fs{fs}\\cf{_C['texto']}"
    caixa = lambda cor: (f"\\brdrl\\brdrs\\brdrw30\\brsp100\\brdrcf{_C['vermelho']}"
                         f"\\cbpat{_C[cor]}\\cfpat{_C[cor]}\\shading10000")
    r = ["{\\rtf1\\ansi\\ansicpg1252\\deff0\\uc1",
         f"{{\\fonttbl{{\\f0\\fswiss\\fcharset0 {_rtf_esc(fmt.fonte)};}}{{\\f1\\fswiss\\fcharset0 Calibri;}}}}",
         f"{{\\colortbl;{cores}}}", "\\viewkind4"]
    par = lambda txt, extra="\\sa240": r.append(f"{base}{extra} {txt}\\par")
    par(_rtf_rico(email.get("saudacao", "")))
    if email.get("introducao"):
        par(_rtf_rico(email["introducao"]))
    if email.get("caminho"):
        par(f"{{\\cf{_C['cinza']} Caminho no sistema:}} {{\\b {_rtf_esc(email['caminho'])}}}",
            f"\\sa240\\li160{caixa('fundo')}")
    n_fig = 0
    for i, passo in enumerate(email.get("passos", []), 1):
        arq = figuras.get(i - 1)
        par(f"{{\\b\\cf{_C['vermelho']} {i}.}}\\tab {_rtf_rico(passo['texto'])}",
            f"\\fi-400\\li400\\tx400\\sa{120 if arq else 200}")
        if arq:
            n_fig += 1
            lw, lh = fmt.tamanho_figura(arq)
            r.append(f"{base}\\li400\\sa60 {_rtf_imagem(arq, lw, lh)}\\par")
            leg = (passo.get("figura") or {}).get("legenda")
            if leg:
                r.append(f"{base}\\li400\\sa240\\fs{max(fs - 4, 16)}\\cf{_C['legenda']} "
                         f"Figura {n_fig}: {_rtf_esc(leg)}\\par")
    obs = [o for o in email.get("observacoes", []) if o.strip()]
    if obs:
        r.append(f"{base}\\sb120\\sa60\\li160{caixa('rosa')} {{\\b\\cf{_C['vermelho']} Importante}}\\par")
        for k, o in enumerate(obs):
            ult = k == len(obs) - 1
            r.append(f"{base}\\fi-240\\li400\\tx400\\sa{240 if ult else 60}{caixa('rosa')} "
                     f"\\u8226?\\tab {_rtf_rico(o)}\\par")
    if email.get("encerramento"):
        par(_rtf_rico(email["encerramento"]))
    par("Atenciosamente,", "\\sa80")
    linhas = [l.strip() for l in (fmt.assinatura or "").splitlines() if l.strip()]
    if linhas:
        txt = "{\\b " + _rtf_esc(linhas[0]) + "}" + "".join(
            f"\\line {{\\cf{_C['cinza']} {_rtf_esc(l)}}}" for l in linhas[1:])
        par(txt, "\\sa120")
    tam = fmt.tamanho_assinatura()
    if tam:
        r.append(f"{base}\\sa0 {_rtf_imagem(fmt.assinatura_imagem, *tam)}\\par")
    r.append("}")
    return "\n".join(r)


# ---------------------------------------------------------------- .eml e arquivos
def gerar_eml(email: dict, fmt: Formato, figuras: dict[int, Path], destino: Path, para: str = "") -> Path:
    """Mensagem MIME completa. X-Unsent faz o Outlook abri-la como e-mail novo, pronto para enviar."""
    msg = EmailMessage()
    msg["Subject"] = email.get("assunto", "")
    if para:
        msg["To"] = para
    msg["X-Unsent"] = "1"
    msg.set_content(gerar_texto(email, fmt))
    usados: dict[str, tuple[str, Path]] = {}

    def src(chave: str, arq: Path) -> str:
        cid = make_msgid(domain="tid.local")
        usados[chave] = (cid, arq)
        return "cid:" + cid[1:-1]

    corpo = gerar_html(email, fmt, figuras, src)
    msg.add_alternative(documento_html(corpo, email.get("assunto", "")), subtype="html")
    parte_html = msg.get_payload()[1]
    for chave, (cid, arq) in usados.items():
        sub = (arq.suffix.lower().lstrip(".") or "png").replace("jpg", "jpeg")
        parte_html.add_related(arq.read_bytes(), "image", sub, cid=cid,
                               filename=arq.name, disposition="inline")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(bytes(msg))
    return destino


def nome_arquivo(assunto: str) -> str:
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", assunto).strip().rstrip(".")
    return (re.sub(r"\s+", " ", n)[:90] or "Resposta")


def gerar(email: dict, pasta_telas: Path, pasta_figuras: Path, fmt: Formato, saida: Path,
          para: str = "") -> dict:
    """Gera figuras, prévia HTML, .eml e .txt. Devolve os caminhos gerados."""
    figuras = montar_figuras(email, pasta_telas, pasta_figuras)
    saida.mkdir(parents=True, exist_ok=True)
    for antigo in saida.glob("*.eml"):            # o assunto pode ter mudado
        antigo.unlink()
    rel = lambda _c, arq: (arq.resolve().as_uri() if arq.parent != pasta_figuras
                           else Path("..", arq.parent.name, arq.name).as_posix())
    prev = saida / "email.html"
    prev.write_text(documento_html(gerar_html(email, fmt, figuras, rel), email.get("assunto", "")), encoding="utf-8")
    txt = saida / "email.txt"
    txt.write_text(f"Assunto: {email.get('assunto', '')}\n\n" + gerar_texto(email, fmt), encoding="utf-8")
    eml = gerar_eml(email, fmt, figuras, saida / f"{nome_arquivo(email.get('assunto', ''))}.eml", para)
    return {"html": prev, "texto": txt, "eml": eml, "figuras": list(figuras.values())}


# ---------------------------------------------------------------- tela e área de transferência
def _data_uri(_chave: str, arq: Path) -> str:
    tipo = {".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif"}.get(arq.suffix.lower(), "png")
    return f"data:image/{tipo};base64," + base64.b64encode(arq.read_bytes()).decode("ascii")


def html_para_previa(email: dict, fmt: Formato, pasta_figuras: Path) -> str:
    """Para a prévia dentro do programa (arquivos locais)."""
    return gerar_html(email, fmt, figuras_existentes(email, pasta_figuras), lambda _c, a: a.resolve().as_uri())


def html_para_copiar(email: dict, fmt: Formato, pasta_figuras: Path) -> str:
    """HTML com as imagens embutidas (data URI): funciona ao colar em programas baseados em navegador."""
    return gerar_html(email, fmt, figuras_existentes(email, pasta_figuras), _data_uri)


def rtf_para_copiar(email: dict, fmt: Formato, pasta_figuras: Path) -> str:
    return gerar_rtf(email, fmt, figuras_existentes(email, pasta_figuras))
