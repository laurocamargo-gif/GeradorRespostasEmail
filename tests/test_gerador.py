"""Testes sem IA real e sem modelo Whisper: usam um vídeo sintético e um e-mail de exemplo."""
import email
import json
import shutil
import subprocess
from email import policy
from pathlib import Path

import pytest

from gerador import mensagem, pipeline, video
from gerador.config import Config
from gerador.ia import esquema, prompts
from gerador.ia.base import ProvedorIA
from gerador.pipeline import Interrompido, Pipeline
from gerador.projeto import Projeto

FIX = Path(__file__).parent / "fixture_email"
FFMPEG = shutil.which("ffmpeg")
precisa_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg não instalado")
ASSINATURA = "Lauro Camargo\nSuporte | TID Software\n(11) 0000-0000"
FMT = mensagem.Formato(assinatura=ASSINATURA)


@pytest.fixture
def img_assinatura(tmp_path) -> Path:
    from PIL import Image
    arq = tmp_path / "assin.png"
    Image.new("RGBA", (900, 200), (166, 36, 29, 255)).save(arq)
    return arq


def carregar(nome):
    return json.loads((FIX / "ia" / nome).read_text(encoding="utf-8"))


@pytest.fixture
def video_sintetico(tmp_path) -> Path:
    """6 s de vídeo: 2 s cinza, 2 s com um 'menu' pequeno aberto, 2 s com outra tela."""
    v = tmp_path / "teste.mp4"
    subprocess.run([
        FFMPEG, "-y", "-f", "lavfi", "-i", "color=c=gray:s=640x360:d=6",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
        "-vf", "drawbox=x=50:y=40:w=60:h=40:color=white:t=fill:enable='between(t,2,4)',"
               "drawbox=x=0:y=0:w=640:h=360:color=navy:t=fill:enable='gte(t,4)'",
        "-shortest", "-pix_fmt", "yuv420p", str(v)], check=True, capture_output=True)
    return v


def test_projeto_salva_e_retoma(tmp_path, video_sintetico):
    p = Projeto.criar(str(tmp_path / "proj"), "Teste: resposta/1", str(video_sintetico), "Fulano",
                      mensagem_cliente="Como faço?", para="a@b.com", incluir_telas=False)
    assert p.proxima_etapa() == "transcrito"
    p.concluir("transcrito")
    p.concluir("telas")
    p2 = Projeto.abrir(p.pasta)                      # reabrir do disco
    assert p2.proxima_etapa() == "analisado"
    assert p2.cliente == "Fulano" and p2.dados["mensagem_cliente"] == "Como faço?"
    assert p2.dados["para"] == "a@b.com" and p2.dados["incluir_telas"] is False
    p2.reabrir_a_partir("telas")
    assert Projeto.abrir(p.pasta).dados["concluidas"] == ["importado", "transcrito"]
    assert [x.nome for x in Projeto.listar(str(tmp_path / "proj"))] == ["Teste: resposta/1"]


@precisa_ffmpeg
def test_selecao_de_telas_detecta_menu_pequeno(video_sintetico):
    t = video.selecionar_momentos(FFMPEG, video_sintetico)
    assert any(2.0 <= x <= 3.0 for x in t), t        # menu pequeno
    assert any(4.0 <= x <= 5.0 for x in t), t        # troca de tela


def test_fixture_segue_o_esquema():
    def checar(valor, sch):
        tipos = sch.get("type")
        if "anyOf" in sch:
            assert any(_ok(valor, s) for s in sch["anyOf"])
            return
        if valor is None:
            assert tipos and "null" in (tipos if isinstance(tipos, list) else [tipos])
            return
        if isinstance(valor, dict):
            assert set(valor) == set(sch["required"]), set(valor) ^ set(sch["required"])
            for k, v in valor.items():
                checar(v, sch["properties"][k])
        elif isinstance(valor, list):
            for v in valor:
                checar(v, sch["items"])

    def _ok(v, s):
        try:
            checar(v, s); return True
        except AssertionError:
            return False

    for nome in ("email_inicial.json", "email_final.json"):
        checar(carregar(nome), esquema.EMAIL)


def test_email_html_texto_e_eml(tmp_path):
    em = carregar("email_final.json")
    arqs = mensagem.gerar(em, FIX / "telas", tmp_path / "figuras", FMT, tmp_path / "saida", "cli@x.com")
    # figuras: uma por passo com figura, nomeadas pelo passo, na resolução original do recorte
    com_fig = [i for i, p in enumerate(em["passos"]) if p["figura"]]
    assert [f.name for f in arqs["figuras"]] == [f"passo_{i + 1:02d}.png" for i in com_fig]
    from PIL import Image
    for i, f in zip(com_fig, arqs["figuras"]):
        x1, _, x2, _ = em["passos"][i]["figura"]["recorte"]
        assert Image.open(f).width >= (x2 - x1)                 # não foi reduzida

    prev = arqs["html"].read_text(encoding="utf-8")
    assert "Olá, Maria," in prev and "<b>Valor Frete</b>" in prev        # "termos" viram negrito
    assert "../figuras/passo_01.png" in prev and "Figura 4:" in prev and "Figura 5" not in prev
    assert "Lauro Camargo" in prev and "Atenciosamente," in prev and "Importante" in prev
    assert "max-width:640px" not in prev and "padding:24px" not in prev    # largura = a da janela do Outlook
    assert "'Aptos', Calibri" in prev

    txt = arqs["texto"].read_text(encoding="utf-8")
    assert txt.startswith(f"Assunto: {em['assunto']}")
    assert "1. No menu principal" in txt and "5. Clique em" in txt and txt.rstrip().endswith("(11) 0000-0000")

    assert arqs["eml"].name == "Expedição Valor Frete obrigatório no Romaneio de Entrega.eml"
    msg = email.message_from_bytes(arqs["eml"].read_bytes(), policy=policy.default)
    assert msg["Subject"] == em["assunto"] and msg["X-Unsent"] == "1" and msg["To"] == "cli@x.com"
    corpo = msg.get_body(("html",)).get_content()
    imagens = [p for p in msg.walk() if p.get_content_type() == "image/png"]
    assert len(imagens) == len(com_fig)
    for img in imagens:                                # cada imagem embutida é referenciada no HTML
        assert "cid:" + img["Content-ID"].strip("<>") in corpo
    assert "Atenciosamente," in msg.get_body(("plain",)).get_content()


def test_email_sem_assinatura_e_sem_figuras(tmp_path):
    em = carregar("email_final.json")
    for p in em["passos"]:
        p["figura"] = None
    arqs = mensagem.gerar(em, FIX / "telas", tmp_path / "fig", mensagem.Formato(), tmp_path / "saida")
    assert arqs["figuras"] == []
    msg = email.message_from_bytes(arqs["eml"].read_bytes(), policy=policy.default)
    assert not [p for p in msg.walk() if p.get_content_type().startswith("image/")]
    assert "<img" not in arqs["html"].read_text(encoding="utf-8")


def test_texto_do_cliente_e_escapado(tmp_path):
    em = carregar("email_final.json")
    em["introducao"] = "Sobre <script>alert(1)</script> & cia"
    corpo = mensagem.gerar_html(em, mensagem.Formato(), {}, lambda n, a: "")
    assert "<script>" not in corpo and "&lt;script&gt;" in corpo and "&amp; cia" in corpo


def test_copia_leva_as_imagens_embutidas(tmp_path, img_assinatura):
    em = carregar("email_final.json")
    fmt = mensagem.Formato(assinatura=ASSINATURA, assinatura_imagem=img_assinatura)
    mensagem.gerar(em, FIX / "telas", tmp_path / "figuras", fmt, tmp_path / "saida")
    n = sum(1 for p in em["passos"] if p["figura"])
    html = mensagem.html_para_copiar(em, fmt, tmp_path / "figuras")
    assert html.count('src="data:image/png;base64,') == n + 1 and "file:" not in html
    # imagens fora de tabelas e encolhíveis: o editor do novo Outlook as ajusta à área de escrita
    import re
    sem_quadros = re.sub(r"<table.*?</table>", "", html, flags=re.S)
    assert sem_quadros.count("<img") == n + 1 and "max-width:100%;height:auto" in html
    assert "<td" not in re.sub(r"<table.*?(Caminho no sistema|Importante).*?</table>", "", html, flags=re.S)
    previa = mensagem.html_para_previa(em, fmt, tmp_path / "figuras")
    assert previa.count("file:///") == n + 1


def test_assinatura_com_imagem_no_eml(tmp_path, img_assinatura):
    em = carregar("email_final.json")
    fmt = mensagem.Formato(assinatura="", assinatura_imagem=img_assinatura, assinatura_imagem_largura=300)
    arqs = mensagem.gerar(em, FIX / "telas", tmp_path / "fig", fmt, tmp_path / "saida")
    msg = email.message_from_bytes(arqs["eml"].read_bytes(), policy=policy.default)
    corpo = msg.get_body(("html",)).get_content()
    assert 'alt="Assinatura"' in corpo and 'width="300" height="67"' in corpo
    imgs = [p for p in msg.walk() if p.get_content_type() == "image/png"]
    assert len(imgs) == len(arqs["figuras"]) + 1


def test_tamanho_exibido_respeita_largura_maxima(tmp_path):
    from PIL import Image
    grande, pequena = tmp_path / "g.png", tmp_path / "p.png"
    Image.new("RGB", (1600, 900)).save(grande); Image.new("RGB", (500, 300)).save(pequena)
    fmt = mensagem.Formato(largura_imagem=800)
    assert fmt.tamanho_figura(grande) == (800, 450)
    assert fmt.tamanho_figura(pequena) == (500, 300)          # nunca amplia


def test_figura_ignora_coordenadas_invalidas(tmp_path):
    tela = next((FIX / "telas").glob("*.png"))
    fig = {"tela": tela.name, "legenda": "x", "recorte": [5000, 5000, 6000, 6000], "destaques": [[-10, -10, 3, 3]]}
    out = mensagem.montar_figura(tela, fig, tmp_path / "f.png")
    assert out.exists()


def test_prompts():
    telas = json.loads((FIX / "video.json").read_text(encoding="utf-8"))["telas"]
    p = prompts.email_inicial("Valor frete", "Maria", "Como informo o frete?", "[0:01] fala", telas, "formal", True, 3)
    assert "Como informo o frete?" in p and "Maria" in p and "no máximo 3 figuras" in p and "Prezada" in p
    p = prompts.email_inicial("Valor frete", "", "", "[0:01] fala", telas, "cordial", False, 3)
    assert "SEM imagens" in p and "não enviou mensagem" in p
    assert "deixe mais curto" in prompts.ajuste(carregar("email_final.json"), "deixe mais curto")


class IAFalsa(ProvedorIA):
    nome = "falsa"

    def __init__(self):
        self.chamadas = []

    def verificar(self):
        return "ok"

    def gerar_json(self, prompt, esquema, pasta_trabalho, log):
        self.chamadas.append(prompt)
        if len(self.chamadas) == 1:
            return carregar("email_inicial.json")
        em = carregar("email_final.json")
        if "Pedido de ajuste" in prompt:
            em["introducao"] = "Versão curta."
        return em


def _rodar_ate_o_fim(tmp_path, video_sintetico, monkeypatch, **extras):
    ia = IAFalsa()
    monkeypatch.setattr(pipeline, "criar_provedor", lambda cfg: ia)
    monkeypatch.setattr(pipeline.transcricao, "transcrever",
                        lambda *a, **k: [{"inicio": 0.0, "fim": 5.0, "texto": "teste de fala"}])
    cfg = Config(pasta_projetos=str(tmp_path / "proj"), caminho_ffmpeg=FFMPEG, assinatura=ASSINATURA)
    p = Projeto.criar(cfg.pasta_projetos, "Romaneio", str(video_sintetico), "Maria", **extras)
    return ia, cfg, p


@precisa_ffmpeg
def test_pipeline_completo_com_pausa_nas_perguntas_e_ajuste(tmp_path, video_sintetico, monkeypatch):
    ia, cfg, p = _rodar_ate_o_fim(tmp_path, video_sintetico, monkeypatch,
                                  mensagem_cliente="Preciso tornar o frete obrigatório")
    with pytest.raises(Interrompido):
        Pipeline(p, cfg).executar()
    p = Projeto.abrir(p.pasta)
    assert p.proxima_etapa() == "respondido"
    assert list((p.pasta / "telas").glob("*.png")) and (p.pasta / "transcricao.json").exists()
    assert "Preciso tornar o frete obrigatório" in ia.chamadas[0]

    Pipeline(p, cfg).salvar_respostas({"P01": "Não vale"}, finalizar=False)   # salvar e continuar depois
    p = Projeto.abrir(p.pasta)
    assert p.proxima_etapa() == "respondido" and p.dados["respostas"] == {"P01": "Não vale"}

    Pipeline(p, cfg).salvar_respostas({"P01": "Não vale"}, finalizar=True)
    Pipeline(p, cfg).executar()
    p = Projeto.abrir(p.pasta)
    assert p.proxima_etapa() is None
    eml = p.pasta / p.dados["documento"]
    assert eml.suffix == ".eml" and eml.exists()
    assert "Lauro Camargo" in (p.pasta / "saida" / "email.txt").read_text(encoding="utf-8")
    assert "Não vale" in ia.chamadas[1]                   # resposta chegou à IA

    # as telas do fixture não existem no vídeo sintético: o e-mail sai sem imagens, sem erro
    pipe = Pipeline(p, cfg)
    pipe.ajustar("deixe mais curto")
    assert "Pedido de ajuste: deixe mais curto" in ia.chamadas[2]
    p = Projeto.abrir(p.pasta)
    assert p.ler_json("ia/email_final.json")["introducao"] == "Versão curta."
    assert "Versão curta." in (p.pasta / "saida" / "email.txt").read_text(encoding="utf-8")
    assert Pipeline(p, cfg).desfazer_ajuste()
    p = Projeto.abrir(p.pasta)
    assert p.ler_json("ia/email_final.json")["introducao"] != "Versão curta." and p.dados["ajustes"] == []

    Pipeline(p, cfg).atualizar_assunto("Novo assunto")
    p = Projeto.abrir(p.pasta)
    assert (p.pasta / "saida" / "Novo assunto.eml").exists()
    assert len(list((p.pasta / "saida").glob("*.eml"))) == 1


@precisa_ffmpeg
def test_sem_telas_remove_figuras(tmp_path, video_sintetico, monkeypatch):
    ia, cfg, p = _rodar_ate_o_fim(tmp_path, video_sintetico, monkeypatch, incluir_telas=False)
    with pytest.raises(Interrompido):
        Pipeline(p, cfg).executar()
    assert "SEM imagens" in ia.chamadas[0]
    assert all(x["figura"] is None for x in Projeto.abrir(p.pasta).ler_json("ia/email_inicial.json")["passos"])


def test_localiza_claude_fora_do_path(tmp_path, monkeypatch):
    from gerador import config
    monkeypatch.setattr(config.shutil, "which", lambda nome: None)
    monkeypatch.setattr(config.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData" / "Roaming"))
    assert config.localizar_claude() is None
    exe = tmp_path / ".local" / "bin" / "claude.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert config.localizar_claude() == str(exe)


def test_excluir_resposta(tmp_path, video_sintetico, monkeypatch):
    enviados = []
    import send2trash
    monkeypatch.setattr(send2trash, "send2trash", lambda caminho: enviados.append(caminho))
    base = str(tmp_path / "proj")
    p = Projeto.criar(base, "Apagar", str(video_sintetico))
    p.excluir()                                       # padrão: vai para a Lixeira
    assert enviados == [str(p.pasta)]
    p.excluir(definitivo=True)
    assert not p.pasta.exists() and Projeto.listar(base) == []


# ---------------------------------------------------------------- vídeo por link
@pytest.fixture
def servidor_video(tmp_path, video_sintetico):
    """Servidor HTTP local com o vídeo direto e uma página HTML que exibe o vídeo."""
    import functools
    import http.server
    import threading
    raiz = tmp_path / "www"
    raiz.mkdir()
    shutil.copy(video_sintetico, raiz / "demo.mp4")
    (raiz / "pagina.html").write_text(
        '<html><head><title>Demonstração do serviço</title></head><body>'
        '<video controls><source src="demo.mp4" type="video/mp4"></video></body></html>', encoding="utf-8")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(raiz))
    handler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(autouse=True)
def _sem_proxy_para_localhost(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")


def test_link_valido():
    from gerador.download import link_valido
    assert link_valido("https://ferramenta.tid.com.br/v/abc123")
    assert not link_valido("ferramenta.tid.com.br/v/abc")
    assert not link_valido("C:\\videos\\a.mp4")


@precisa_ffmpeg
@pytest.mark.parametrize("caminho", ["demo.mp4", "pagina.html"])
def test_baixar_link_direto_e_pagina(tmp_path, servidor_video, caminho):
    from gerador import download
    url = f"{servidor_video}/{caminho}"
    info = download.informacoes(url, FFMPEG)
    assert info["duracao"] is None or 5 <= info["duracao"] <= 7
    arq = download.baixar(url, tmp_path / "baixado", FFMPEG)
    assert arq.exists() and arq.stat().st_size > 1000
    assert video.duracao(FFMPEG, arq) == pytest.approx(6, abs=0.5)


def test_link_sem_video_da_erro_amigavel(servidor_video):
    from gerador import download
    with pytest.raises(download.ErroDownload, match="404|Não encontrei um vídeo|Não foi possível"):
        download.informacoes(f"{servidor_video}/nao-existe.html")


@precisa_ffmpeg
def test_pipeline_a_partir_de_link(tmp_path, servidor_video, monkeypatch):
    ia = IAFalsa()
    monkeypatch.setattr(pipeline, "criar_provedor", lambda cfg: ia)
    monkeypatch.setattr(pipeline.transcricao, "transcrever",
                        lambda *a, **k: [{"inicio": 0.0, "fim": 5.0, "texto": "teste"}])
    cfg = Config(pasta_projetos=str(tmp_path / "proj"), caminho_ffmpeg=FFMPEG)
    p = Projeto.criar_de_link(cfg.pasta_projetos, "Via link", f"{servidor_video}/pagina.html", "Ana")
    assert p.proxima_etapa() == "importado"
    with pytest.raises(Interrompido):              # para nas perguntas
        Pipeline(p, cfg).executar()
    p = Projeto.abrir(p.pasta)
    assert p.concluida("importado") and p.video.exists()
    assert p.origem_url.endswith("pagina.html")


def test_titulo_da_pagina_sem_sufixo(servidor_video):
    from gerador import download
    assert download.informacoes(f"{servidor_video}/pagina.html")["titulo"] == "Demonstração do serviço"


def test_link_404_explica(servidor_video):
    from gerador import download
    with pytest.raises(download.ErroDownload, match="404"):
        download.informacoes(f"{servidor_video}/nao-existe.html")


# ---------------------------------------------------------------- Outlook / área de transferência
def test_eml_no_padrao_do_outlook(tmp_path):
    """Linhas em CRLF e corpo em base64: sem isso o Outlook mostra "=" no meio das palavras e
    não acha as imagens (cid partido pelo quoted-printable)."""
    em = carregar("email_final.json")
    arqs = mensagem.gerar(em, FIX / "telas", tmp_path / "fig", FMT, tmp_path / "saida")
    bruto = arqs["eml"].read_bytes()
    assert b"\r\n" in bruto and bruto.count(b"\n") == bruto.count(b"\r\n")      # só CRLF
    assert b"quoted-printable" not in bruto.lower()
    msg = email.message_from_bytes(bruto, policy=policy.default)
    corpo = msg.get_body(("html",)).get_content()
    assert "preenchimento do Valor Frete" in corpo and "=\r\n" not in corpo and "=\n" not in corpo
    ids = {p["Content-ID"].strip("<>") for p in msg.walk() if p.get_content_type() == "image/png"}
    assert ids and all(f"cid:{i}" in corpo for i in ids)
    assert all(p.get_filename() is None for p in msg.walk() if p.get_content_type() == "image/png")


def test_cf_html_posicoes_corretas():
    from gerador.area_transferencia import montar_cf_html
    frag = '<p>Olá, <b>Expedição</b></p><img src="data:image/png;base64,AAAA">'
    dados = montar_cf_html(frag)
    cab = dict(l.split(":", 1) for l in dados.split(b"\r\n<html>")[0].decode("ascii").split("\r\n") if ":" in l)
    ini_h, fim_h = int(cab["StartHTML"]), int(cab["EndHTML"])
    ini_f, fim_f = int(cab["StartFragment"]), int(cab["EndFragment"])
    assert dados[ini_h:].startswith(b"<html>") and fim_h == len(dados) and dados[:fim_h].endswith(b"</html>")
    assert dados[ini_f:fim_f].decode("utf-8") == frag
    assert dados[ini_f - len(b"<!--StartFragment-->"):ini_f] == b"<!--StartFragment-->"


@pytest.mark.skipif(not __import__("sys").platform == "win32", reason="só no Windows")
def test_area_transferencia_windows_grava_html_e_texto():
    import ctypes
    from ctypes import wintypes
    from gerador import area_transferencia
    html = '<p>Olá, <b>Maria</b></p><img src="data:image/png;base64,iVBORw0KGgo=">'
    try:
        area_transferencia.copiar(html, "Olá, Maria")
    except OSError as e:
        pytest.skip(f"sem área de transferência nesta máquina: {e}")
    u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    u.GetClipboardData.restype = wintypes.HANDLE
    u.GetClipboardData.argtypes = [wintypes.UINT]
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    fmt_html = u.RegisterClipboardFormatW("HTML Format")
    assert u.IsClipboardFormatAvailable(fmt_html) and u.IsClipboardFormatAvailable(13)
    assert u.OpenClipboard(None)
    try:
        h = u.GetClipboardData(fmt_html)
        lido = ctypes.string_at(k.GlobalLock(h)); k.GlobalUnlock(h)
        h = u.GetClipboardData(13)
        texto = ctypes.wstring_at(k.GlobalLock(h)); k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()
    assert html.encode("utf-8") in lido and b"StartFragment:" in lido
    assert texto == "Olá, Maria"


# ---------------------------------------------------------------- estabilidade da interface
@pytest.mark.parametrize("modo", ["executar", "ajustar"])
def test_progresso_atualiza_a_tela_so_na_thread_principal(tmp_path, video_sintetico, monkeypatch, modo):
    """Regressão: uma lambda ligada ao sinal de progresso redesenhava a tela a partir da thread de
    processamento, o que fecha o programa de forma aleatória no Windows."""
    import os
    import time
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    from PySide6.QtCore import QThread
    from PySide6.QtWidgets import QApplication
    from gerador import gui

    class PipelineFalso:
        def __init__(self, projeto, cfg, aviso):
            self.aviso = aviso
        def executar(self):
            for i in range(20):
                self.aviso("Transcrevendo o áudio…", i / 20)
        def ajustar(self, pedido):
            for i in range(20):
                self.aviso("O Claude está ajustando o e-mail…", None)
        def cancelar(self):
            pass

    monkeypatch.setattr(gui, "Pipeline", PipelineFalso)
    app = QApplication.instance() or QApplication([])
    Config(pasta_projetos=str(tmp_path / "proj")).salvar()
    w = gui.Janela()
    principal = QThread.currentThread()
    threads = []
    for pagina, metodo in ((w.p_proj, "mostrar"), (w.p_proj, "progresso"), (w.p_res, "progresso")):
        original = getattr(pagina, metodo)
        monkeypatch.setattr(pagina, metodo, lambda *a, _o=original, **k: (threads.append(QThread.currentThread()), _o(*a, **k)))
    w.projeto = Projeto.criar(str(tmp_path / "proj"), "Teste", str(video_sintetico))
    if modo == "executar":
        w._executar()
    else:
        monkeypatch.setattr(w.p_res, "mostrar", lambda *a, **k: None)   # sem e-mail pronto neste teste
        w._ajustar("deixe mais curto")
    limite = time.time() + 10
    while w._rodando() and time.time() < limite:
        app.processEvents(); time.sleep(0.01)
    assert not w._rodando() and threads
    assert all(t is principal for t in threads)
    w.close()
