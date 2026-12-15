"""Executa as etapas do projeto em ordem, salvando o resultado de cada uma.

Pode ser interrompido a qualquer momento: ao rodar de novo, pula o que já foi concluído.
"""
from pathlib import Path
from typing import Callable

from . import download, mensagem, transcricao, video
from .config import Config
from .ia import criar_provedor
from .ia import esquema, prompts
from .projeto import ETAPAS, Projeto

Aviso = Callable[[str, float | None], None]   # (mensagem, fração 0..1 ou None)


class Interrompido(Exception):
    """A execução parou para o usuário agir (responder perguntas)."""


class Pipeline:
    def __init__(self, projeto: Projeto, cfg: Config, aviso: Aviso | None = None):
        self.p = projeto
        self.cfg = cfg
        self.aviso = aviso or (lambda m, f=None: None)
        self.ia = None
        self._cancelado = False

    def cancelar(self):
        self._cancelado = True
        if self.ia:
            self.ia.cancelar()

    def _checar(self):
        if self._cancelado:
            raise Interrompido("Execução pausada. O progresso foi salvo.")

    # ------------------------------------------------------------------ etapas
    def baixar_video(self):
        url = self.p.origem_url
        if not url:
            raise RuntimeError("Esta resposta não tem vídeo nem link de origem.")
        self.aviso("Conectando ao link do vídeo…", None)
        arq = download.baixar(
            url, self.p.sub("video"), self.cfg.ffmpeg(),
            progresso=lambda f, txt: self.aviso(f"Baixando o vídeo… {txt}", f),
            cancelado=lambda: self._cancelado)
        self.p.dados["video"] = str(arq.relative_to(self.p.pasta))
        self.p.concluir("importado")

    def transcrever(self):
        self.aviso("Extraindo o áudio do vídeo…", None)
        audio = video.extrair_audio(self.cfg.ffmpeg(), self.p.video, self.p.pasta / "audio.pcm")
        self._checar()
        self.aviso(f"Transcrevendo o áudio (modelo {self.cfg.modelo_whisper}). "
                   "Na primeira vez o modelo é baixado.", 0.0)
        segs = transcricao.transcrever(audio, self.cfg.modelo_whisper, self.cfg.pasta_modelos_whisper,
                                       lambda f: self.aviso("Transcrevendo o áudio…", f))
        if not segs:
            raise RuntimeError("Nenhuma fala foi reconhecida no vídeo. Verifique se o vídeo tem áudio.")
        self.p.gravar_json("transcricao.json", segs)
        (self.p.pasta / "transcricao.txt").write_text(transcricao.como_texto(segs), encoding="utf-8")
        audio.unlink(missing_ok=True)
        self.p.concluir("transcrito")

    def extrair_telas(self):
        ff = self.cfg.ffmpeg()
        self.aviso("Identificando as mudanças de tela…", None)
        momentos = video.selecionar_momentos(ff, self.p.video)
        self._checar()
        self.aviso(f"Extraindo {len(momentos)} telas…", None)
        telas = video.extrair_telas(ff, self.p.video, self.p.sub("telas"), self.p.sub("telas_grade"), momentos)
        info = {"duracao": video.duracao(ff, self.p.video), "nome_video": self.p.video.name, "telas": telas}
        self.p.gravar_json("video.json", info)
        self.p.concluir("telas")

    def analisar(self):
        self.ia = criar_provedor(self.cfg)
        self.aviso(f"Verificando {self.ia.nome}…", None)
        self.ia.verificar()
        info = self.p.ler_json("video.json")
        segs = self.p.ler_json("transcricao.json")
        incluir = self.p.dados.get("incluir_telas", self.cfg.incluir_telas)
        prompt = prompts.email_inicial(self.p.nome, self.p.cliente, self.p.dados.get("mensagem_cliente", ""),
                                       transcricao.como_texto(segs), info["telas"], self.cfg.tom,
                                       incluir, self.cfg.max_telas_email,
                                       self.p.dados.get("anexos_cliente") or [])
        self.aviso("O Claude está assistindo às telas e escrevendo o e-mail. "
                   "Isso costuma levar de 1 a 4 minutos…", None)
        an = self.ia.gerar_json(prompt, esquema.EMAIL, self.p.pasta, self.p.pasta / "ia" / "email_inicial.log")
        self._ajustar(an)
        self.p.gravar_json("ia/email_inicial.json", an)
        self.p.concluir("analisado")
        if not an.get("perguntas"):
            # Nada a perguntar: as etapas de perguntas e refinamento são dispensadas.
            self.p.gravar_json("ia/email_final.json", an)
            self.p.concluir("respondido")
            self.p.concluir("refinado")

    def salvar_respostas(self, respostas: dict[str, str], finalizar: bool):
        """Chamado pela tela de perguntas. Pode salvar parcialmente e continuar depois."""
        self.p.dados["respostas"] = respostas
        self.p.salvar()
        if finalizar:
            self.p.concluir("respondido")

    def refinar(self):
        self.ia = criar_provedor(self.cfg)
        an = self.p.ler_json("ia/email_inicial.json")
        resp = self.p.dados.get("respostas", {})
        lista = [{"id": q["id"], "pergunta": q["pergunta"],
                  "resposta": (resp.get(q["id"]) or "").strip() or f"(sem resposta; manter sugestão: {q['sugestao']})"}
                 for q in an["perguntas"]]
        self.aviso("O Claude está incorporando as respostas no e-mail…", None)
        final = self.ia.gerar_json(prompts.email_final(an, lista, self.p.cliente, self.cfg.tom),
                                   esquema.EMAIL, self.p.pasta, self.p.pasta / "ia" / "email_final.log")
        self._ajustar(final)
        final["perguntas"] = []
        self.p.gravar_json("ia/email_final.json", final)
        self.p.concluir("refinado")

    def gerar_documento(self):
        self.aviso("Montando o e-mail…", None)
        em = self.p.ler_json("ia/email_final.json")
        arqs = mensagem.gerar(em, self.p.pasta / "telas", self.p.pasta / "figuras",
                              mensagem.Formato.de_config(self.cfg),
                              self.p.sub("saida"), self.p.dados.get("para", ""))
        self.p.dados["documento"] = str(arqs["eml"].relative_to(self.p.pasta))
        self.p.concluir("documento")

    def ajustar(self, instrucao: str):
        """Pedido livre de ajuste no e-mail pronto (ex.: "deixe mais curto"). Gera tudo de novo."""
        if not instrucao.strip():
            return
        self.ia = criar_provedor(self.cfg)
        em = self.p.ler_json("ia/email_final.json")
        self.aviso("O Claude está ajustando o e-mail…", None)
        n = len(self.p.dados.setdefault("ajustes", [])) + 1
        novo = self.ia.gerar_json(prompts.ajuste(em, instrucao), esquema.EMAIL, self.p.pasta,
                                  self.p.pasta / "ia" / f"ajuste_{n:02d}.log")
        self._checar()
        novo["perguntas"] = []
        novo["decisoes"] = em.get("decisoes", [])
        self.p.gravar_json(f"ia/email_antes_ajuste_{n:02d}.json", em)   # dá para voltar atrás
        self.p.gravar_json("ia/email_final.json", novo)
        self.p.dados["ajustes"].append({"instrucao": instrucao.strip(), "arquivo_anterior": f"ia/email_antes_ajuste_{n:02d}.json"})
        self.p.registrar(f"Ajuste pedido: {instrucao.strip()[:200]}")
        self.gerar_documento()

    def desfazer_ajuste(self) -> bool:
        aj = self.p.dados.get("ajustes") or []
        if not aj:
            return False
        ultimo = aj.pop()
        anterior = self.p.ler_json(ultimo["arquivo_anterior"])
        if anterior is None:
            return False
        self.p.gravar_json("ia/email_final.json", anterior)
        self.p.registrar(f"Ajuste desfeito: {ultimo['instrucao'][:200]}")
        self.gerar_documento()
        return True

    def atualizar_assunto(self, assunto: str):
        em = self.p.ler_json("ia/email_final.json")
        if assunto.strip() and assunto.strip() != em.get("assunto"):
            em["assunto"] = assunto.strip()
            self.p.gravar_json("ia/email_final.json", em)
            self.gerar_documento()

    def _ajustar(self, an: dict):
        an["perguntas"] = an.get("perguntas") or []
        an["decisoes"] = an.get("decisoes") or []
        if not self.p.dados.get("incluir_telas", self.cfg.incluir_telas):
            for passo in an.get("passos", []):
                passo["figura"] = None

    # ------------------------------------------------------------------ execução
    def executar(self):
        """Roda da próxima etapa pendente até o fim, ou até precisar do usuário."""
        passos = {
            "importado": self.baixar_video,
            "transcrito": self.transcrever,
            "telas": self.extrair_telas,
            "analisado": self.analisar,
            "refinado": self.refinar,
            "documento": self.gerar_documento,
        }
        while (etapa := self.p.proxima_etapa()) is not None:
            self._checar()
            if etapa == "respondido":
                raise Interrompido("Responda às perguntas para continuar.")
            try:
                passos[etapa]()
            except Interrompido:
                raise
            except Exception as e:
                if self._cancelado:
                    raise Interrompido("Execução pausada. O progresso foi salvo.")
                self.p.registrar_erro(etapa, str(e))
                raise
        self.aviso("Concluído.", 1.0)


def rotulo(etapa: str) -> str:
    return dict(ETAPAS)[etapa]
