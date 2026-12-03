"""Formato (JSON Schema) do e-mail que a IA devolve. O mesmo formato é usado para montar o
e-mail (HTML, .eml e texto), pela tela de resultado e pelo arquivo salvo no projeto."""

_TXT = {"type": "string"}
_RET = {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4,
        "description": "Retângulo [x1, y1, x2, y2] em pixels da tela original"}

FIGURA = {
    "type": ["object", "null"],
    "properties": {
        "tela": {"type": "string", "description": "Nome do arquivo da tela, ex.: tela_00132.png"},
        "legenda": _TXT,
        "recorte": {"anyOf": [_RET, {"type": "null"}],
                    "description": "Região a mostrar (ex.: só a janela). null = tela inteira"},
        "destaques": {"type": "array", "items": _RET,
                      "description": "Regiões a contornar em vermelho (menu, botão, campo)"},
    },
    "required": ["tela", "legenda", "recorte", "destaques"],
    "additionalProperties": False,
}

EMAIL = {
    "type": "object",
    "properties": {
        "assunto": {"type": "string", "description": "Assunto do e-mail, curto e específico"},
        "modulo": {"type": "string", "description": "Módulo do sistema (ex.: Expedição)"},
        "caminho": {"type": "string", "description": "Caminho de menus, separado por ' > '"},
        "saudacao": {"type": "string", "description": "Ex.: 'Olá, Maria,' ou 'Prezado(a),'"},
        "introducao": {"type": "string",
                       "description": "1 a 3 frases: contextualiza o pedido do cliente e o que o e-mail explica"},
        "passos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "texto": {"type": "string", "description": "Instrução do passo, no imperativo"},
                    "figura": FIGURA,
                },
                "required": ["texto", "figura"],
                "additionalProperties": False,
            },
        },
        "observacoes": {"type": "array", "items": _TXT,
                        "description": "Avisos importantes ao cliente (cuidados, permissões, exceções)"},
        "encerramento": {"type": "string", "description": "Fechamento cordial, colocando-se à disposição"},
        "perguntas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": _TXT,
                    "pergunta": _TXT,
                    "motivo": {"type": "string", "description": "Por que isso importa / o que o vídeo mostrou"},
                    "sugestao": {"type": "string", "description": "Resposta mais provável, para o usuário só confirmar"},
                },
                "required": ["id", "pergunta", "motivo", "sugestao"], "additionalProperties": False,
            },
        },
        "decisoes": {
            "type": "array",
            "items": {"type": "object", "properties": {"pergunta": _TXT, "resposta": _TXT},
                      "required": ["pergunta", "resposta"], "additionalProperties": False},
        },
    },
    "required": ["assunto", "modulo", "caminho", "saudacao", "introducao", "passos",
                 "observacoes", "encerramento", "perguntas", "decisoes"],
    "additionalProperties": False,
}
