"""Projeto de uma resposta: uma pasta com tudo que foi gerado e um projeto.json com o estado.

Cada etapa grava o seu resultado em disco antes de avançar. Assim, se o programa for
fechado (ou der erro) no meio, ao reabrir o projeto ele continua da etapa seguinte.
"""
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

ARQUIVO = "projeto.json"

# Ordem das etapas. Uma etapa só é marcada como concluída depois que seu resultado foi salvo.
ETAPAS = [
    ("importado", "Vídeo importado"),
    ("transcrito", "Áudio transcrito"),
    ("telas", "Telas extraídas"),
    ("analisado", "Rascunho do e-mail (IA)"),
    ("respondido", "Dúvidas respondidas"),
    ("refinado", "E-mail final (IA)"),
    ("documento", "E-mail montado"),
]
CHAVES = [e[0] for e in ETAPAS]


def _agora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _slug(txt: str) -> str:
    txt = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", txt).strip()
    return re.sub(r"\s+", " ", txt)[:60] or "resposta"


class Projeto:
    def __init__(self, pasta: Path, dados: dict):
        self.pasta = Path(pasta)
        self.dados = dados

    # ---------- criação / abertura ----------
    @staticmethod
    def _nova_pasta(pasta_base: str, nome: str) -> Path:
        base = Path(pasta_base)
        base.mkdir(parents=True, exist_ok=True)
        raiz = f"{datetime.now():%Y-%m-%d %H%M} - {_slug(nome)}"
        pasta, n = base / raiz, 2
        while pasta.exists():                  # mesmo nome no mesmo minuto
            pasta, n = base / f"{raiz} ({n})", n + 1
        pasta.mkdir()
        (pasta / "video").mkdir()
        return pasta

    @staticmethod
    def _dados(nome: str, cliente: str, mensagem_cliente: str = "", para: str = "",
               incluir_telas: bool = True) -> dict:
        return {
            "versao": 1,
            "nome": nome,
            "cliente": cliente,
            "mensagem_cliente": mensagem_cliente,
            "para": para,
            "incluir_telas": incluir_telas,
            "ajustes": [],
            "video": None,
            "origem_url": None,
            "criado_em": _agora(),
            "atualizado_em": _agora(),
            "concluidas": [],
            "respostas": {},
            "historico": [{"quando": _agora(), "evento": "Projeto criado"}],
            "erro": None,
        }

    @staticmethod
    def _copiar_anexos(pasta: Path, anexos: list) -> list[str]:
        """Copia as imagens do e-mail do cliente (prints) para a pasta 'cliente' do projeto."""
        nomes = []
        for i, arq in enumerate(a for a in anexos if Path(a).is_file()):
            destino = pasta / "cliente" / f"imagem_{i + 1:02d}{Path(arq).suffix.lower() or '.png'}"
            destino.parent.mkdir(exist_ok=True)
            shutil.copy2(arq, destino)
            nomes.append(destino.relative_to(pasta).as_posix())
        return nomes

    @classmethod
    def criar(cls, pasta_base: str, nome: str, video: str, cliente: str = "", **extras) -> "Projeto":
        """Resposta a partir de um arquivo de vídeo do computador (copiado para a pasta).
        extras: mensagem_cliente, para, incluir_telas, anexos_cliente (imagens do e-mail do cliente)."""
        pasta = cls._nova_pasta(pasta_base, nome)
        destino = pasta / "video" / Path(video).name
        shutil.copy2(video, destino)
        anexos = extras.pop("anexos_cliente", None) or []
        dados = cls._dados(nome, cliente, **extras)
        dados["anexos_cliente"] = cls._copiar_anexos(pasta, anexos)
        dados["video"] = str(destino.relative_to(pasta))
        dados["concluidas"] = ["importado"]
        p = cls(pasta, dados)
        p.salvar()
        return p

    @classmethod
    def criar_de_link(cls, pasta_base: str, nome: str, url: str, cliente: str = "", **extras) -> "Projeto":
        """Resposta a partir de um link da web. O download é feito pela etapa 'importado'."""
        pasta = cls._nova_pasta(pasta_base, nome)
        anexos = extras.pop("anexos_cliente", None) or []
        dados = cls._dados(nome, cliente, **extras)
        dados["anexos_cliente"] = cls._copiar_anexos(pasta, anexos)
        dados["origem_url"] = url.strip()
        p = cls(pasta, dados)
        p.salvar()
        return p

    @classmethod
    def abrir(cls, pasta: str | Path) -> "Projeto":
        pasta = Path(pasta)
        arq = pasta / ARQUIVO
        if not arq.exists():
            raise FileNotFoundError(f"Não há {ARQUIVO} em {pasta}")
        return cls(pasta, json.loads(arq.read_text(encoding="utf-8")))

    @staticmethod
    def listar(pasta_base: str) -> list["Projeto"]:
        base = Path(pasta_base)
        if not base.exists():
            return []
        projetos = []
        for p in sorted(base.iterdir(), reverse=True):
            if (p / ARQUIVO).exists():
                try:
                    projetos.append(Projeto.abrir(p))
                except (OSError, ValueError):
                    continue
        return projetos

    def excluir(self, definitivo: bool = False) -> None:
        """Envia a pasta da resposta para a Lixeira (ou apaga de vez, se `definitivo`)."""
        if definitivo:
            shutil.rmtree(self.pasta)
        else:
            from send2trash import send2trash
            send2trash(str(self.pasta))

    # ---------- persistência ----------
    def salvar(self) -> None:
        self.dados["atualizado_em"] = _agora()
        tmp = self.pasta / (ARQUIVO + ".tmp")
        tmp.write_text(json.dumps(self.dados, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.pasta / ARQUIVO)   # gravação atômica: nunca deixa o arquivo pela metade

    def registrar(self, evento: str) -> None:
        self.dados["historico"].append({"quando": _agora(), "evento": evento})
        self.salvar()

    # ---------- etapas ----------
    def concluida(self, etapa: str) -> bool:
        return etapa in self.dados["concluidas"]

    def concluir(self, etapa: str) -> None:
        if etapa not in self.dados["concluidas"]:
            self.dados["concluidas"].append(etapa)
        self.dados["erro"] = None
        self.registrar(f"Etapa concluída: {dict(ETAPAS)[etapa]}")

    def reabrir_a_partir(self, etapa: str) -> None:
        """Desfaz a etapa informada e todas as seguintes (para refazer)."""
        i = CHAVES.index(etapa)
        self.dados["concluidas"] = [e for e in self.dados["concluidas"] if CHAVES.index(e) < i]
        self.registrar(f"Refazendo a partir de: {dict(ETAPAS)[etapa]}")

    def proxima_etapa(self) -> str | None:
        for e in CHAVES:
            if not self.concluida(e):
                return e
        return None

    def registrar_erro(self, etapa: str, msg: str) -> None:
        self.dados["erro"] = {"etapa": etapa, "mensagem": msg, "quando": _agora()}
        self.registrar(f"Erro em {dict(ETAPAS)[etapa]}: {msg[:300]}")

    # ---------- caminhos ----------
    @property
    def nome(self) -> str:
        return self.dados["nome"]

    @property
    def cliente(self) -> str:
        return self.dados.get("cliente") or self.dados.get("solicitante") or ""

    @property
    def video(self) -> Path:
        if not self.dados.get("video"):
            raise RuntimeError("O vídeo ainda não foi baixado.")
        return self.pasta / self.dados["video"]

    @property
    def origem_url(self) -> str | None:
        return self.dados.get("origem_url")

    def sub(self, nome: str) -> Path:
        p = self.pasta / nome
        p.mkdir(exist_ok=True)
        return p

    def ler_json(self, rel: str):
        arq = self.pasta / rel
        return json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else None

    def gravar_json(self, rel: str, conteudo) -> Path:
        arq = self.pasta / rel
        arq.parent.mkdir(parents=True, exist_ok=True)
        tmp = arq.with_suffix(arq.suffix + ".tmp")
        tmp.write_text(json.dumps(conteudo, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(arq)
        return arq

    def descricao_status(self) -> str:
        prox = self.proxima_etapa()
        if prox is None:
            return "Concluído"
        if self.dados.get("erro"):
            return f"Parado com erro em: {dict(ETAPAS)[self.dados['erro']['etapa']]}"
        if prox == "respondido":
            return "Aguardando suas respostas"
        return f"Próxima etapa: {dict(ETAPAS)[prox]}"
