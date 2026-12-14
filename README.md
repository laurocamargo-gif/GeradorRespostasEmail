# Gerador de Respostas de E-mail TID

Aplicação Windows que transforma um **vídeo explicativo** de um procedimento (ou assunto) em um
**e-mail profissional de resposta ao cliente**, pronto para enviar:

- saudação com o nome do cliente e introdução retomando a dúvida dele;
- **passo a passo numerado**, com o caminho de menus e os nomes de campos e botões em destaque;
- **telas do vídeo recortadas e com destaque em vermelho** no ponto de cada passo;
- quadro **Importante** com cuidados e exceções;
- encerramento e a **sua assinatura**.

É o irmão do [Gerador de Serviços TID](https://github.com/laurocamargo-gif/GeradorServicosTID): usa o mesmo
motor (transcrição local, captura de telas, Claude Code), mas a saída é um e-mail em vez de uma especificação.

## Como usar

1. **Nova resposta** → arraste o vídeo (ou cole o link) e informe o assunto e o cliente.
   Opcional: o e-mail do cliente (Para) e se quer ou não as telas no e-mail.
   - **E-mail do cliente (contexto):** quando o vídeo responde a um e-mail do cliente (inclusive a
     resposta dele a um e-mail que você já mandou), informe esse e-mail. O Claude responde ao que o cliente
     perguntou na mensagem mais recente, como **continuação da conversa**, sem repetir o que já foi explicado.
     Três formas:
     - **colar o texto** na caixa (de preferência a conversa inteira: no e-mail aberto, Ctrl+A e Ctrl+C);
     - **Importar e-mail (.eml / .msg)** ou arrastar o arquivo para a caixa. No novo Outlook: abra o e-mail
       › ⋯ › *Salvar como* (gera `.eml`). No Outlook clássico: arraste o e-mail para a Área de Trabalho
       (gera `.msg`). Remetente, e-mail e assunto (sem "RE:") preenchem os campos vazios, e os **prints**
       anexados ou colados no corpo vêm junto (logotipos e ícones de assinatura são ignorados);
     - **colar prints** (Ctrl+V de uma imagem) que o cliente mandou.

     O Claude abre as imagens do cliente junto com as telas do vídeo (até 8; ficam na pasta `cliente/` do
     projeto).
2. O programa transcreve, captura as telas e o Claude escreve o e-mail (1 a 4 minutos).
   Se algo essencial não ficou claro no vídeo, ele pergunta antes de finalizar (com sugestão de resposta).
3. Na tela do e-mail pronto:
   - **Copiar e-mail** – copia formatado, com as imagens embutidas no próprio conteúdo. Cole (Ctrl+V) na
     mensagem do **novo Outlook** (também funciona no Outlook na web, Gmail e sistemas de chamados).
     As telas se ajustam à largura da área de escrita, inclusive numa resposta no painel de leitura;
   - **Abrir como novo e-mail** – abre o `.eml` no Outlook como mensagem nova (assunto, corpo e imagens),
     é só conferir o destinatário e enviar;
   - **Copiar só texto** – versão sem formatação;
   - o **assunto** pode ser editado ali mesmo;
   - **Ajustar com IA** – peça o que quiser ("mais curto", "mais formal", "explique também como alterar um
     romaneio já gravado", "sem imagens"…). Dá para **desfazer** o último ajuste.

Na primeira vez, abra **Configurações** e defina:
- **Assinatura:** texto e/ou **imagem** (PNG, JPG ou GIF; a imagem é copiada para a pasta do programa);
- **Tom:** cordial ou formal;
- **Fonte:** padrão Aptos 11 pt, a do Outlook atual (use Calibri se o seu Outlook for mais antigo);
- **Largura máxima das telas:** padrão 800 px.

O e-mail é feito para o editor do novo Outlook: passos em parágrafos, imagens fora de tabelas e sem largura fixa nem margens: ocupa a largura da janela, como uma mensagem escrita no próprio
Outlook. As telas mantêm a **resolução original** do vídeo (PNG, sem perdas). A largura máxima define só
o tamanho em que elas aparecem, e o texto continua nítido ao ampliar ou em monitores de alta resolução.
Telas acima de 2560 px são reduzidas e vídeos por link são baixados em até 1440p, para o programa
continuar leve.

## Como funciona

| Etapa | O que acontece | Onde roda |
|---|---|---|
| Vídeo importado | Cópia do arquivo ou download do link (yt-dlp) | local / internet |
| Áudio transcrito | Whisper (faster-whisper) | local, offline após baixar o modelo |
| Telas extraídas | ffmpeg captura cada mudança de tela | local |
| Rascunho do e-mail | O Claude lê a transcrição, olha as telas e escreve o e-mail | Claude Code instalado na máquina |
| Dúvidas respondidas | Só se o vídeo deixou algo essencial em aberto | você |
| E-mail final | O Claude incorpora as respostas | Claude Code |
| E-mail montado | Figuras destacadas + HTML + `.eml` + texto | local |

Cada resposta fica em uma pasta própria (padrão: `Documentos\Respostas Email TID`) e pode ser retomada de
onde parou (**Continuar**, **Refazer a partir de…**).

```
2026-12-03 1415 - Valor Frete obrigatório/
├─ projeto.json            estado, cliente, respostas, ajustes e histórico
├─ video/  transcricao.*   telas/  telas_grade/
├─ ia/                     rascunho, e-mail final, versões antes de cada ajuste, prompts e logs
├─ figuras/                telas recortadas e destacadas (uma por passo)
└─ saida/                  <Assunto>.eml, email.html (prévia) e email.txt
```

## Requisitos e instalação

Os mesmos do Gerador de Serviços: Windows 10/11 64 bits e o **Claude Code (CLI)** instalado e com login
(`irm https://claude.ai/install.ps1 | iex` no PowerShell, depois `claude` uma vez para entrar).

Baixe `GeradorRespostasEmailTID-windows.zip` em **GitHub › Actions › Gerar executável Windows › (última
execução) › Artifacts**, descompacte e execute `GeradorRespostasEmailTID.exe`.

## Desenvolvimento

```bash
pip install -r requirements-dev.txt
python main.py                                   # interface
python main.py --cli VIDEO "Assunto" "Cliente"   # sem interface
python main.py --cli --ajustar PASTA "deixe mais curto"
python -m pytest -q tests
pyinstaller gerador.spec                         # gera dist/GeradorRespostasEmailTID/
```

O padrão dos e-mails (tom, estrutura, regras) fica em `gerador/ia/prompts.py`; o formato do e-mail em
`gerador/ia/esquema.py`; a montagem do HTML/.eml em `gerador/mensagem.py`; a identidade visual em
`gerador/marca.py`.
