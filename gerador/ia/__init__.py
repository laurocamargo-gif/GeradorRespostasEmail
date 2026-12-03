from .base import ProvedorIA, ErroIA
from .claude_local import ClaudeLocal


def criar_provedor(cfg) -> ProvedorIA:
    if cfg.provedor_ia == "claude_local":
        return ClaudeLocal(cfg.claude(), cfg.modelo_claude, cfg.timeout_ia_min * 60)
    # Ponto de extensão: provedor "claude_api" (API da Anthropic) entra aqui.
    raise ErroIA(f"Provedor de IA não suportado: {cfg.provedor_ia}")
