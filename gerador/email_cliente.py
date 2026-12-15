"""Lê o e-mail que o cliente enviou, para dar contexto à resposta.

Aceita:
- .eml  (novo Outlook: abra o e-mail › ... › Salvar como; Gmail: ⋮ › Fazer download da mensagem);
- .msg  (Outlook clássico: arraste o e-mail para uma pasta ou Arquivo › Salvar como);
- .txt / .html.

Extrai remetente, data, assunto, o texto (com o histórico citado abaixo, quando é uma resposta) e as
imagens anexadas ou coladas no corpo (prints de erro), que o Claude também vai olhar. Logotipos de
assinatura e ícones pequenos são descartados.
"""
import io
import re
from dataclasses import dataclass, field
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

from PIL import Image

EXTENSOES = (".eml", ".msg", ".txt", ".html", ".htm")
MAX_TEXTO = 30000           # caracteres enviados à IA (conversas muito longas são cortadas no fim)
MAX_IMAGENS = 8
MIN_BYTES_IMAGEM = 6000     # abaixo disso: ícones e logotipos de assinatura
MIN_LADO_IMAGEM = (160, 90)


@dataclass
class EmailCliente:
    remetente: str = ""
    email: str = ""
    assunto: str = ""
    data: str = ""
    texto: str = ""
    imagens: list[tuple[str, bytes]] = field(default_factory=list)   # (nome, conteúdo PNG/JPG)

    def como_contexto(self) -> str:
        """Texto que vai para a caixa "E-mail do cliente" (e daí para a IA)."""
        cab = []
        if self.remetente or self.email:
            cab.append("De: " + (f"{self.remetente} <{self.email}>" if self.remetente and self.email
                                 else self.remetente or self.email))
        if self.data:
            cab.append(f"Data: {self.data}")
        if self.assunto:
            cab.append(f"Assunto: {self.assunto}")
        return ("\n".join(cab) + "\n\n" if cab else "") + self.texto.strip()


# ---------------------------------------------------------------- HTML -> texto
class _Texto(HTMLParser):
    BLOCO = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes: list[str] = []
        self.ignorar = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head", "title"):
            self.ignorar += 1
        elif tag == "li":
            self.partes.append("\n- ")
        elif tag in self.BLOCO:
            self.partes.append("\n")
        elif tag in ("td", "th"):
            self.partes.append("\t")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head", "title"):
            self.ignorar = max(0, self.ignorar - 1)
        elif tag in self.BLOCO:
            self.partes.append("\n")

    def handle_data(self, data):
        if not self.ignorar:
            self.partes.append(re.sub(r"[ \t\r\n]+", " ", data))


def html_para_texto(conteudo: str) -> str:
    p = _Texto()
    p.feed(conteudo)
    txt = "".join(p.partes).replace("\xa0", " ")
    txt = re.sub(r"[ \t]+\n", "\n", txt)
    txt = re.sub(r"\n[ \t]+", "\n", txt)
    return re.sub(r"\n{3,}", "\n\n", txt).strip()


def _limpar(texto: str) -> str:
    texto = texto.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    texto = re.sub(r"[ \t]+\n", "\n", texto)
    texto = re.sub(r"\n{3,}", "\n\n", texto).strip()
    if len(texto) > MAX_TEXTO:
        texto = texto[:MAX_TEXTO].rstrip() + "\n[…conversa cortada: o restante do histórico foi omitido…]"
    return texto


def assunto_sem_prefixo(assunto: str) -> str:
    """'RE: ENC: Custo do produto' -> 'Custo do produto'."""
    return re.sub(r"^\s*((re|res|enc|fw|fwd|rv|tr)\s*:\s*)+", "", assunto or "", flags=re.I).strip()


# ---------------------------------------------------------------- imagens
def filtrar_imagens(brutas: list[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
    """Mantém só imagens que parecem prints (descarta ícones/logotipos). Converte para PNG o que
    não for PNG/JPG, para o Claude conseguir abrir."""
    saida = []
    for nome, dados in brutas:
        if len(saida) >= MAX_IMAGENS:
            break
        if len(dados) < MIN_BYTES_IMAGEM:
            continue
        try:
            with Image.open(io.BytesIO(dados)) as im:
                if im.width < MIN_LADO_IMAGEM[0] or im.height < MIN_LADO_IMAGEM[1]:
                    continue
                fmt = (im.format or "").upper()
                if fmt in ("PNG", "JPEG"):
                    ext, conteudo = ("png" if fmt == "PNG" else "jpg"), dados
                else:
                    b = io.BytesIO()
                    im.convert("RGBA" if im.mode in ("P", "LA", "RGBA") else "RGB").save(b, "PNG")
                    ext, conteudo = "png", b.getvalue()
        except Exception:
            continue                        # não é imagem que o Pillow entenda
        saida.append((f"imagem_{len(saida) + 1:02d}.{ext}", conteudo))
    return saida


# ---------------------------------------------------------------- .eml
def ler_eml(dados: bytes) -> EmailCliente:
    msg = BytesParser(policy=policy.default).parsebytes(dados)
    nome, end = parseaddr(str(msg.get("From", "")))
    data = ""
    if msg.get("Date"):
        try:
            data = parsedate_to_datetime(str(msg["Date"])).strftime("%d/%m/%Y %H:%M")
        except (TypeError, ValueError):
            data = str(msg["Date"])
    texto = ""
    parte = msg.get_body(("plain", "html"))
    if parte is not None:
        conteudo = parte.get_content()
        texto = html_para_texto(conteudo) if parte.get_content_type() == "text/html" else conteudo
        if parte.get_content_type() == "text/plain" and not texto.strip():
            html_parte = msg.get_body(("html",))
            if html_parte is not None:
                texto = html_para_texto(html_parte.get_content())
    imagens = []
    for p in msg.walk():
        if p.get_content_maintype() == "image":
            conteudo = p.get_payload(decode=True)
            if conteudo:
                imagens.append((p.get_filename() or "imagem", conteudo))
    return EmailCliente(remetente=nome, email=end, assunto=str(msg.get("Subject", "") or ""), data=data,
                        texto=_limpar(texto), imagens=filtrar_imagens(imagens))


# ---------------------------------------------------------------- .msg (Outlook clássico)
def _prop(ole, base: str, pid: str) -> str | bytes | None:
    """Lê uma propriedade MAPI: tenta Unicode (001F), ANSI (001E) e binária (0102)."""
    for tipo in ("001F", "001E", "0102"):
        nome = f"{base}__substg1.0_{pid}{tipo}"
        if ole.exists(nome):
            bruto = ole.openstream(nome).read()
            if tipo == "001F":
                return bruto.decode("utf-16-le", errors="replace").rstrip("\x00")
            if tipo == "001E":
                return bruto.decode("cp1252", errors="replace").rstrip("\x00")
            return bruto
    return None


def _texto(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bytes):
        for cod in ("utf-8", "cp1252"):
            try:
                return v.decode(cod).rstrip("\x00")
            except UnicodeDecodeError:
                continue
        return v.decode("latin-1").rstrip("\x00")
    return v


def ler_msg(caminho: Path) -> EmailCliente:
    import olefile
    if not olefile.isOleFile(str(caminho)):
        raise ValueError("O arquivo .msg não é uma mensagem do Outlook válida.")
    with olefile.OleFileIO(str(caminho)) as ole:
        assunto = _texto(_prop(ole, "", "0037"))
        remetente = _texto(_prop(ole, "", "0C1A")) or _texto(_prop(ole, "", "0042"))
        email = _texto(_prop(ole, "", "5D01")) or _texto(_prop(ole, "", "0C1F"))
        if "@" not in email:
            email = ""
        cabecalhos = _texto(_prop(ole, "", "007D"))
        data = ""
        m = re.search(r"^Date:\s*(.+)$", cabecalhos, re.M | re.I)
        if m:
            try:
                data = parsedate_to_datetime(m.group(1).strip()).strftime("%d/%m/%Y %H:%M")
            except (TypeError, ValueError):
                data = m.group(1).strip()
        texto = _texto(_prop(ole, "", "1000"))
        if not texto.strip():
            corpo_html = _prop(ole, "", "1013")
            if corpo_html:
                texto = html_para_texto(_texto(corpo_html))
        imagens = []
        anexos = sorted({e[0] for e in ole.listdir(streams=False, storages=True)
                         if e and e[0].startswith("__attach_version1.0_#")})
        for anexo in anexos:
            base = anexo + "/"
            conteudo = _prop(ole, base, "3701")
            if isinstance(conteudo, bytes):
                nome = _texto(_prop(ole, base, "3707")) or _texto(_prop(ole, base, "3704")) or "imagem"
                imagens.append((nome, conteudo))
    return EmailCliente(remetente=remetente, email=email, assunto=assunto, data=data,
                        texto=_limpar(texto), imagens=filtrar_imagens(imagens))


# ---------------------------------------------------------------- entrada
def ler(caminho: str | Path) -> EmailCliente:
    caminho = Path(caminho)
    ext = caminho.suffix.lower()
    if ext == ".msg":
        return ler_msg(caminho)
    dados = caminho.read_bytes()
    if ext == ".eml":
        return ler_eml(dados)
    for cod in ("utf-8-sig", "cp1252"):
        try:
            texto = dados.decode(cod)
            break
        except UnicodeDecodeError:
            continue
    else:
        texto = dados.decode("latin-1")
    if ext in (".html", ".htm"):
        texto = html_para_texto(texto)
    return EmailCliente(texto=_limpar(texto))


def anexar_texto(atual: str, novo: str) -> str:
    """Junta o conteúdo importado ao que já está na caixa (sem duplicar)."""
    atual = atual.strip()
    if not atual or novo.strip() in atual:
        return novo.strip() if not atual else atual
    return f"{novo.strip()}\n\n----------\n\n{atual}"


__all__ = ["EmailCliente", "EXTENSOES", "ler", "ler_eml", "ler_msg", "html_para_texto",
           "filtrar_imagens", "assunto_sem_prefixo", "anexar_texto"]
