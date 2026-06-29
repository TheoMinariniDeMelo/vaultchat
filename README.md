# chatgpt-obsidian-tui

Aplicacao TUI em Python para conversar com modelos da OpenAI e exportar a ultima resposta do assistant para o Obsidian.

## Recursos

- Conversa interativa em terminal com historico visivel.
- Persistencia de conversas em SQLite.
- Sidebar para selecionar conversas anteriores.
- Navegacao rapida no input com setas para cima e para baixo.
- Comandos iniciados por `/`.
- Comando `Send last assistant response to Obsidian`.
- Conversao da ultima resposta para Markdown compativel com Obsidian por uma nova chamada ao modelo.
- Escolha de diretoria e nome de arquivo com base na arvore atual do vault.
- Frontmatter YAML padrao.
- Protecao contra path traversal e sobrescrita acidental.

## Estrutura

```text
chatgpt-obsidian-tui/
├── pyproject.toml
├── README.md
├── .env.example
└── src/
    └── chatgpt_obsidian_tui/
        ├── __init__.py
        ├── main.py
        ├── config.py
        ├── history.py
        ├── openai_client.py
        ├── tui.py
        ├── commands.py
        ├── obsidian.py
        ├── markdown.py
        └── vault_tree.py
```

## Requisitos

- Python 3.11+
- Chave de API da OpenAI
- Um vault do Obsidian existente

## Instalacao

```bash
cd chatgpt-obsidian-tui
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
cp .env.example .env
```

Edite o arquivo `.env`:

```env
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-5.5
OBSIDIAN_VAULT_PATH=~/Documentos/Obsidian/Vault
CHAT_HISTORY_DB_PATH=~/.chatgpt-obsidian-tui/history.db
```

## Execucao

```bash
chatgpt-obsidian-tui
```

Ou:

```bash
python3 -m chatgpt_obsidian_tui.main
```

## Uso

1. Digite uma mensagem normal e pressione `Enter`.
2. A resposta do assistant aparece no historico.
3. Use a seta para cima para navegar pelas ultimas mensagens enviadas e a seta para baixo para voltar.
4. Use o sidebar para trocar de conversa ou criar uma nova.
5. Digite `/` para exibir os comandos disponiveis.
6. Pressione `Enter` para executar o primeiro comando exibido, ou continue digitando para filtrar.
7. O comando `Send last assistant response to Obsidian`:
   - converte a ultima resposta para Markdown;
   - gera uma arvore resumida do vault;
   - pede ao modelo o melhor diretorio e nome de arquivo;
   - cria o diretorio se voce autorizar;
   - salva a nota sem sobrescrever arquivos existentes.

## Exemplo rapido

```text
Voce: Explique paginacao em long mode no x86-64.
Assistant: ...

Voce: /
Comandos disponiveis
> Send last assistant response to Obsidian
Enter executa o primeiro comando mostrado.
```

Se o modelo sugerir um diretorio inexistente, a TUI abre uma confirmacao. Se voce negar, a aplicacao pede um diretorio existente do vault.

## Validacoes implementadas

- `OPENAI_API_KEY` obrigatoria.
- `OBSIDIAN_VAULT_PATH` precisa existir.
- Caminhos absolutos, `..` e `~` sao rejeitados ao salvar.
- Arquivos `.md` nunca sao gravados fora do vault.
- Colisoes de nome geram sufixos `-2`, `-3`, etc.

## Observacoes

- A aplicacao usa a Responses API da OpenAI via biblioteca `openai`.
- O historico de conversas e salvo em SQLite e, por padrao, fica em `~/.chatgpt-obsidian-tui/history.db`.
- O historico enviado ao modelo e limitado para manter o contexto mais recente.
- A arvore do vault ignora diretorios ocultos e arquivos irrelevantes como binarios e caches.

## License

MIT. Veja [LICENSE](LICENSE).
