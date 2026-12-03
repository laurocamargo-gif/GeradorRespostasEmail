"""Usa o Claude Code instalado na máquina (comando `claude`), com a conta já logada nele.

O prompt vai pela entrada padrão (sem limite de tamanho de linha de comando) e a resposta
volta estruturada graças ao `--json-schema`. O Claude só recebe permissão de LEITURA na
pasta do projeto, para abrir as telas e a transcrição.
"""
import json
import os
import subprocess
import threading
from pathlib import Path

from .base import ErroIA, ProvedorIA

SEM_JANELA = 0x08000000 if os.name == "nt" else 0


class ClaudeNaoEncontrado(ErroIA):
    pass


def _comando_base(exe: str) -> list[str]:
    """No Windows, a instalação via npm cria `claude.cmd`. Passar JSON por um .cmd
    passa pelo cmd.exe e estraga as aspas, então chamamos o node direto nesses casos."""
    p = Path(exe)
    if p.suffix.lower() in (".cmd", ".bat"):
        cli = p.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "cli.js"
        node = p.parent / "node.exe"
        if cli.exists():
            return [str(node) if node.exists() else "node", str(cli)]
    return [exe]


class ClaudeLocal(ProvedorIA):
    nome = "Claude (local)"

    def __init__(self, executavel: str | None, modelo: str = "", timeout_s: int = 1200):
        self.exe = executavel
        self.modelo = modelo
        self.timeout_s = timeout_s
        self._proc: subprocess.Popen | None = None
        self._cancelado = False

    def _cmd(self) -> list[str]:
        if not self.exe:
            from ..config import INSTRUCOES_CLAUDE
            raise ClaudeNaoEncontrado("Não encontrei o Claude Code (CLI) neste computador.\n\n" + INSTRUCOES_CLAUDE)
        return _comando_base(self.exe)

    def verificar(self) -> str:
        try:
            r = subprocess.run(self._cmd() + ["--version"], capture_output=True, text=True,
                               timeout=60, creationflags=SEM_JANELA)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ErroIA(f"Não foi possível executar o Claude Code: {e}") from e
        if r.returncode != 0:
            raise ErroIA(f"Claude Code retornou erro: {r.stderr.strip()[:400]}")
        return r.stdout.strip()

    def gerar_json(self, prompt: str, esquema: dict, pasta_trabalho: Path, log: Path) -> dict:
        cmd = self._cmd() + ["-p", "--output-format", "json",
                             "--json-schema", json.dumps(esquema, ensure_ascii=False)]
        if self.modelo:
            cmd += ["--model", self.modelo]
        # Somente leitura dentro da pasta do projeto.
        cmd += ["--allowedTools", "Read", "Glob",
                "--disallowedTools", "Bash", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch"]

        self._cancelado = False
        log.parent.mkdir(parents=True, exist_ok=True)
        log.with_suffix(".prompt.txt").write_text(prompt, encoding="utf-8")
        try:
            self._proc = subprocess.Popen(
                cmd, cwd=str(pasta_trabalho), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, creationflags=SEM_JANELA)
        except OSError as e:
            raise ErroIA(f"Não foi possível iniciar o Claude Code: {e}") from e

        saida: dict = {}

        def comunicar():
            saida["out"], saida["err"] = self._proc.communicate(prompt.encode("utf-8"))

        t = threading.Thread(target=comunicar, daemon=True)
        t.start()
        t.join(self.timeout_s)
        if t.is_alive():
            self._proc.kill()
            t.join(10)
            raise ErroIA(f"O Claude não respondeu em {self.timeout_s // 60} minutos.")
        if self._cancelado:
            raise ErroIA("Operação cancelada pelo usuário.")

        out = saida.get("out", b"").decode("utf-8", errors="replace")
        err = saida.get("err", b"").decode("utf-8", errors="replace")
        log.write_text(out + ("\n--- stderr ---\n" + err if err else ""), encoding="utf-8")

        try:
            res = json.loads(out)
        except ValueError:
            raise ErroIA(f"Resposta inesperada do Claude Code: {(err or out).strip()[:600]}")
        if res.get("is_error") or res.get("subtype") != "success":
            raise ErroIA(f"O Claude Code informou erro: {str(res.get('result') or res)[:600]}")
        dados = res.get("structured_output")
        if dados is None:
            try:
                dados = json.loads(res.get("result", ""))
            except ValueError:
                raise ErroIA("O Claude não devolveu o JSON no formato esperado.")
        return dados

    def cancelar(self) -> None:
        self._cancelado = True
        if self._proc and self._proc.poll() is None:
            self._proc.kill()
