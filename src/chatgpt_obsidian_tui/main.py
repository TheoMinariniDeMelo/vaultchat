from __future__ import annotations

from .config import ConfigError, load_config
from .history import ConversationHistoryStore
from .openai_client import OpenAIChatClient
from .tui import ChatTUIApp


def run() -> None:
    try:
        config = load_config()
    except ConfigError as exc:
        raise SystemExit(f"Erro de configuracao: {exc}") from exc

    history_store = ConversationHistoryStore(config.chat_history_db_path)
    try:
        history_store.initialize()
    except Exception as exc:
        raise SystemExit(f"Erro ao inicializar o historico SQLite: {exc}") from exc

    app = ChatTUIApp(
        config=config,
        openai_client=OpenAIChatClient(
            api_key=config.openai_api_key,
            model=config.openai_model,
        ),
        history_store=history_store,
    )
    app.run()


if __name__ == "__main__":
    run()
