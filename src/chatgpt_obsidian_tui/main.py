from __future__ import annotations

from .config import ConfigError, load_config
from .openai_client import OpenAIChatClient
from .tui import ChatTUIApp


def run() -> None:
    try:
        config = load_config()
    except ConfigError as exc:
        raise SystemExit(f"Erro de configuracao: {exc}") from exc

    app = ChatTUIApp(
        config=config,
        openai_client=OpenAIChatClient(
            api_key=config.openai_api_key,
            model=config.openai_model,
        ),
    )
    app.run()


if __name__ == "__main__":
    run()
