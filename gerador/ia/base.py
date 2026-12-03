from pathlib import Path


class ErroIA(RuntimeError):
    pass


class ProvedorIA:
    """Interface comum. Hoje: Claude Code local. Depois: API da Anthropic."""

    nome = "IA"

    def verificar(self) -> str:
        """Confere se o provedor está pronto. Devolve uma descrição ou levanta ErroIA."""
        raise NotImplementedError

    def gerar_json(self, prompt: str, esquema: dict, pasta_trabalho: Path, log: Path) -> dict:
        """Executa o prompt (com acesso de leitura à pasta) e devolve o JSON no esquema."""
        raise NotImplementedError

    def cancelar(self) -> None:
        pass
