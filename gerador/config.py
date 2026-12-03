"""Configurações do usuário, gravadas em %APPDATA%/GeradorRespostasEmailTID/config.json."""
import json
import os
import shutil
from dataclasses import dataclass, asdict, field
from pathlib import Path


def pasta_app() -> Path:
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    p = Path(base) / "GeradorRespostasEmailTID"
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass
class Config:
    pasta_projetos: str = field(default_factory=lambda: str(Path.home() / "Documents" / "Respostas Email TID"))
    provedor_ia: str = "claude_local"       # futuramente: "claude_api"
    caminho_claude: str = ""                # vazio = procurar "claude" no PATH
    modelo_claude: str = ""                 # vazio = padrão do Claude Code
    modelo_whisper: str = "small"           # tiny | base | small | medium | large-v3
    pasta_modelos_whisper: str = field(default_factory=lambda: str(pasta_app() / "modelos"))
    caminho_ffmpeg: str = ""                # vazio = ffmpeg embutido ou do PATH
    timeout_ia_min: int = 20
    tema: str = "claro"                     # claro | escuro
    # ---- e-mail
    assinatura: str = ""                    # nome, cargo, telefone… (uma informação por linha)
    tom: str = "cordial"                    # formal | cordial
    incluir_telas: bool = True              # telas destacadas no corpo do e-mail
    max_telas_email: int = 5
    assinatura_imagem: str = ""             # PNG copiado para a pasta do programa
    assinatura_imagem_largura: int = 0      # px exibidos; 0 = tamanho natural (até 600)
    fonte_email: str = "Aptos"              # fonte padrão do Outlook atual
    tamanho_fonte_email: int = 11           # pt
    largura_imagem_email: int = 800         # largura máxima exibida das telas (px)

    @classmethod
    def carregar(cls) -> "Config":
        arq = pasta_app() / "config.json"
        cfg = cls()
        if arq.exists():
            try:
                dados = json.loads(arq.read_text(encoding="utf-8"))
                for k, v in dados.items():
                    if hasattr(cfg, k):
                        setattr(cfg, k, v)
            except (OSError, ValueError):
                pass
        return cfg

    def salvar(self) -> None:
        (pasta_app() / "config.json").write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")

    def ffmpeg(self) -> str:
        if self.caminho_ffmpeg:
            return self.caminho_ffmpeg
        from .marca import pasta_assets
        nome = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        embutido = pasta_assets().parent / "bin" / nome
        if embutido.exists():
            return str(embutido)
        return shutil.which("ffmpeg") or "ffmpeg"

    def claude(self) -> str | None:
        if self.caminho_claude:
            return self.caminho_claude
        return localizar_claude()


def localizar_claude() -> str | None:
    """Procura o Claude Code (CLI) no PATH e nos locais padrão de instalação.

    Programas abertos pelo Explorer só enxergam o PATH do momento do login, por isso,
    logo após instalar o Claude Code, ele pode não estar no PATH: procuramos direto
    nas pastas onde os instaladores o colocam.
    """
    achado = shutil.which("claude")
    if achado:
        return achado
    home = Path.home()
    appdata = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
    candidatos = [
        home / ".local" / "bin" / "claude.exe",     # instalador oficial (install.ps1)
        home / ".local" / "bin" / "claude",
        appdata / "npm" / "claude.cmd",             # npm install -g @anthropic-ai/claude-code
        home / ".claude" / "local" / "claude.exe",
        home / ".claude" / "local" / "claude",
    ]
    for c in candidatos:
        if c.is_file():
            return str(c)
    return None


INSTRUCOES_CLAUDE = """Este programa usa o Claude Code de linha de comando (CLI), que é diferente do app Claude para desktop.

1. Abra o PowerShell (não precisa ser administrador) e rode:
       irm https://claude.ai/install.ps1 | iex
2. Ainda no PowerShell, rode:  claude
   Faça o login com a mesma conta Claude que você já usa e depois feche com /exit.
3. Volte aqui e clique em Configurações › Testar.

Se o Claude estiver instalado em outro local, informe o caminho do claude.exe em Configurações."""
