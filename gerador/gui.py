"""Interface gráfica (PySide6): visual clean, com tema claro e escuro."""
import sys
import tempfile
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QObject, QPropertyAnimation, QRectF, QSize, Qt, QThread,
                            QTimer, QUrl, Signal)
from PySide6.QtCore import QMimeData
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QImage, QPainter, QPen,
                           QPixmap, QTextDocument)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
    QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
    QButtonGroup, QSpinBox, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from . import __version__, area_transferencia, download, email_cliente, marca, mensagem, tema, video
from .config import Config
from .ia import ErroIA, criar_provedor
from .ia.claude_local import ClaudeNaoEncontrado
from .pipeline import Interrompido, Pipeline
from .projeto import ETAPAS, Projeto

EXT_VIDEO = (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".m4v")


def abrir_arquivo(caminho: Path):
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(caminho)))


# ====================================================================== ícones que acompanham o tema
class _Icones:
    """Guarda (botão/rótulo, ícone, papel) para redesenhar na cor certa ao trocar o tema."""

    def __init__(self):
        self.itens = []

    def cor(self, papel: str) -> str:
        return {"primario": tema.T["primaria_texto"], "fantasma": tema.T["suave"], "suave": tema.T["fraco"],
                "destaque": tema.T["primaria"], "erro": tema.T["erro"]}.get(papel, tema.T["texto"])

    def aplicar(self, w, nome: str, papel: str = "normal", tam: int = 18):
        self.itens.append((w, nome, papel, tam))
        self._pintar(w, nome, papel, tam)

    def _pintar(self, w, nome, papel, tam):
        if isinstance(w, QLabel):
            w.setPixmap(tema.pixmap(nome, self.cor(papel), tam))
        else:
            w.setIcon(tema.icone(nome, self.cor(papel), tam))
            w.setIconSize(QSize(tam, tam))

    def atualizar(self):
        vivos = []
        for w, nome, papel, tam in self.itens:
            try:
                self._pintar(w, nome, papel, tam)
                vivos.append((w, nome, papel, tam))
            except RuntimeError:          # widget já destruído
                pass
        self.itens = vivos


ICONES = _Icones()


def botao(texto: str, icone: str | None = None, papel: str = "secundario", tam: int = 16,
          icone_depois: bool = False) -> QPushButton:
    if icone and texto:                       # respiro entre o ícone e o texto
        texto = f"{texto}  " if icone_depois else f"  {texto}"
    b = QPushButton(texto)
    if icone_depois:
        b.setLayoutDirection(Qt.RightToLeft)
    if papel in ("primario", "fantasma", "icone"):
        b.setObjectName(papel)
    b.setCursor(Qt.PointingHandCursor)
    if icone:
        ICONES.aplicar(b, icone, {"primario": "primario", "fantasma": "fantasma"}.get(papel, "normal"), tam)
    return b


def rotulo(texto: str = "", nome: str | None = None, quebra: bool = False) -> QLabel:
    l = QLabel(texto)
    if nome:
        l.setObjectName(nome)
    l.setWordWrap(quebra)
    return l


def chip(texto: str, tom: str) -> QLabel:
    l = QLabel(texto)
    l.setProperty("chip", True)
    l.setProperty("tom", tom)
    l.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return l


def cartao(nome: str = "cartao", margem: int = 20) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame(); f.setObjectName(nome)
    v = QVBoxLayout(f); v.setContentsMargins(margem, margem, margem, margem); v.setSpacing(10)
    return f, v


def status_projeto(p: Projeto) -> tuple[str, str]:
    prox = p.proxima_etapa()
    if prox is None:
        return "Concluído", "ok"
    if p.dados.get("erro"):
        return "Erro", "erro"
    if prox == "respondido":
        return "Aguardando respostas", "alerta"
    return "Em andamento", "andamento"


def mostrar_erro_claude(pai, msg: str):
    """Mensagem com o passo a passo e um botão para copiar o comando de instalação."""
    caixa = QMessageBox(pai)
    caixa.setIcon(QMessageBox.Warning)
    caixa.setWindowTitle("Claude Code")
    caixa.setText(msg)
    caixa.setTextInteractionFlags(Qt.TextSelectableByMouse)
    bt = caixa.addButton("Copiar comando de instalação", QMessageBox.ActionRole)
    caixa.addButton(QMessageBox.Ok)
    caixa.exec()
    if caixa.clickedButton() is bt:
        QGuiApplication.clipboard().setText("irm https://claude.ai/install.ps1 | iex")


# ====================================================================== trabalhador
class Trabalhador(QObject):
    aviso = Signal(str, float)          # -1 = indeterminado
    terminou = Signal(str, str)         # (status, mensagem)  status: ok | parado | erro | claude

    def __init__(self, projeto: Projeto, cfg: Config, ajuste: str | None = None):
        super().__init__()
        self.ajuste = ajuste
        self.pipe = Pipeline(projeto, cfg, lambda m, f=None: self.aviso.emit(m, -1.0 if f is None else f))

    def rodar(self):
        try:
            if self.ajuste:
                self.pipe.ajustar(self.ajuste)
                self.terminou.emit("ok", "E-mail ajustado.")
            else:
                self.pipe.executar()
                self.terminou.emit("ok", "E-mail pronto.")
        except Interrompido as e:
            self.terminou.emit("parado", str(e))
        except ClaudeNaoEncontrado as e:
            self.terminou.emit("claude", str(e))
        except ErroIA as e:
            self.terminou.emit("erro", str(e))
        except Exception as e:
            traceback.print_exc()
            self.terminou.emit("erro", f"{type(e).__name__}: {e}")


# ====================================================================== componentes
class Etapas(QWidget):
    """Linha do tempo vertical das etapas, desenhada à mão (círculos ligados por uma linha)."""

    ALT = 44

    def __init__(self):
        super().__init__()
        self.estados: list[tuple[str, str]] = []     # (rótulo, feito|atual|erro|pendente)
        self.rodando = False
        self.angulo = 0
        self.timer = QTimer(self); self.timer.timeout.connect(self._girar)
        self.setMinimumHeight(self.ALT * len(ETAPAS))

    def definir(self, estados, rodando: bool):
        self.estados, self.rodando = estados, rodando
        self.setMinimumHeight(self.ALT * len(estados))
        if rodando and not self.timer.isActive():
            self.timer.start(30)
        elif not rodando:
            self.timer.stop()
        self.update()

    def _girar(self):
        self.angulo = (self.angulo + 8) % 360
        self.update()

    def paintEvent(self, _):
        T = tema.T
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r, x = 11, 14
        for i, (rot, est) in enumerate(self.estados):
            cy = i * self.ALT + self.ALT / 2
            if i < len(self.estados) - 1:                 # linha até a próxima etapa
                cor = T["sucesso"] if est == "feito" else T["borda_forte"]
                p.setPen(QPen(QColor(cor), 2)); p.drawLine(x, int(cy + r + 2), x, int(cy + self.ALT - r - 2))
            c = QRectF(x - r, cy - r, 2 * r, 2 * r)
            if est == "feito":
                p.setPen(Qt.NoPen); p.setBrush(QColor(T["sucesso"])); p.drawEllipse(c)
                p.drawPixmap(c.adjusted(5, 5, -5, -5).toRect(), tema.pixmap("check", "#FFFFFF", 12))
            elif est == "erro":
                p.setPen(Qt.NoPen); p.setBrush(QColor(T["erro"])); p.drawEllipse(c)
                p.setPen(QPen(QColor("#FFFFFF"), 2.2, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(c.adjusted(7, 7, -7, -7).topLeft(), c.adjusted(7, 7, -7, -7).bottomRight())
                p.drawLine(c.adjusted(7, 7, -7, -7).topRight(), c.adjusted(7, 7, -7, -7).bottomLeft())
            elif est == "atual":
                p.setBrush(QColor(T["primaria_suave"])); p.setPen(QPen(QColor(T["primaria"]), 2)); p.drawEllipse(c)
                if self.rodando:
                    p.setPen(QPen(QColor(T["primaria"]), 2.5, Qt.SolidLine, Qt.RoundCap)); p.setBrush(Qt.NoBrush)
                    p.drawArc(c.adjusted(4, 4, -4, -4), -self.angulo * 16, 100 * 16)
                else:
                    p.setPen(Qt.NoPen); p.setBrush(QColor(T["primaria"])); p.drawEllipse(c.adjusted(7, 7, -7, -7))
            else:
                p.setBrush(QColor(T["superficie"])); p.setPen(QPen(QColor(T["borda_forte"]), 2)); p.drawEllipse(c)
            f = QFont(self.font()); f.setWeight(QFont.DemiBold if est in ("atual", "erro") else QFont.Normal)
            p.setFont(f)
            p.setPen(QColor(T["fraco"] if est == "pendente" else T["texto"]))
            p.drawText(QRectF(x + r + 14, cy - 12, self.width() - 60, 24), Qt.AlignVCenter, rot)
        p.end()


class ItemServico(QWidget):
    def __init__(self, p: Projeto):
        super().__init__()
        self.nome = p.nome
        v = QVBoxLayout(self); v.setContentsMargins(12, 10, 12, 10); v.setSpacing(6)
        n = rotulo(p.nome); n.setStyleSheet("font-weight:600; background:transparent")
        n.setWordWrap(True)
        v.addWidget(n)
        h = QHBoxLayout(); h.setSpacing(8)
        txt, tom = status_projeto(p)
        h.addWidget(chip(txt, tom))
        try:
            quando = datetime.fromisoformat(p.dados["atualizado_em"]).strftime("%d/%m %H:%M")
        except (KeyError, ValueError):
            quando = ""
        d = rotulo(quando, "fraco"); d.setStyleSheet("background:transparent")
        h.addStretch(); h.addWidget(d)
        v.addLayout(h)


class AreaVideo(QFrame):
    """Área de arrastar e soltar o vídeo (ou clicar para escolher)."""
    escolhido = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("dropzone")
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(190)
        v = QVBoxLayout(self); v.setAlignment(Qt.AlignCenter); v.setSpacing(6)
        self.img = QLabel(); self.img.setAlignment(Qt.AlignCenter); self.img.setStyleSheet("background:transparent")
        self.t1 = rotulo("Arraste o vídeo aqui"); self.t1.setAlignment(Qt.AlignCenter)
        self.t1.setStyleSheet("font-size:12pt; font-weight:600; background:transparent")
        self.t2 = rotulo("ou clique para escolher  •  MP4, MKV, AVI, MOV, WMV", "suave"); self.t2.setAlignment(Qt.AlignCenter)
        self.t2.setStyleSheet("background:transparent")
        for w in (self.img, self.t1, self.t2):
            v.addWidget(w)
        self.limpar()

    def limpar(self):
        self.caminho = ""
        self.img.clear()
        ICONES.aplicar(self.img, "upload", "suave", 34)
        self.t1.setText("Arraste o vídeo aqui")
        self.t2.setText("ou clique para escolher  •  MP4, MKV, AVI, MOV, WMV")

    def mostrar(self, caminho: str, miniatura: Path | None, duracao: float | None):
        self.caminho = caminho
        if miniatura and miniatura.exists():
            px = QPixmap(str(miniatura)).scaledToHeight(110, Qt.SmoothTransformation)
            self.img.setPixmap(px)
        self.t1.setText(Path(caminho).name)
        info = f"Duração {int(duracao // 60)}:{int(duracao % 60):02d}  •  " if duracao else ""
        self.t2.setText(info + "clique para trocar")

    def _ativo(self, sim: bool):
        self.setProperty("ativo", "true" if sim else "false")
        self.style().unpolish(self); self.style().polish(self)

    def mousePressEvent(self, _):
        arq, _ = QFileDialog.getOpenFileName(self, "Vídeo do procedimento", "",
                                             "Vídeos (*.mp4 *.mkv *.avi *.mov *.wmv *.webm *.m4v);;Todos (*.*)")
        if arq:
            self.escolhido.emit(arq)

    def dragEnterEvent(self, e):
        urls = e.mimeData().urls()
        if urls and urls[0].toLocalFile().lower().endswith(EXT_VIDEO):
            e.acceptProposedAction(); self._ativo(True)

    def dragLeaveEvent(self, _):
        self._ativo(False)

    def dropEvent(self, e):
        self._ativo(False)
        self.escolhido.emit(e.mimeData().urls()[0].toLocalFile())


class VerificadorLink(QObject):
    """Busca título/duração/miniatura do link em segundo plano (sem travar a tela)."""
    pronto = Signal(dict, str)        # (informações, erro)

    def __init__(self, url: str, ffmpeg: str):
        super().__init__()
        self.url, self.ffmpeg = url, ffmpeg

    def rodar(self):
        try:
            info = download.informacoes(self.url, self.ffmpeg)
        except download.ErroDownload as e:
            self.pronto.emit({}, str(e)); return
        except Exception as e:
            self.pronto.emit({}, f"Não foi possível verificar o link: {e}"); return
        if info.get("miniatura"):
            try:
                import urllib.request
                tmp = Path(tempfile.gettempdir()) / "GeradorRespostasEmailTID" / "miniatura_link"
                tmp.parent.mkdir(exist_ok=True)
                with urllib.request.urlopen(info["miniatura"], timeout=15) as r:
                    tmp.write_bytes(r.read(5_000_000))
                info["miniatura_arquivo"] = str(tmp)
            except Exception:
                pass
        self.pronto.emit(info, "")


class PainelLink(QFrame):
    """Campo para colar o link do vídeo, com verificação e prévia."""
    verificado = Signal(dict)

    def __init__(self, cfg: Config):
        super().__init__()
        self.cfg = cfg
        self.setObjectName("painel_link")
        self.setMinimumHeight(190)
        v = QVBoxLayout(self); v.setContentsMargins(22, 20, 22, 20); v.setSpacing(10)
        cab = QHBoxLayout(); ic = QLabel(); ICONES.aplicar(ic, "link", "destaque", 18); ic.setStyleSheet("background:transparent")
        cab.addWidget(ic)
        t = rotulo("Link do vídeo"); t.setStyleSheet("font-weight:600; background:transparent"); cab.addWidget(t); cab.addStretch()
        v.addLayout(cab)
        h = QHBoxLayout(); h.setSpacing(8)
        self.url = QLineEdit(); self.url.setPlaceholderText("Cole aqui o link gerado pela ferramenta de vídeos (https://…)")
        self.url.setClearButtonEnabled(True)
        self.url.returnPressed.connect(self.verificar)
        self.url.textChanged.connect(self._mudou)
        self.bt = botao("Verificar", None); self.bt.clicked.connect(self.verificar)
        h.addWidget(self.url, 1); h.addWidget(self.bt)
        v.addLayout(h)
        prev = QHBoxLayout(); prev.setSpacing(14)
        self.img = QLabel(); self.img.setStyleSheet("background:transparent"); self.img.setVisible(False)
        prev.addWidget(self.img, 0, Qt.AlignTop)
        self.estado = rotulo("O vídeo será baixado quando você clicar em Iniciar. Funciona com links diretos (.mp4) "
                             "e com páginas que exibem o vídeo. O link precisa abrir sem login.", "suave", True)
        self.estado.setStyleSheet("background:transparent")
        self.estado.setTextFormat(Qt.RichText)
        prev.addWidget(self.estado, 1)
        v.addLayout(prev)
        v.addStretch()
        self.info: dict = {}
        self._thread = None

    def _mudou(self):
        self.info = {}
        self.img.setVisible(False)

    def verificar(self):
        url = self.url.text().strip()
        if not download.link_valido(url):
            self.estado.setText(f"<span style='color:{tema.T['erro']}'>Informe um link completo, começando com https://</span>")
            return
        if self._thread:
            return
        self.bt.setEnabled(False); self.bt.setText("Verificando…")
        self.estado.setText("Verificando o link…")
        self._thread = QThread()
        self._trab = VerificadorLink(url, self.cfg.ffmpeg())
        self._trab.moveToThread(self._thread)
        self._thread.started.connect(self._trab.rodar)
        self._trab.pronto.connect(self._resultado)
        self._thread.start()

    def _resultado(self, info: dict, erro: str):
        self._thread.quit(); self._thread.wait(); self._thread = None
        self.bt.setEnabled(True); self.bt.setText("Verificar")
        if erro:
            self.info = {}
            self.img.setVisible(False)
            import html
            self.estado.setText(f"<span style='color:{tema.T['erro']}'>{html.escape(erro)}</span>".replace("\n", "<br>"))
            return
        self.info = info
        if info.get("miniatura_arquivo"):
            px = QPixmap(info["miniatura_arquivo"])
            if not px.isNull():
                self.img.setPixmap(px.scaledToHeight(90, Qt.SmoothTransformation)); self.img.setVisible(True)
        d = info.get("duracao")
        dur = f"Duração {int(d // 60)}:{int(d % 60):02d}  •  " if d else ""
        self.estado.setText(f"<span style='color:{tema.T['sucesso']}; font-weight:600'>✓ Vídeo encontrado</span><br>"
                            f"<b>{__import__('html').escape(info.get('titulo') or 'Sem título')}</b><br>"
                            f"<span style='color:{tema.T['suave']}'>{dur}será baixado ao clicar em Iniciar</span>")
        self.verificado.emit(info)

    def limpar(self):
        self.url.clear(); self.info = {}; self.img.setVisible(False)
        self.estado.setText("O vídeo será baixado quando você clicar em Iniciar. Funciona com links diretos (.mp4) "
                            "e com páginas que exibem o vídeo. O link precisa abrir sem login.")


class Toast(QLabel):
    def __init__(self, pai):
        super().__init__(pai)
        self.setObjectName("toast")
        self.efeito = QGraphicsOpacityEffect(self); self.setGraphicsEffect(self.efeito)
        self.anim = QPropertyAnimation(self.efeito, b"opacity", self)
        self.hide()

    def mostrar(self, texto: str):
        self.setText(texto); self.adjustSize()
        pai = self.parentWidget()
        self.move((pai.width() - self.width()) // 2, pai.height() - self.height() - 32)
        self.raise_(); self.show()
        self.anim.stop(); self.anim.setDuration(180); self.anim.setStartValue(0.0); self.anim.setEndValue(1.0)
        self.anim.start()
        QTimer.singleShot(1800, self._sumir)

    def _sumir(self):
        self.anim.stop(); self.anim.setDuration(300); self.anim.setStartValue(1.0); self.anim.setEndValue(0.0)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.finished.connect(self.hide)
        self.anim.start()


def pagina_rolavel(conteudo: QWidget) -> QScrollArea:
    s = QScrollArea(); s.setWidgetResizable(True); s.setFrameShape(QFrame.NoFrame)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    s.setWidget(conteudo)
    return s


def botao_excluir(sinal) -> QPushButton:
    b = botao("", "lixeira", "icone", 18)
    b.setToolTip("Excluir resposta")
    b.clicked.connect(sinal)
    return b


class Pagina(QWidget):
    """Base: conteúdo centralizado com largura máxima, para não esticar em telas largas."""

    def __init__(self):
        super().__init__()
        self.setObjectName("pagina")
        externo = QHBoxLayout(self); externo.setContentsMargins(36, 28, 36, 28)
        self.corpo = QWidget(); self.corpo.setObjectName("pagina"); self.corpo.setMaximumWidth(920)
        self.v = QVBoxLayout(self.corpo); self.v.setContentsMargins(0, 0, 0, 0); self.v.setSpacing(16)
        externo.addStretch(); externo.addWidget(self.corpo, 100); externo.addStretch()

    def cabecalho(self, titulo: str, sub: str = "") -> tuple[QLabel, QLabel]:
        t = rotulo(titulo, "titulo", True); s = rotulo(sub, "subtitulo", True)
        self.v.addWidget(t)
        if sub is not None:
            self.v.addWidget(s)
        return t, s


class CaixaEmailCliente(QPlainTextEdit):
    """Caixa do e-mail do cliente: aceita texto colado, arquivos .eml/.msg arrastados e prints colados
    (Ctrl+V de uma imagem vira anexo, que o Claude também vai olhar)."""
    arquivo = Signal(str)          # .eml/.msg/.txt solto na caixa
    imagem = Signal(QImage)        # print colado ou arrastado

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)

    def _arquivos(self, md) -> list[str]:
        return [u.toLocalFile() for u in md.urls() if u.isLocalFile()]

    def canInsertFromMimeData(self, md):
        return md.hasImage() or bool(self._arquivos(md)) or super().canInsertFromMimeData(md)

    def insertFromMimeData(self, md):
        arqs = self._arquivos(md)
        if arqs:
            for a in arqs:
                if a.lower().endswith(email_cliente.EXTENSOES):
                    self.arquivo.emit(a)
                elif a.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif")):
                    img = QImage(a)
                    if not img.isNull():
                        self.imagem.emit(img)
            return
        if md.hasImage() and not md.hasText():
            img = md.imageData()
            if isinstance(img, QImage) and not img.isNull():
                self.imagem.emit(img)
            return
        super().insertFromMimeData(md)

    def dragEnterEvent(self, e):
        if self._arquivos(e.mimeData()) or e.mimeData().hasImage():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if self._arquivos(e.mimeData()) or e.mimeData().hasImage():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if self._arquivos(e.mimeData()) or e.mimeData().hasImage():
            self.insertFromMimeData(e.mimeData()); e.acceptProposedAction()
        else:
            super().dropEvent(e)


# ====================================================================== páginas
class PaginaNovo(Pagina):
    criar = Signal(str, str, str, dict)    # (origem, assunto, tipo: arquivo|link, dados extras)

    def __init__(self, cfg: Config):
        super().__init__()
        self.cfg = cfg
        self.cabecalho("Nova resposta", "Escolha o vídeo com o procedimento (do computador ou por link). O programa "
                       "transcreve, captura as telas e escreve o e-mail para o cliente, com o passo a passo e as "
                       "telas destacadas.")
        c, cv = cartao(margem=24)
        seg = QFrame(); seg.setObjectName("segmentos")
        sh = QHBoxLayout(seg); sh.setContentsMargins(3, 3, 3, 3); sh.setSpacing(2)
        self.grupo = QButtonGroup(self)
        self.bt_arquivo = botao("Arquivo do computador", "monitor", tam=15)
        self.bt_link = botao("Link da web", "link", tam=15)
        for i, b in enumerate((self.bt_arquivo, self.bt_link)):
            b.setObjectName("segmento"); b.setCheckable(True)
            self.grupo.addButton(b, i); sh.addWidget(b)
        self.bt_arquivo.setChecked(True)
        lin = QHBoxLayout(); lin.addWidget(seg); lin.addStretch()
        cv.addLayout(lin)
        self.origens = QStackedWidget()
        self.area = AreaVideo(); self.area.escolhido.connect(self._escolher)
        self.link = PainelLink(cfg); self.link.verificado.connect(self._link_ok)
        self.origens.addWidget(self.area); self.origens.addWidget(self.link)
        self.grupo.idClicked.connect(self.origens.setCurrentIndex)
        cv.addWidget(self.origens)
        g = QGridLayout(); g.setHorizontalSpacing(16); g.setVerticalSpacing(6)
        g.addWidget(rotulo("Assunto / procedimento", "suave"), 0, 0)
        g.addWidget(rotulo("Cliente / contato", "suave"), 0, 1)
        self.nome = QLineEdit(); self.nome.setPlaceholderText("Ex.: Como informar o Valor Frete no romaneio")
        self.cliente = QLineEdit(); self.cliente.setPlaceholderText("Ex.: Maria – Transportes Silva")
        g.addWidget(self.nome, 1, 0); g.addWidget(self.cliente, 1, 1)
        g.addWidget(rotulo("Para (e-mail do cliente)", "suave"), 2, 0)
        self.para = QLineEdit(); self.para.setPlaceholderText("cliente@empresa.com.br")
        g.addWidget(self.para, 3, 0)
        self.telas = QCheckBox("Incluir as telas no e-mail"); self.telas.setChecked(cfg.incluir_telas)
        g.addWidget(self.telas, 3, 1)
        g.setColumnStretch(0, 3); g.setColumnStretch(1, 2)
        cv.addSpacing(6); cv.addLayout(g)

        # ---- e-mail do cliente (contexto)
        cab = QHBoxLayout(); cab.setSpacing(8)
        cab.addWidget(rotulo("E-mail do cliente (opcional) — para a resposta continuar a conversa", "suave"))
        cab.addStretch()
        self.bt_importar = botao("Importar e-mail (.eml / .msg)", "email", tam=14)
        self.bt_importar.setToolTip("Novo Outlook: abra o e-mail › ⋯ › Salvar como (gera .eml).\n"
                                    "Outlook clássico: arraste o e-mail para a Área de Trabalho (gera .msg).\n"
                                    "Depois importe o arquivo aqui ou arraste-o para a caixa.")
        self.bt_importar.clicked.connect(self._importar)
        cab.addWidget(self.bt_importar)
        cv.addSpacing(6); cv.addLayout(cab)
        self.mensagem = CaixaEmailCliente(); self.mensagem.setMinimumHeight(130)
        self.mensagem.setPlaceholderText(
            "Cole aqui o e-mail que o cliente enviou — de preferência a conversa inteira, com as respostas "
            "anteriores (Ctrl+A e Ctrl+C no e-mail aberto).\n"
            "Também dá para arrastar o arquivo .eml/.msg para cá ou colar prints (Ctrl+V) que o cliente mandou.\n"
            "O e-mail gerado vai responder ao que o cliente perguntou, como continuação da conversa.")
        self.mensagem.arquivo.connect(self._ler_arquivo)
        self.mensagem.imagem.connect(self._colar_imagem)
        cv.addWidget(self.mensagem)
        lin_anexos = QHBoxLayout(); lin_anexos.setSpacing(8)
        self.lbl_anexos = rotulo("", "suave")
        self.bt_tirar_anexos = botao("Remover imagens", "lixeira", tam=13)
        self.bt_tirar_anexos.clicked.connect(self._limpar_anexos)
        lin_anexos.addWidget(self.lbl_anexos); lin_anexos.addWidget(self.bt_tirar_anexos); lin_anexos.addStretch()
        cv.addLayout(lin_anexos)
        self.anexos: list[str] = []
        self._pasta_anexos = Path(tempfile.gettempdir()) / "GeradorRespostasEmailTID" / "email_cliente"
        self._pasta_anexos.mkdir(parents=True, exist_ok=True)
        for velho in self._pasta_anexos.glob("*"):      # sobras de sessões anteriores
            try:
                velho.unlink()
            except OSError:
                pass
        self._mostrar_anexos()
        h = QHBoxLayout()
        self.bt = botao("Gerar e-mail", "play", "primario", 14)
        self.bt.clicked.connect(self._iniciar)
        h.addStretch(); h.addWidget(self.bt); cv.addSpacing(6); cv.addLayout(h)
        self.v.addWidget(c)

        dica, dv = cartao("cartao_suave", 18)
        cab = QHBoxLayout(); ic = QLabel(); ICONES.aplicar(ic, "ideia", "destaque", 18)
        cab.addWidget(ic); cab.addWidget(rotulo("Dicas para um bom vídeo", "titulo_cartao")); cab.addStretch()
        dv.addLayout(cab)
        dv.addWidget(rotulo("•  Faça o procedimento do começo ao fim, falando o caminho dos menus e o nome de cada campo ou botão.\n"
                            "•  Comente os cuidados e as exceções que o cliente precisa saber.\n"
                            "•  Grave em boa resolução, com a janela do sistema bem visível.", "suave", True))
        self.v.addWidget(dica)
        self.v.addStretch()

    def _escolher(self, arq: str):
        if not Path(arq).is_file():
            return
        tmp = Path(tempfile.gettempdir()) / "GeradorRespostasEmailTID" / "miniatura.png"
        tmp.parent.mkdir(exist_ok=True)
        try:
            dur = video.duracao(self.cfg.ffmpeg(), Path(arq))
        except Exception:
            dur = None
        self.area.mostrar(arq, video.miniatura(self.cfg.ffmpeg(), Path(arq), tmp), dur)
        if not self.nome.text():
            self.nome.setText(Path(arq).stem)

    def _link_ok(self, info: dict):
        if not self.nome.text().strip() and info.get("titulo"):
            self.nome.setText(info["titulo"][:80])

    # ---- e-mail do cliente
    def _importar(self):
        arq, _ = QFileDialog.getOpenFileName(self, "E-mail do cliente", "",
                                             "E-mails (*.eml *.msg *.txt *.html *.htm);;Todos (*.*)")
        if arq:
            self._ler_arquivo(arq)

    def _ler_arquivo(self, arq: str):
        try:
            em = email_cliente.ler(arq)
        except Exception as e:
            QMessageBox.warning(self, "E-mail do cliente", f"Não foi possível ler o e-mail:\n{e}")
            return
        if not em.texto.strip() and not em.imagens:
            QMessageBox.information(self, "E-mail do cliente", "O arquivo não tem texto nem imagens.")
            return
        self.mensagem.setPlainText(email_cliente.anexar_texto(self.mensagem.toPlainText(), em.como_contexto()))
        for nome, dados in em.imagens:
            self._guardar_imagem(dados, Path(nome).suffix or ".png")
        if not self.para.text().strip() and em.email:
            self.para.setText(em.email)
        if not self.cliente.text().strip() and em.remetente and "@" not in em.remetente:
            self.cliente.setText(em.remetente)
        if not self.nome.text().strip() and em.assunto:
            self.nome.setText(email_cliente.assunto_sem_prefixo(em.assunto)[:80])
        self._mostrar_anexos()

    def _guardar_imagem(self, dados: bytes, ext: str):
        if len(self.anexos) >= email_cliente.MAX_IMAGENS:
            return
        arq = self._pasta_anexos / f"imagem_{len(self.anexos) + 1:02d}_{datetime.now():%H%M%S%f}{ext}"
        arq.write_bytes(dados)
        self.anexos.append(str(arq))

    def _colar_imagem(self, img: QImage):
        if len(self.anexos) >= email_cliente.MAX_IMAGENS:
            QMessageBox.information(self, "Imagens", f"Limite de {email_cliente.MAX_IMAGENS} imagens do cliente.")
            return
        arq = self._pasta_anexos / f"print_{len(self.anexos) + 1:02d}_{datetime.now():%H%M%S%f}.png"
        if img.save(str(arq), "PNG"):
            self.anexos.append(str(arq))
            self._mostrar_anexos()

    def _limpar_anexos(self):
        self.anexos = []
        self._mostrar_anexos()

    def _mostrar_anexos(self):
        n = len(self.anexos)
        self.lbl_anexos.setText((f"{n} imagem do cliente" if n == 1 else f"{n} imagens do cliente") + " — o Claude também vai olhar" if n else "")
        self.lbl_anexos.setVisible(bool(n)); self.bt_tirar_anexos.setVisible(bool(n))

    def _iniciar(self):
        por_link = self.origens.currentWidget() is self.link
        if por_link:
            origem = self.link.url.text().strip()
            if not download.link_valido(origem):
                QMessageBox.warning(self, "Link", "Informe o link completo do vídeo, começando com https://")
                self.link.url.setFocus()
                return
        else:
            origem = self.area.caminho
            if not Path(origem).is_file():
                QMessageBox.warning(self, "Vídeo", "Escolha o vídeo do procedimento.")
                return
        if not self.nome.text().strip():
            QMessageBox.warning(self, "Assunto", "Informe o assunto ou procedimento.")
            self.nome.setFocus()
            return
        extras = {"cliente": self.cliente.text().strip(), "mensagem_cliente": self.mensagem.toPlainText().strip(),
                  "para": self.para.text().strip(), "incluir_telas": self.telas.isChecked(),
                  "anexos_cliente": list(self.anexos)}
        self.criar.emit(origem, self.nome.text().strip(), "link" if por_link else "arquivo", extras)

    def limpar(self):
        self.area.limpar(); self.link.limpar(); self.nome.clear(); self.cliente.clear()
        self.mensagem.clear(); self.para.clear(); self.telas.setChecked(self.cfg.incluir_telas)
        self._limpar_anexos()


class PaginaProjeto(Pagina):
    continuar = Signal()
    pausar = Signal()
    refazer = Signal(str)
    abrir_pasta = Signal()
    excluir = Signal()

    def __init__(self):
        super().__init__()
        cab = QHBoxLayout()
        self.titulo = rotulo("", "titulo", True); cab.addWidget(self.titulo, 1)
        self.bt_excluir = botao_excluir(self.excluir); cab.addWidget(self.bt_excluir, 0, Qt.AlignVCenter)
        self.v.addLayout(cab)
        self.sub = rotulo("", "subtitulo", True); self.v.addWidget(self.sub)
        c, cv = cartao(margem=24)
        topo = QHBoxLayout()
        topo.addWidget(rotulo("Progresso", "titulo_cartao")); topo.addStretch()
        self.chip = chip("", "neutro"); topo.addWidget(self.chip)
        cv.addLayout(topo)
        self.etapas = Etapas(); cv.addWidget(self.etapas)

        self.erro, ev = cartao("aviso_erro", 14)
        eh = QHBoxLayout(); ic = QLabel(); ICONES.aplicar(ic, "alerta", "erro", 18)
        eh.addWidget(ic, 0, Qt.AlignTop); self.erro_txt = rotulo("", quebra=True)
        self.erro_txt.setTextInteractionFlags(Qt.TextSelectableByMouse)
        eh.addWidget(self.erro_txt, 1); ev.addLayout(eh)
        cv.addWidget(self.erro)

        self.msg = rotulo("", "suave", True); cv.addWidget(self.msg)
        self.barra = QProgressBar(); self.barra.setTextVisible(False); cv.addWidget(self.barra)
        h = QHBoxLayout(); h.setSpacing(8)
        self.bt_cont = botao("Continuar", "play", "primario", 14); self.bt_cont.clicked.connect(self.continuar)
        self.bt_pausa = botao("Pausar", "pausa", tam=14); self.bt_pausa.clicked.connect(self.pausar)
        self.bt_pasta = botao("Abrir pasta", "pasta", "fantasma"); self.bt_pasta.clicked.connect(self.abrir_pasta)
        for w in (self.bt_cont, self.bt_pausa, self.bt_pasta):
            h.addWidget(w)
        h.addStretch()
        self.refazer_cb = QComboBox()
        for chave, rot in ETAPAS[1:]:
            self.refazer_cb.addItem(rot, chave)
        self.bt_refazer = botao("Refazer a partir de", "refazer", "fantasma")
        self.bt_refazer.clicked.connect(lambda: self.refazer.emit(self.refazer_cb.currentData()))
        h.addWidget(self.bt_refazer); h.addWidget(self.refazer_cb)
        cv.addSpacing(4); cv.addLayout(h)
        self.v.addWidget(c)
        self.v.addStretch()

    def mostrar(self, p: Projeto, rodando: bool):
        self.titulo.setText(p.nome)
        partes = [f"Cliente: {p.cliente or 'não informado'}"]
        if p.origem_url:
            from urllib.parse import urlparse
            partes.append(f"Vídeo via link ({urlparse(p.origem_url).netloc})")
        try:
            partes.append("Criado em " + datetime.fromisoformat(p.dados["criado_em"]).strftime("%d/%m/%Y %H:%M"))
        except (KeyError, ValueError):
            pass
        self.sub.setText("   •   ".join(partes))
        prox = p.proxima_etapa()
        erro = p.dados.get("erro")
        estados = []
        for chave, rot in ETAPAS:
            if p.concluida(chave):
                estados.append((rot, "feito"))
            elif erro and erro["etapa"] == chave and not rodando:
                estados.append((rot, "erro"))
            elif chave == prox:
                estados.append((rot, "atual"))
            else:
                estados.append((rot, "pendente"))
        self.etapas.definir(estados, rodando)
        txt, tom = ("Processando", "andamento") if rodando else status_projeto(p)
        self.chip.setText(txt); self.chip.setProperty("tom", tom)
        self.chip.style().unpolish(self.chip); self.chip.style().polish(self.chip)
        self.erro.setVisible(bool(erro) and not rodando)
        if erro:
            self.erro_txt.setText(f"<b>Parou com erro:</b> {erro['mensagem']}<br>"
                                  "Corrija o problema e clique em Continuar: o que já foi feito não será refeito.")
        if not rodando:
            self.msg.setText("" if erro else ("Progresso salvo. Clique em Continuar para seguir de onde parou."
                                               if prox else "E-mail pronto."))
            self.barra.setVisible(False)
        self.bt_cont.setEnabled(not rodando and prox is not None)
        self.bt_pausa.setEnabled(rodando)
        self.bt_refazer.setEnabled(not rodando); self.refazer_cb.setEnabled(not rodando)
        self.bt_excluir.setEnabled(not rodando)

    def progresso(self, msg: str, frac: float):
        self.msg.setText(msg)
        self.barra.setVisible(True)
        if frac < 0:
            self.barra.setRange(0, 0)
        else:
            self.barra.setRange(0, 100); self.barra.setValue(int(frac * 100))


class PaginaPerguntas(Pagina):
    salvar = Signal(dict, bool)
    excluir = Signal()

    def __init__(self):
        super().__init__()
        cab = QHBoxLayout()
        t = rotulo("Dúvidas antes de finalizar", "titulo"); cab.addWidget(t); cab.addStretch()
        self.contador = chip("", "neutro"); cab.addWidget(self.contador, 0, Qt.AlignVCenter)
        cab.addWidget(botao_excluir(self.excluir), 0, Qt.AlignVCenter)
        self.v.addLayout(cab)
        self.v.addWidget(rotulo("O vídeo deixou estes pontos em aberto. Responda ou use a sugestão, para que o "
                                "e-mail fique completo e correto. Você pode salvar e continuar depois.",
                                "subtitulo", True))
        self.lista = QWidget(); self.lista.setObjectName("pagina")
        self.lv = QVBoxLayout(self.lista); self.lv.setContentsMargins(0, 0, 8, 0); self.lv.setSpacing(12)
        self.v.addWidget(pagina_rolavel(self.lista), 1)
        h = QHBoxLayout()
        b1 = botao("Salvar e continuar depois", "salvar", tam=15); b1.clicked.connect(lambda: self._salvar(False))
        b2 = botao("Finalizar e-mail", "seta", "primario", 15, icone_depois=True)
        b2.clicked.connect(lambda: self._salvar(True))
        h.addStretch(); h.addWidget(b1); h.addWidget(b2)
        self.v.addLayout(h)
        self.campos: dict[str, QPlainTextEdit] = {}

    def mostrar(self, perguntas: list[dict], respostas: dict):
        while self.lv.count():
            w = self.lv.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.campos = {}
        for q in perguntas:
            c, cv = cartao(margem=18)
            topo = QHBoxLayout(); topo.setSpacing(10)
            topo.addWidget(chip(q["id"], "andamento"), 0, Qt.AlignTop)
            topo.addWidget(rotulo(f"<b>{q['pergunta']}</b>", quebra=True), 1)
            cv.addLayout(topo)
            cv.addWidget(rotulo(q["motivo"], "suave", True))
            ed = QPlainTextEdit(respostas.get(q["id"], "")); ed.setFixedHeight(64)
            ed.setPlaceholderText("Digite a resposta…")
            ed.textChanged.connect(self._contar)
            cv.addWidget(ed)
            sug = QHBoxLayout(); sug.setSpacing(6)
            ic = QLabel(); ICONES.aplicar(ic, "ideia", "suave", 15); ic.setContentsMargins(0, 1, 0, 0)
            sug.addWidget(ic, 0, Qt.AlignTop)
            sug.addWidget(rotulo(f"Sugestão: {q['sugestao']}", "fraco", True), 1)
            bs = botao("Usar sugestão", None, "fantasma")
            bs.clicked.connect(lambda _=False, e=ed, s=q["sugestao"]: e.setPlainText(s))
            sug.addWidget(bs, 0, Qt.AlignTop)
            cv.addLayout(sug)
            self.lv.addWidget(c)
            self.campos[q["id"]] = ed
        self.lv.addStretch()
        self._contar()

    def _contar(self):
        n = sum(1 for e in self.campos.values() if e.toPlainText().strip())
        tot = len(self.campos)
        self.contador.setText(f"{n} de {tot} respondidas")
        self.contador.setProperty("tom", "ok" if n == tot else "neutro")
        self.contador.style().unpolish(self.contador); self.contador.style().polish(self.contador)

    def _salvar(self, finalizar: bool):
        resp = {k: e.toPlainText().strip() for k, e in self.campos.items()}
        if finalizar and any(not r for r in resp.values()):
            if QMessageBox.question(self, "Perguntas sem resposta",
                                    "Há perguntas sem resposta. Nelas será mantida a sugestão. Continuar?") != QMessageBox.Yes:
                return
        self.salvar.emit(resp, finalizar)


class PaginaResultado(Pagina):
    refazer = Signal(str)
    aviso = Signal(str)                  # texto do toast
    abrir_eml = Signal()
    abrir_pasta = Signal()
    excluir = Signal()
    ajustar = Signal(str)
    desfazer = Signal()
    assunto_mudou = Signal(str)
    configurar = Signal()

    SUGESTOES = ("Mais curto", "Mais formal", "Mais detalhado", "Tratar por você", "Sem imagens")

    def __init__(self):
        super().__init__()
        cab = QHBoxLayout()
        self.titulo = rotulo("", "titulo", True); cab.addWidget(self.titulo, 1)
        cab.addWidget(chip("Pronto", "ok"), 0, Qt.AlignVCenter)
        cab.addWidget(botao_excluir(self.excluir), 0, Qt.AlignVCenter)
        self.v.addLayout(cab)
        self.sub = rotulo("", "subtitulo", True); self.v.addWidget(self.sub)

        # ---- aviso de assinatura não configurada
        self.sem_assinatura, sv = cartao("cartao_suave", 12)
        sh = QHBoxLayout(); ic = QLabel(); ICONES.aplicar(ic, "usuario", "destaque", 16); sh.addWidget(ic)
        sh.addWidget(rotulo("Sua assinatura ainda não foi configurada: o e-mail termina só com \"Atenciosamente,\".",
                            "suave", True), 1)
        bcfg = botao("Configurar assinatura", "ajustes", "fantasma"); bcfg.clicked.connect(self.configurar)
        sh.addWidget(bcfg); sv.addLayout(sh)
        self.v.addWidget(self.sem_assinatura)

        # ---- e-mail
        c, cv = cartao(margem=22)
        g = QGridLayout(); g.setHorizontalSpacing(10); g.setVerticalSpacing(8)
        g.addWidget(rotulo("Para", "suave"), 0, 0)
        self.para = rotulo("", quebra=True); self.para.setTextInteractionFlags(Qt.TextSelectableByMouse)
        g.addWidget(self.para, 0, 1, 1, 2)
        g.addWidget(rotulo("Assunto", "suave"), 1, 0)
        self.assunto = QLineEdit(); self.assunto.editingFinished.connect(self._assunto)
        g.addWidget(self.assunto, 1, 1)
        b = botao("", "copiar", "icone", 16); b.setToolTip("Copiar assunto"); b.clicked.connect(self._copiar_assunto)
        g.addWidget(b, 1, 2)
        g.setColumnStretch(1, 1)
        cv.addLayout(g)
        self.previa = QTextBrowser(); self.previa.setObjectName("previa"); self.previa.setMinimumHeight(380)
        self.previa.setOpenExternalLinks(True)
        cv.addWidget(self.previa, 1)
        h = QHBoxLayout(); h.setSpacing(8)
        b = botao("Copiar e-mail", "copiar", "primario", 15); b.setToolTip("Copia o e-mail formatado, com as imagens. "
                                                                         "Cole na mensagem do Outlook (Ctrl+V).")
        b.clicked.connect(self._copiar); h.addWidget(b)
        b = botao("Abrir como novo e-mail", "email", tam=15)
        b.setToolTip("Abre a mensagem pronta no seu programa de e-mail (Outlook): é só conferir e enviar.")
        b.clicked.connect(self.abrir_eml); h.addWidget(b)
        b = botao("Copiar só texto", None, "fantasma"); b.clicked.connect(self._copiar_texto); h.addWidget(b)
        h.addStretch()
        b = botao("Abrir pasta", "pasta", "fantasma"); b.clicked.connect(self.abrir_pasta); h.addWidget(b)
        cv.addLayout(h)
        self.v.addWidget(c, 1)

        # ---- ajuste com IA
        c, cv = cartao(margem=20)
        topo = QHBoxLayout(); ic = QLabel(); ICONES.aplicar(ic, "ideia", "destaque", 18); topo.addWidget(ic)
        topo.addWidget(rotulo("Ajustar com IA", "titulo_cartao")); topo.addStretch()
        self.bt_desfazer = botao("Desfazer último ajuste", "refazer", "fantasma"); self.bt_desfazer.clicked.connect(self.desfazer)
        topo.addWidget(self.bt_desfazer)
        cv.addLayout(topo)
        h = QHBoxLayout(); h.setSpacing(8)
        self.pedido = QLineEdit(); self.pedido.setPlaceholderText(
            "Peça uma mudança. Ex.: explique também como alterar um romaneio já gravado")
        self.pedido.returnPressed.connect(self._ajustar)
        self.bt_ajustar = botao("Ajustar", "seta", "primario", 14, icone_depois=True)
        self.bt_ajustar.clicked.connect(self._ajustar)
        h.addWidget(self.pedido, 1); h.addWidget(self.bt_ajustar)
        cv.addLayout(h)
        s = QHBoxLayout(); s.setSpacing(6)
        self.bts_sugestao = []
        for txt in self.SUGESTOES:
            b = botao(txt, None, "fantasma"); b.clicked.connect(lambda _=False, x=txt: self._ajustar(x))
            s.addWidget(b); self.bts_sugestao.append(b)
        s.addStretch()
        b = botao("Montar de novo", "refazer", "fantasma"); b.setToolTip("Monta o e-mail outra vez (ex.: após mudar a assinatura)")
        b.clicked.connect(lambda: self.refazer.emit("documento")); s.addWidget(b); self.bts_sugestao.append(b)
        self.bt_perg = botao("Revisar respostas", "salvar", "fantasma")
        self.bt_perg.clicked.connect(lambda: self.refazer.emit("respondido")); s.addWidget(self.bt_perg)
        cv.addLayout(s)
        self.msg = rotulo("", "suave", True); self.msg.setVisible(False); cv.addWidget(self.msg)
        self.barra = QProgressBar(); self.barra.setTextVisible(False); self.barra.setRange(0, 0)
        self.barra.setVisible(False); cv.addWidget(self.barra)
        self.v.addWidget(c)
        self.projeto = None
        self.email: dict = {}
        self.fmt = mensagem.Formato()

    def mostrar(self, p: Projeto, fmt: "mensagem.Formato"):
        self.projeto, self.fmt = p, fmt
        self.email = p.ler_json("ia/email_final.json") or {}
        self.titulo.setText(p.nome)
        partes = [f"Cliente: {p.cliente or 'não informado'}"]
        if self.email.get("caminho"):
            partes.append(self.email["caminho"])
        self.sub.setText("   •   ".join(partes))
        self.para.setText(p.dados.get("para") or "<span style='color:gray'>informe ao enviar</span>")
        self.assunto.setText(self.email.get("assunto", ""))
        self.sem_assinatura.setVisible(not fmt.assinatura.strip() and not fmt.assinatura_imagem)
        corpo = mensagem.html_para_previa(self.email, fmt, p.pasta / "figuras")
        doc = QTextDocument(self.previa)          # documento novo: não reaproveita imagens antigas do cache
        doc.setDocumentMargin(18)
        doc.setHtml(corpo)
        self.previa.setDocument(doc)
        self.bt_perg.setVisible(bool((p.ler_json("ia/email_inicial.json") or {}).get("perguntas")))
        self.bt_desfazer.setVisible(bool(p.dados.get("ajustes")))
        self.ocupado(False)

    def ocupado(self, sim: bool, msg: str = ""):
        for w in [self.bt_ajustar, self.pedido, self.bt_desfazer, self.assunto] + self.bts_sugestao:
            w.setEnabled(not sim)
        self.barra.setVisible(sim); self.msg.setVisible(sim); self.msg.setText(msg)
        if not sim:
            self.pedido.clear()

    def progresso(self, msg: str, _frac: float):
        self.msg.setText(msg)

    def _ajustar(self, texto: str | None = None):
        pedido = (texto or self.pedido.text()).strip()
        if pedido:
            self.ajustar.emit(pedido)

    def _assunto(self):
        if self.email and self.assunto.text().strip() and self.assunto.text().strip() != self.email.get("assunto"):
            self.assunto_mudou.emit(self.assunto.text().strip())

    def _copiar(self):
        if not self.projeto:
            return
        self._assunto()
        html = mensagem.html_para_copiar(self.email, self.fmt, self.projeto.pasta / "figuras")
        texto = mensagem.gerar_texto(self.email, self.fmt)
        if area_transferencia.disponivel():
            try:
                area_transferencia.copiar(html, texto)
            except OSError as e:
                QMessageBox.warning(self, "Copiar", f"Não foi possível copiar: {e}")
                return
        else:
            md = QMimeData(); md.setHtml(html); md.setText(texto)
            QGuiApplication.clipboard().setMimeData(md)
        self.aviso.emit("E-mail copiado com as imagens — cole no corpo da mensagem")

    def _copiar_texto(self):
        QGuiApplication.clipboard().setText(mensagem.gerar_texto(self.email, self.fmt))
        self.aviso.emit("Texto copiado")

    def _copiar_assunto(self):
        QGuiApplication.clipboard().setText(self.assunto.text().strip())
        self.aviso.emit("Assunto copiado")


class PaginaVazia(Pagina):
    novo = Signal()

    def __init__(self):
        super().__init__()
        self.v.addStretch()
        ic = QLabel(); ic.setAlignment(Qt.AlignCenter); ICONES.aplicar(ic, "email", "suave", 48)
        self.v.addWidget(ic)
        t = rotulo("Nenhuma resposta selecionada", "titulo_cartao"); t.setAlignment(Qt.AlignCenter); self.v.addWidget(t)
        s = rotulo("Escolha uma resposta na lista ou crie uma nova a partir do vídeo do procedimento.", "suave")
        s.setAlignment(Qt.AlignCenter)
        self.v.addWidget(s)
        h = QHBoxLayout(); b = botao("Nova resposta", "mais", "primario", 15); b.clicked.connect(self.novo)
        h.addStretch(); h.addWidget(b); h.addStretch(); self.v.addLayout(h)
        self.v.addStretch()


# ====================================================================== configurações
def salvar_imagem_assinatura(origem: Path) -> Path:
    """Copia a imagem para a pasta do programa (em PNG, sem perder qualidade), para não depender
    do arquivo original continuar existindo."""
    from PIL import Image
    from .config import pasta_app
    destino = pasta_app() / f"assinatura_{datetime.now():%Y%m%d%H%M%S}.png"
    with Image.open(origem) as im:
        im = im.convert("RGBA") if im.mode in ("P", "LA", "RGBA") else im.convert("RGB")
        im.save(destino, optimize=True)
    return destino


def limpar_imagens_assinatura(manter: str):
    """Apaga cópias antigas, guardando só a imagem em uso."""
    from .config import pasta_app
    for antiga in pasta_app().glob("assinatura_*.png"):
        if not manter or antiga != Path(manter):
            try:
                antiga.unlink()
            except OSError:
                pass


class DialogoConfig(QDialog):
    def __init__(self, cfg: Config, pai=None):
        super().__init__(pai)
        self.cfg = cfg
        self.setWindowTitle("Configurações")
        self.setMinimumWidth(620)
        f = QFormLayout(self); f.setContentsMargins(24, 24, 24, 24); f.setVerticalSpacing(12); f.setHorizontalSpacing(16)
        self.tema = QComboBox(); self.tema.addItem("Claro", "claro"); self.tema.addItem("Escuro", "escuro")
        self.tema.setCurrentIndex(max(0, self.tema.findData(cfg.tema)))
        f.addRow("Tema:", self.tema)
        self.assinatura = QPlainTextEdit(cfg.assinatura); self.assinatura.setFixedHeight(96)
        self.assinatura.setPlaceholderText("Seu Nome\nAnalista de Suporte | TID Software\n(00) 0000-0000 | www.tidsoftware.com.br")
        f.addRow("Assinatura do e-mail:", self.assinatura)
        self.img_assin = cfg.assinatura_imagem
        ha = QHBoxLayout(); ha.setSpacing(8)
        self.prev_assin = QLabel(); self.prev_assin.setMinimumHeight(40)
        self.prev_assin.setStyleSheet("background:#FFFFFF; border:1px solid #DDDDDD; border-radius:6px; padding:4px")
        ha.addWidget(self.prev_assin, 1)
        bi = botao("Escolher imagem…", "upload", tam=15); bi.clicked.connect(self._escolher_img)
        self.bt_tirar = botao("", "lixeira", "icone", 16); self.bt_tirar.setToolTip("Remover imagem")
        self.bt_tirar.clicked.connect(lambda: self._definir_img(""))
        ha.addWidget(bi); ha.addWidget(self.bt_tirar)
        f.addRow("Imagem da assinatura:", ha)
        self.larg_assin = QSpinBox(); self.larg_assin.setRange(0, 1200); self.larg_assin.setSingleStep(10)
        self.larg_assin.setValue(cfg.assinatura_imagem_largura); self.larg_assin.setSuffix(" px")
        self.larg_assin.setSpecialValueText("tamanho original (até 600 px)")
        self.larg_assin.setButtonSymbols(QSpinBox.NoButtons)
        f.addRow("Largura da imagem:", self.larg_assin)
        self._definir_img(cfg.assinatura_imagem)
        hf = QHBoxLayout(); hf.setSpacing(8)
        self.fonte = QComboBox(); self.fonte.setEditable(True)
        self.fonte.addItems(["Aptos", "Calibri", "Arial", "Segoe UI", "Verdana", "Tahoma"])
        self.fonte.setCurrentText(cfg.fonte_email)
        self.tam_fonte = QSpinBox(); self.tam_fonte.setRange(8, 16); self.tam_fonte.setValue(cfg.tamanho_fonte_email)
        self.tam_fonte.setSuffix(" pt"); self.tam_fonte.setButtonSymbols(QSpinBox.NoButtons)
        hf.addWidget(self.fonte, 1); hf.addWidget(self.tam_fonte)
        f.addRow("Fonte do e-mail:", hf)
        self.larg_img = QSpinBox(); self.larg_img.setRange(400, 1600); self.larg_img.setSingleStep(50)
        self.larg_img.setValue(cfg.largura_imagem_email); self.larg_img.setSuffix(" px")
        self.larg_img.setButtonSymbols(QSpinBox.NoButtons)
        self.larg_img.setToolTip("As telas mantêm a resolução original; este é só o tamanho em que aparecem no e-mail.")
        f.addRow("Largura máx. das telas:", self.larg_img)
        self.tom = QComboBox()
        self.tom.addItem("Cordial (\"Olá, Maria\", trata por você)", "cordial")
        self.tom.addItem("Formal (\"Prezada Maria\", trata por senhor/senhora)", "formal")
        self.tom.setCurrentIndex(max(0, self.tom.findData(cfg.tom)))
        f.addRow("Tom do e-mail:", self.tom)
        self.incluir = QCheckBox("Incluir as telas do vídeo no e-mail")
        self.incluir.setChecked(cfg.incluir_telas)
        f.addRow("", self.incluir)
        self.max_telas = QSpinBox(); self.max_telas.setRange(1, 10); self.max_telas.setValue(cfg.max_telas_email)
        self.max_telas.setButtonSymbols(QSpinBox.NoButtons)
        f.addRow("Máximo de imagens:", self.max_telas)
        self.pasta = QLineEdit(cfg.pasta_projetos)
        bp = botao("", "pasta", tam=16); bp.clicked.connect(self._escolher_pasta)
        h = QHBoxLayout(); h.addWidget(self.pasta); h.addWidget(bp)
        f.addRow("Pasta das respostas:", h)
        self.provedor = QComboBox()
        self.provedor.addItem("Claude local (Claude Code neste computador)", "claude_local")
        self.provedor.addItem("API da Anthropic (em breve)", "claude_api")
        self.provedor.model().item(1).setEnabled(False)
        f.addRow("Inteligência artificial:", self.provedor)
        self.claude = QLineEdit(cfg.caminho_claude)
        self.claude.setPlaceholderText(f"automático: {cfg.claude() or 'não encontrado'}")
        bcp = botao("", "pasta", tam=16); bcp.clicked.connect(self._escolher_claude)
        bc = botao("Testar"); bc.clicked.connect(self._testar)
        h = QHBoxLayout(); h.addWidget(self.claude); h.addWidget(bcp); h.addWidget(bc)
        f.addRow("Executável do Claude:", h)
        self.modelo = QLineEdit(cfg.modelo_claude)
        self.modelo.setPlaceholderText("padrão do Claude Code (ex.: opus, sonnet)")
        f.addRow("Modelo do Claude:", self.modelo)
        self.whisper = QComboBox()
        for m, d in (("base", "base – mais rápido"), ("small", "small – equilibrado (recomendado)"),
                     ("medium", "medium – mais preciso, mais lento"), ("large-v3", "large-v3 – máxima precisão")):
            self.whisper.addItem(d, m)
        self.whisper.setCurrentIndex(max(0, self.whisper.findData(cfg.modelo_whisper)))
        f.addRow("Transcrição (Whisper):", self.whisper)
        self.timeout = QSpinBox(); self.timeout.setRange(5, 120); self.timeout.setValue(cfg.timeout_ia_min)
        self.timeout.setSuffix(" min")
        self.timeout.setButtonSymbols(QSpinBox.NoButtons)   # digita ou usa a rolagem do mouse
        f.addRow("Tempo máximo da IA:", self.timeout)
        self.ffmpeg = QLineEdit(cfg.caminho_ffmpeg); self.ffmpeg.setPlaceholderText("automático")
        f.addRow("Executável do ffmpeg:", self.ffmpeg)
        bb = QDialogButtonBox()
        ok = botao("Salvar", None, "primario"); bb.addButton(ok, QDialogButtonBox.AcceptRole)
        bb.addButton(botao("Cancelar"), QDialogButtonBox.RejectRole)
        bb.accepted.connect(self._ok); bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _escolher_img(self):
        arq, _ = QFileDialog.getOpenFileName(self, "Imagem da assinatura", str(Path.home()),
                                             "Imagens (*.png *.jpg *.jpeg *.gif *.bmp);;Todos (*.*)")
        if not arq:
            return
        try:
            self._definir_img(str(salvar_imagem_assinatura(Path(arq))))
        except Exception as e:
            QMessageBox.warning(self, "Imagem", f"Não foi possível usar esta imagem: {e}")

    def _definir_img(self, caminho: str):
        self.img_assin = caminho
        px = QPixmap(caminho) if caminho and Path(caminho).exists() else QPixmap()
        if px.isNull():
            self.img_assin = ""
            self.prev_assin.clear(); self.prev_assin.setText("  nenhuma imagem")
        else:
            self.prev_assin.setPixmap(px.scaled(230, 48, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.bt_tirar.setEnabled(bool(self.img_assin))

    def _escolher_pasta(self):
        d = QFileDialog.getExistingDirectory(self, "Pasta das respostas", self.pasta.text())
        if d:
            self.pasta.setText(d)

    def _escolher_claude(self):
        arq, _ = QFileDialog.getOpenFileName(self, "Executável do Claude Code", str(Path.home()),
                                             "Executáveis (claude.exe claude.cmd);;Todos (*.*)")
        if arq:
            self.claude.setText(arq)

    def _aplicar(self, cfg: Config):
        cfg.tema = self.tema.currentData()
        cfg.assinatura = self.assinatura.toPlainText().strip()
        cfg.assinatura_imagem = self.img_assin
        cfg.assinatura_imagem_largura = self.larg_assin.value()
        cfg.fonte_email = self.fonte.currentText().strip() or "Aptos"
        cfg.tamanho_fonte_email = self.tam_fonte.value()
        cfg.largura_imagem_email = self.larg_img.value()
        cfg.tom = self.tom.currentData()
        cfg.incluir_telas = self.incluir.isChecked()
        cfg.max_telas_email = self.max_telas.value()
        cfg.pasta_projetos = self.pasta.text().strip()
        cfg.provedor_ia = self.provedor.currentData()
        cfg.caminho_claude = self.claude.text().strip()
        cfg.modelo_claude = self.modelo.text().strip()
        cfg.modelo_whisper = self.whisper.currentData()
        cfg.timeout_ia_min = self.timeout.value()
        cfg.caminho_ffmpeg = self.ffmpeg.text().strip()

    def _testar(self):
        tmp = Config(**vars(self.cfg))
        self._aplicar(tmp)
        try:
            v = criar_provedor(tmp).verificar()
            QMessageBox.information(self, "Claude", f"Claude Code encontrado: {v}\n{tmp.claude()}")
        except ErroIA as e:
            mostrar_erro_claude(self, str(e))

    def _ok(self):
        self._aplicar(self.cfg)
        self.cfg.salvar()
        limpar_imagens_assinatura(self.cfg.assinatura_imagem)
        self.accept()


# ====================================================================== janela
class Janela(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = Config.carregar()
        self.setWindowTitle(f"Gerador de Respostas de E-mail TID {__version__}")
        if marca.icone().exists():
            self.setWindowIcon(QIcon(str(marca.icone())))
        self.resize(1240, 800)
        self.projeto: Projeto | None = None
        self.thread: QThread | None = None
        self.trab: Trabalhador | None = None
        tema.T.update(tema.TEMAS.get(self.cfg.tema, tema.TEMAS["claro"]))

        raiz = QWidget(); raiz.setObjectName("fundo")
        rv = QVBoxLayout(raiz); rv.setContentsMargins(0, 0, 0, 0); rv.setSpacing(0)

        # ---- barra superior
        topo = QFrame(); topo.setObjectName("topo"); topo.setFixedHeight(64)
        th = QHBoxLayout(topo); th.setContentsMargins(20, 0, 14, 0); th.setSpacing(14)
        self.logo = QLabel(); th.addWidget(self.logo)
        div = QFrame(); div.setObjectName("divisor"); div.setFixedHeight(26); th.addWidget(div)
        th.addWidget(rotulo("Gerador de Respostas de E-mail", "nome_app"))
        th.addStretch()
        self.bt_tema = botao("", None, "icone"); self.bt_tema.clicked.connect(self._alternar_tema)
        th.addWidget(self.bt_tema)
        bcfg = botao("", "ajustes", "icone", 18); bcfg.setToolTip("Configurações"); bcfg.clicked.connect(self._config)
        th.addWidget(bcfg)
        rv.addWidget(topo)

        corpo = QHBoxLayout(); corpo.setContentsMargins(0, 0, 0, 0); corpo.setSpacing(0)
        # ---- lateral
        lat = QFrame(); lat.setObjectName("lateral"); lat.setFixedWidth(300)
        lv = QVBoxLayout(lat); lv.setContentsMargins(16, 18, 16, 16); lv.setSpacing(12)
        bn = botao("Nova resposta", "mais", "primario", 16); bn.clicked.connect(self._novo)
        lv.addWidget(bn)
        self.busca = QLineEdit(); self.busca.setObjectName("busca"); self.busca.setPlaceholderText("Buscar resposta…")
        self.busca.setClearButtonEnabled(True)
        self._acao_busca = self.busca.addAction(QIcon(), QLineEdit.LeadingPosition)
        self.busca.textChanged.connect(self._filtrar)
        lv.addWidget(self.busca)
        lv.addSpacing(4)
        lv.addWidget(rotulo("RESPOSTAS", "rotulo_secao"))
        self.lista = QListWidget(); self.lista.setObjectName("servicos")
        self.lista.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.lista.itemClicked.connect(self._selecionar)
        self.lista.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lista.customContextMenuRequested.connect(self._menu_lista)
        lv.addWidget(self.lista, 1)
        lv.addWidget(rotulo(f"v{__version__}", "fraco"))
        corpo.addWidget(lat)

        # ---- páginas
        self.paginas = QStackedWidget()
        self.p_vazia = PaginaVazia(); self.p_vazia.novo.connect(self._novo)
        self.p_novo = PaginaNovo(self.cfg); self.p_novo.criar.connect(self._criar)
        self.p_proj = PaginaProjeto()
        self.p_proj.continuar.connect(self._executar)
        self.p_proj.pausar.connect(self._pausar)
        self.p_proj.refazer.connect(self._refazer)
        self.p_proj.abrir_pasta.connect(lambda: self.projeto and abrir_arquivo(self.projeto.pasta))
        self.p_proj.excluir.connect(lambda: self._excluir())
        self.p_perg = PaginaPerguntas(); self.p_perg.salvar.connect(self._respostas)
        self.p_perg.excluir.connect(lambda: self._excluir())
        self.p_res = PaginaResultado(); self.p_res.refazer.connect(self._refazer)
        self.p_res.aviso.connect(lambda m: self.toast.mostrar(m))
        self.p_res.abrir_eml.connect(self._abrir_eml)
        self.p_res.abrir_pasta.connect(lambda: abrir_arquivo(self.projeto.pasta / "saida"))
        self.p_res.ajustar.connect(self._ajustar)
        self.p_res.desfazer.connect(self._desfazer)
        self.p_res.assunto_mudou.connect(self._assunto)
        self.p_res.configurar.connect(self._config)
        self.p_res.excluir.connect(lambda: self._excluir())
        for p in (self.p_vazia, self.p_novo, self.p_proj, self.p_perg, self.p_res):
            self.paginas.addWidget(p)
        corpo.addWidget(self.paginas, 1)
        rv.addLayout(corpo, 1)
        self.setCentralWidget(raiz)
        self.toast = Toast(raiz)

        self.aplicar_tema(self.cfg.tema)
        self._carregar_lista()
        self.paginas.setCurrentWidget(self.p_vazia)

    # ---------------------------------------------------------- tema
    def aplicar_tema(self, nome: str):
        tema.T.clear(); tema.T.update(tema.TEMAS.get(nome, tema.TEMAS["claro"]))
        app = QApplication.instance()
        app.setPalette(tema.paleta_qt(tema.T))
        app.setStyleSheet(tema.qss(tema.T))
        escuro = nome == "escuro"
        if marca.logo(escuro).exists():
            self.logo.setPixmap(QPixmap(str(marca.logo(escuro))).scaledToHeight(34, Qt.SmoothTransformation))
        self.bt_tema.setToolTip("Usar tema claro" if escuro else "Usar tema escuro")
        self.bt_tema.setIcon(tema.icone("sol" if escuro else "lua", tema.T["texto"], 18))
        self.bt_tema.setIconSize(QSize(18, 18))
        self._acao_busca.setIcon(tema.icone("busca", tema.T["fraco"], 16))
        ICONES.atualizar()
        self.update()

    def _alternar_tema(self):
        self.cfg.tema = "claro" if self.cfg.tema == "escuro" else "escuro"
        self.cfg.salvar()
        self.aplicar_tema(self.cfg.tema)

    # ---------------------------------------------------------- lista
    def _carregar_lista(self, selecionar: Path | None = None):
        self.lista.clear()
        for p in Projeto.listar(self.cfg.pasta_projetos):
            it = QListWidgetItem()
            it.setData(Qt.UserRole, str(p.pasta))
            w = ItemServico(p)
            it.setSizeHint(QSize(260, w.sizeHint().height()))
            self.lista.addItem(it)
            self.lista.setItemWidget(it, w)
            if selecionar and Path(selecionar) == p.pasta:
                self.lista.setCurrentItem(it)
        self._filtrar(self.busca.text())

    def _filtrar(self, texto: str):
        t = texto.strip().lower()
        for i in range(self.lista.count()):
            it = self.lista.item(i)
            it.setHidden(bool(t) and t not in self.lista.itemWidget(it).nome.lower())

    def _selecionar(self, it: QListWidgetItem):
        if self._rodando():
            QMessageBox.information(self, "Em andamento", "Aguarde ou pause a resposta atual antes de abrir outra.")
            return
        self.projeto = Projeto.abrir(it.data(Qt.UserRole))
        self._mostrar_projeto()

    def _mostrar_projeto(self):
        p = self.projeto
        prox = p.proxima_etapa()
        if prox is None:
            self.p_res.mostrar(p, mensagem.Formato.de_config(self.cfg)); self.paginas.setCurrentWidget(self.p_res)
        elif prox == "respondido":
            an = p.ler_json("ia/email_inicial.json")
            self.p_perg.mostrar(an["perguntas"], p.dados.get("respostas", {})); self.paginas.setCurrentWidget(self.p_perg)
        else:
            self.p_proj.mostrar(p, self._rodando()); self.paginas.setCurrentWidget(self.p_proj)

    def _menu_lista(self, pos):
        it = self.lista.itemAt(pos)
        if not it:
            return
        pasta = Path(it.data(Qt.UserRole))
        m = QMenu(self)
        a_abrir = m.addAction(tema.icone("pasta", tema.T["texto"], 16), "Abrir pasta")
        m.addSeparator()
        a_excluir = m.addAction(tema.icone("lixeira", tema.T["erro"], 16), "Excluir resposta")
        esc = m.exec(self.lista.viewport().mapToGlobal(pos))
        if esc is a_abrir:
            abrir_arquivo(pasta)
        elif esc is a_excluir:
            self._excluir(pasta)

    def _excluir(self, pasta: Path | None = None):
        pasta = Path(pasta) if pasta else (self.projeto.pasta if self.projeto else None)
        if pasta is None:
            return
        if self._rodando() and self.projeto and self.projeto.pasta == pasta:
            QMessageBox.information(self, "Em andamento", "Pause a resposta antes de excluí-la.")
            return
        try:
            alvo = Projeto.abrir(pasta)
        except (OSError, ValueError):
            self._carregar_lista()
            return
        caixa = QMessageBox(self)
        caixa.setIcon(QMessageBox.Warning)
        caixa.setWindowTitle("Excluir resposta")
        caixa.setText(f"Excluir a resposta \"{alvo.nome}\"?")
        caixa.setInformativeText("A pasta da resposta (vídeo, telas e e-mail) será enviada para a "
                                 "Lixeira do Windows. Dá para recuperá-la de lá, se precisar.")
        bt_sim = caixa.addButton("Excluir", QMessageBox.DestructiveRole)
        bt_sim.setObjectName("perigo")
        bt_sim.style().unpolish(bt_sim); bt_sim.style().polish(bt_sim)
        caixa.addButton("Cancelar", QMessageBox.RejectRole)
        caixa.exec()
        if caixa.clickedButton() is not bt_sim:
            return
        try:
            alvo.excluir()
            aviso = "Resposta enviada para a Lixeira"
        except Exception as e:
            if QMessageBox.question(
                    self, "Excluir definitivamente?",
                    f"Não foi possível enviar para a Lixeira ({e}).\n\n"
                    "Excluir a pasta definitivamente? Esta ação não pode ser desfeita.") != QMessageBox.Yes:
                return
            try:
                alvo.excluir(definitivo=True)
                aviso = "Resposta excluída"
            except OSError as e2:
                QMessageBox.critical(self, "Erro", f"Não foi possível excluir: {e2}")
                return
        if self.projeto and self.projeto.pasta == pasta:
            self.projeto = None
            self.paginas.setCurrentWidget(self.p_vazia)
        self._carregar_lista(self.projeto.pasta if self.projeto else None)
        self.toast.mostrar(aviso)

    # ---------------------------------------------------------- ações
    def _novo(self):
        if self._rodando():
            QMessageBox.information(self, "Em andamento", "Aguarde ou pause a resposta atual antes de iniciar outra.")
            return
        self.lista.clearSelection(); self.p_novo.limpar(); self.paginas.setCurrentWidget(self.p_novo)

    def _criar(self, origem, nome, tipo="arquivo", extras: dict | None = None):
        extras = dict(extras or {})
        cliente = extras.pop("cliente", "")
        try:
            if tipo == "link":
                self.projeto = Projeto.criar_de_link(self.cfg.pasta_projetos, nome, origem, cliente, **extras)
            else:
                self.projeto = Projeto.criar(self.cfg.pasta_projetos, nome, origem, cliente, **extras)
        except OSError as e:
            QMessageBox.critical(self, "Erro", f"Não foi possível criar o projeto: {e}")
            return
        self._carregar_lista(self.projeto.pasta)
        self._executar()

    def _executar(self):
        if self._rodando() or not self.projeto:
            return
        self.thread = QThread()
        self.trab = Trabalhador(self.projeto, self.cfg)
        self.trab.moveToThread(self.thread)
        self.thread.started.connect(self.trab.rodar)
        # Atenção: só métodos de objetos da interface aqui. Uma lambda ligada a um sinal da thread
        # de processamento roda NA thread de processamento, e mexer na tela fora da thread principal
        # derruba o programa de forma aleatória.
        self.trab.aviso.connect(self._ao_aviso)
        self.trab.terminou.connect(self._fim)
        self.p_proj.mostrar(self.projeto, True)
        self.p_proj.progresso("Iniciando…", -1)
        self.paginas.setCurrentWidget(self.p_proj)
        self.thread.start()

    def _ao_aviso(self, msg: str, frac: float):
        """Progresso vindo da thread de processamento (entregue na thread da interface)."""
        if self.projeto is not None:
            self.p_proj.mostrar(self.projeto, True)
        self.p_proj.progresso(msg, frac)

    def _ao_aviso_ajuste(self, msg: str, frac: float):
        self.p_res.progresso(msg, frac)

    def _pausar(self):
        if self.trab:
            self.p_proj.progresso("Pausando… a etapa em andamento será descartada.", -1)
            self.trab.pipe.cancelar()

    def _fim(self, status: str, msg: str):
        self.thread.quit(); self.thread.wait()
        self.thread = None; self.trab = None
        self.projeto = Projeto.abrir(self.projeto.pasta)
        self._carregar_lista(self.projeto.pasta)
        self._mostrar_projeto()
        if status == "claude":
            mostrar_erro_claude(self, msg)
        elif status == "erro":
            QMessageBox.warning(self, "Erro", f"{msg}\n\nO progresso até aqui foi salvo.")
        elif status == "ok":
            self.toast.mostrar(msg)

    def _respostas(self, resp: dict, finalizar: bool):
        Pipeline(self.projeto, self.cfg).salvar_respostas(resp, finalizar)
        self._carregar_lista(self.projeto.pasta)
        if finalizar:
            self._executar()
        else:
            self.toast.mostrar("Respostas salvas — continue quando quiser")

    def _refazer(self, etapa: str):
        if not self.projeto:
            return
        rot = dict(ETAPAS)[etapa]
        if QMessageBox.question(self, "Refazer", f"Refazer a partir de \"{rot}\"? "
                                "As etapas seguintes serão geradas novamente.") != QMessageBox.Yes:
            return
        self.projeto.reabrir_a_partir(etapa)
        self._carregar_lista(self.projeto.pasta)
        if etapa == "respondido":
            self._mostrar_projeto()
        else:
            self._executar()

    # ---------------------------------------------------------- e-mail pronto
    def _abrir_eml(self):
        if self.projeto and self.projeto.dados.get("documento"):
            arq = self.projeto.pasta / self.projeto.dados["documento"]
            if arq.exists():
                abrir_arquivo(arq)
            else:
                QMessageBox.warning(self, "E-mail", "O arquivo do e-mail não foi encontrado. Use \"Montar de novo\".")

    def _ajustar(self, pedido: str):
        if self._rodando() or not self.projeto:
            return
        self.thread = QThread()
        self.trab = Trabalhador(self.projeto, self.cfg, ajuste=pedido)
        self.trab.moveToThread(self.thread)
        self.thread.started.connect(self.trab.rodar)
        self.trab.aviso.connect(self._ao_aviso_ajuste)      # método da janela: roda na thread da interface
        self.trab.terminou.connect(self._fim_ajuste)
        self.p_res.ocupado(True, f"Ajustando: \"{pedido}\"…")
        self.thread.start()

    def _fim_ajuste(self, status: str, msg: str):
        self.thread.quit(); self.thread.wait()
        self.thread = None; self.trab = None
        self.projeto = Projeto.abrir(self.projeto.pasta)
        self._carregar_lista(self.projeto.pasta)
        self.p_res.mostrar(self.projeto, mensagem.Formato.de_config(self.cfg))
        if status == "claude":
            mostrar_erro_claude(self, msg)
        elif status in ("erro", "parado"):
            QMessageBox.warning(self, "Ajuste", f"Não foi possível ajustar o e-mail.\n\n{msg}\n\nO e-mail anterior foi mantido.")
        else:
            self.toast.mostrar(msg)

    def _desfazer(self):
        if self._rodando() or not self.projeto:
            return
        if Pipeline(self.projeto, self.cfg).desfazer_ajuste():
            self.toast.mostrar("Ajuste desfeito")
        self.projeto = Projeto.abrir(self.projeto.pasta)
        self.p_res.mostrar(self.projeto, mensagem.Formato.de_config(self.cfg))

    def _assunto(self, assunto: str):
        if self.projeto and not self._rodando():
            Pipeline(self.projeto, self.cfg).atualizar_assunto(assunto)
            self.projeto = Projeto.abrir(self.projeto.pasta)
            self.p_res.mostrar(self.projeto, mensagem.Formato.de_config(self.cfg))

    def _config(self):
        visual = lambda c: (c.assinatura, c.assinatura_imagem, c.assinatura_imagem_largura, c.fonte_email,
                            c.tamanho_fonte_email, c.largura_imagem_email)
        antes = visual(self.cfg)
        if DialogoConfig(self.cfg, self).exec():
            self.aplicar_tema(self.cfg.tema)
            self._carregar_lista()
            if self.projeto and not self._rodando() and self.projeto.proxima_etapa() is None:
                if antes != visual(self.cfg):      # assinatura e formatação entram direto no e-mail aberto
                    try:
                        Pipeline(self.projeto, self.cfg).gerar_documento()
                    except Exception:
                        pass
                self.projeto = Projeto.abrir(self.projeto.pasta)
                self.p_res.mostrar(self.projeto, mensagem.Formato.de_config(self.cfg))

    def _rodando(self) -> bool:
        return self.thread is not None

    def closeEvent(self, ev):
        if self._rodando():
            if QMessageBox.question(self, "Sair", "Há uma etapa em andamento. Pausar e sair? "
                                    "O que já foi concluído fica salvo.") != QMessageBox.Yes:
                ev.ignore(); return
            self.trab.pipe.cancelar()
            self.thread.quit(); self.thread.wait(15000)
        ev.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")          # aparência igual em qualquer Windows, base para o tema
    w = Janela(); w.show()
    sys.exit(app.exec())
