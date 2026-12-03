"""Ponto de entrada do Gerador de Respostas de E-mail TID.

    python main.py                                        abre a interface
    python main.py --cli VIDEO|LINK ASSUNTO [CLIENTE]     roda sem interface (para testes)
    python main.py --cli --continuar PASTA                continua um projeto salvo
    python main.py --cli --ajustar PASTA "pedido"         ajusta um e-mail pronto
"""
import sys


def cli(args: list[str]) -> int:
    from gerador.config import Config
    from gerador.pipeline import Interrompido, Pipeline
    from gerador.projeto import Projeto

    cfg = Config.carregar()
    if args and args[0] == "--ajustar":
        p = Projeto.abrir(args[1])
        Pipeline(p, cfg, lambda m, f=None: print(m, flush=True)).ajustar(args[2])
        print(f"E-mail: {p.pasta / p.dados['documento']}")
        return 0
    if args and args[0] == "--continuar":
        p = Projeto.abrir(args[1])
    else:
        origem, nome = args[0], args[1]
        cliente = args[2] if len(args) > 2 else ""
        if origem.startswith(("http://", "https://")):
            p = Projeto.criar_de_link(cfg.pasta_projetos, nome, origem, cliente)
        else:
            p = Projeto.criar(cfg.pasta_projetos, nome, origem, cliente)
    print(f"Projeto: {p.pasta}")
    pipe = Pipeline(p, cfg, lambda m, f=None: print(m + (f" {f:.0%}" if f is not None else ""), flush=True))
    try:
        pipe.executar()
    except Interrompido as e:
        an = p.ler_json("ia/email_inicial.json") or {}
        print(f"\n{e}")
        for q in an.get("perguntas", []):
            print(f"  {q['id']}: {q['pergunta']}\n      sugestão: {q['sugestao']}")
        print("\nResponda pela interface, ou edite 'respostas' em projeto.json e marque 'respondido'.")
        return 2
    print(f"E-mail: {p.pasta / p.dados['documento']}")
    print((p.pasta / "saida" / "email.txt").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        sys.exit(cli(sys.argv[2:]))
    from gerador.gui import main
    main()
