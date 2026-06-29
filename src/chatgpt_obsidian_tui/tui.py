from __future__ import annotations

import asyncio
from typing import Sequence, TypeVar

from rich.markdown import Markdown
from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Header, Input, Static

from .commands import CommandDefinition, CommandRegistry, build_default_registry
from .config import AppConfig
from .markdown import build_obsidian_note
from .obsidian import directory_exists, list_existing_directories, save_markdown_note
from .openai_client import ChatMessage, OpenAIChatClient, SaveLocationSuggestion
from .vault_tree import build_vault_tree


CHAT_DEVELOPER_MESSAGE = (
    "Voce e um assistant util, direto e tecnico. "
    "Responda com clareza e use Markdown quando isso melhorar a legibilidade."
)
DEFAULT_INPUT_PLACEHOLDER = "Digite uma mensagem ou / para comandos"

ScreenResult = TypeVar("ScreenResult")


ROLE_LABELS = {
    "user": "You",
    "assistant": "Assistant",
    "system": "System",
}


class MessageBubble(Static):
    def __init__(self, role: str, content: str) -> None:
        label = ROLE_LABELS.get(role, role.title())
        renderable = Markdown(f"**{label}**\n\n{content}")
        super().__init__(renderable, classes=f"message {role}")


class CommandMenu(Static):
    def __init__(self) -> None:
        super().__init__("", id="command-menu", classes="hidden")

    def set_commands(self, commands: Sequence[CommandDefinition]) -> None:
        if not commands:
            self.hide_menu()
            return

        text = Text()
        text.append("Comandos disponiveis\n", style="bold")
        for index, command in enumerate(commands, start=1):
            prefix_style = "bold cyan" if index == 1 else "white"
            text.append("> " if index == 1 else "  ", style=prefix_style)
            text.append(command.label, style=prefix_style)
            text.append(f" - {command.description}\n", style="dim")
        text.append("Enter executa o primeiro comando mostrado.", style="italic dim")

        self.remove_class("hidden")
        self.update(text)

    def hide_menu(self) -> None:
        self.add_class("hidden")
        self.update("")


class ConfirmScreen(ModalScreen[bool]):
    DEFAULT_CSS = """
    ConfirmScreen {
        align: center middle;
    }

    .modal {
        width: 80;
        max-width: 90;
        height: auto;
        background: $surface;
        border: round $accent;
        padding: 1 2;
    }

    .modal-title {
        margin-bottom: 1;
        text-style: bold;
    }

    .modal-actions {
        height: auto;
        align-horizontal: right;
        margin-top: 1;
    }
    """

    def __init__(self, message: str, yes_label: str = "Yes", no_label: str = "No") -> None:
        super().__init__()
        self.message = message
        self.yes_label = yes_label
        self.no_label = no_label

    def compose(self) -> ComposeResult:
        with Container(classes="modal"):
            yield Static(self.message, classes="modal-title")
            with Horizontal(classes="modal-actions"):
                yield Button(self.yes_label, id="confirm-yes", variant="success")
                yield Button(self.no_label, id="confirm-no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm-yes")

    def key_escape(self) -> None:
        self.dismiss(False)


class DirectorySelectionScreen(ModalScreen[str | None]):
    DEFAULT_CSS = """
    DirectorySelectionScreen {
        align: center middle;
    }

    .modal {
        width: 100;
        max-width: 110;
        height: auto;
        background: $surface;
        border: round $accent;
        padding: 1 2;
    }

    .modal-title {
        margin-bottom: 1;
        text-style: bold;
    }

    .modal-input {
        margin-top: 1;
    }

    .modal-actions {
        height: auto;
        align-horizontal: right;
        margin-top: 1;
    }
    """

    def __init__(self, directories: Sequence[str], missing_directory: str | None = None) -> None:
        super().__init__()
        self.directories = list(directories)
        self.missing_directory = missing_directory

    def compose(self) -> ComposeResult:
        with Container(classes="modal"):
            yield Static(self._build_text(), classes="modal-title")
            yield Input(
                placeholder="Digite o numero listado ou um caminho relativo existente",
                id="directory-choice",
                classes="modal-input",
            )
            with Horizontal(classes="modal-actions"):
                yield Button("Salvar aqui", id="directory-confirm", variant="success")
                yield Button("Cancelar", id="directory-cancel")

    def on_mount(self) -> None:
        self.query_one("#directory-choice", Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "directory-cancel":
            self.dismiss(None)
            return

        value = self.query_one("#directory-choice", Input).value
        self._submit_choice(value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._submit_choice(event.value)

    def key_escape(self) -> None:
        self.dismiss(None)

    def _build_text(self) -> str:
        visible_directories = self._visible_directories()
        lines: list[str] = []

        if self.missing_directory:
            lines.append(f"O diretorio sugerido nao existe: {self.missing_directory}")
            lines.append("")

        lines.append("Escolha um diretorio existente para salvar a nota:")
        for index, directory in enumerate(visible_directories, start=1):
            label = "/" if directory == "" else directory
            lines.append(f"{index}. {label}")

        lines.append("")
        if len(self.directories) > len(visible_directories):
            lines.append("Voce pode digitar um caminho relativo existente mesmo que ele nao esteja na lista.")
        else:
            lines.append("Voce pode digitar o numero acima ou um caminho relativo existente.")

        return "\n".join(lines)

    def _visible_directories(self) -> list[str]:
        return self.directories[:40]

    def _submit_choice(self, raw_value: str) -> None:
        value = raw_value.strip()
        if not value:
            self.app.notify("Informe um diretorio existente.", severity="warning")
            return

        visible_directories = self._visible_directories()
        if value.isdigit():
            index = int(value) - 1
            if 0 <= index < len(visible_directories):
                self.dismiss(visible_directories[index])
                return
            self.app.notify("Numero fora da lista visivel.", severity="warning")
            return

        normalized = value.strip().strip("/")
        if normalized in {"", "."}:
            normalized = ""

        if normalized in self.directories:
            self.dismiss(normalized)
            return

        self.app.notify("Diretorio inexistente no vault.", severity="warning")


class ChatTUIApp(App[None]):
    CSS = """
    Screen {
        layout: vertical;
    }

    #shell {
        height: 1fr;
        padding: 1 2;
    }

    #history {
        height: 1fr;
        border: round $panel;
        padding: 1;
        background: $surface;
    }

    .message {
        margin-bottom: 1;
        padding: 1;
        height: auto;
    }

    .message.user {
        border: round $accent;
        background: $boost;
    }

    .message.assistant {
        border: round $success;
        background: $boost;
    }

    .message.system {
        border: round $warning;
        background: $boost;
    }

    #composer {
        height: auto;
        margin-top: 1;
    }

    #command-menu {
        height: auto;
        border: round $accent;
        background: $panel;
        padding: 1;
        margin-bottom: 1;
    }

    .hidden {
        display: none;
    }
    """

    def __init__(self, config: AppConfig, openai_client: OpenAIChatClient) -> None:
        super().__init__()
        self.config = config
        self.openai_client = openai_client
        self.command_registry: CommandRegistry = build_default_registry(
            self.action_send_last_assistant_response_to_obsidian
        )
        self.messages: list[ChatMessage] = []
        self.last_assistant_response: str | None = None
        self._busy = False

    def compose(self) -> ComposeResult:
        yield Header()
        with Container(id="shell"):
            yield VerticalScroll(id="history")
            with Container(id="composer"):
                yield CommandMenu()
                yield Input(placeholder=DEFAULT_INPUT_PLACEHOLDER, id="chat-input")
        yield Footer()

    async def on_mount(self) -> None:
        self.title = "ChatGPT Obsidian TUI"
        self.sub_title = self.config.openai_model
        await self._append_message(
            "system",
            "Digite uma mensagem para conversar. Digite `/` para ver os comandos disponiveis.",
        )
        self.query_one("#chat-input", Input).focus()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        raw_value = event.value.strip()
        input_widget = self.query_one("#chat-input", Input)
        input_widget.value = ""
        self._refresh_command_menu("")

        if not raw_value:
            return

        if raw_value.startswith("/"):
            await self._run_command(raw_value[1:].strip())
            return

        if self._busy:
            self.notify("Aguarde a operacao atual terminar.", severity="warning")
            return

        await self._handle_user_message(raw_value)

    def on_input_changed(self, event: Input.Changed) -> None:
        self._refresh_command_menu(event.value)

    async def _run_command(self, query: str) -> None:
        if self._busy:
            self.notify("Aguarde a operacao atual terminar.", severity="warning")
            return

        try:
            await self.command_registry.execute(query)
        except KeyError:
            self.notify("Comando nao encontrado.", severity="warning")
        except Exception as exc:
            await self._append_message(
                "system",
                f"Falha ao executar o comando.\n\n```text\n{exc}\n```",
            )
            self.notify("Falha ao executar o comando.", severity="error")

    async def _handle_user_message(self, user_text: str) -> None:
        self.messages.append(ChatMessage(role="user", content=user_text))
        await self._append_message("user", user_text)

        self._set_busy(True, "Consultando OpenAI...")
        try:
            assistant_text = await asyncio.to_thread(
                self.openai_client.generate_reply,
                self._conversation_for_model(),
            )
        except Exception as exc:
            await self._append_message(
                "system",
                f"Falha ao consultar a OpenAI.\n\n```text\n{exc}\n```",
            )
            self.notify("Falha ao consultar a OpenAI.", severity="error")
            return
        finally:
            self._set_busy(False)

        self.messages.append(ChatMessage(role="assistant", content=assistant_text))
        self.last_assistant_response = assistant_text
        await self._append_message("assistant", assistant_text)

    async def action_send_last_assistant_response_to_obsidian(self) -> None:
        if not self.last_assistant_response:
            self.notify("Ainda nao existe resposta do assistant para exportar.", severity="warning")
            return

        self._set_busy(True, "Preparando nota para o Obsidian...")
        try:
            markdown_body = await asyncio.to_thread(
                self.openai_client.convert_to_markdown,
                self.last_assistant_response,
            )
            vault_tree = await asyncio.to_thread(
                build_vault_tree,
                self.config.obsidian_vault_path,
            )
            suggestion = await asyncio.to_thread(
                self.openai_client.suggest_save_location,
                vault_tree,
                markdown_body,
            )

            destination_directory, create_missing_directory = await self._resolve_destination(
                suggestion
            )
            if destination_directory is None:
                self.notify("Exportacao cancelada.", severity="warning")
                return

            note_content, _ = build_obsidian_note(markdown_body, self.config.openai_model)
            saved_note = await asyncio.to_thread(
                save_markdown_note,
                self.config.obsidian_vault_path,
                destination_directory,
                suggestion.filename,
                note_content,
                create_missing_directory=create_missing_directory,
            )
        except Exception as exc:
            await self._append_message(
                "system",
                f"Falha ao salvar no Obsidian.\n\n```text\n{exc}\n```",
            )
            self.notify("Falha ao salvar nota no Obsidian.", severity="error")
            return
        finally:
            self._set_busy(False)

        await self._append_message(
            "system",
            f"Nota salva em `{saved_note.relative_path}`.",
        )
        self.notify(f"Nota salva em {saved_note.relative_path}")

    async def _resolve_destination(
        self,
        suggestion: SaveLocationSuggestion,
    ) -> tuple[str | None, bool]:
        directory = suggestion.directory

        if suggestion.needs_new_directory:
            proposed_directory = suggestion.suggested_new_directory or directory
            if not proposed_directory:
                return "", False
            should_create = await self._confirm_directory_creation(proposed_directory)
            if should_create:
                return proposed_directory, True
            fallback_directory = await self._prompt_existing_directory(proposed_directory)
            return fallback_directory, False

        if directory and not directory_exists(self.config.obsidian_vault_path, directory):
            fallback_directory = await self._prompt_existing_directory(directory)
            return fallback_directory, False

        return directory, False

    async def _confirm_directory_creation(self, proposed_directory: str | None) -> bool:
        label = proposed_directory or "/"
        screen = ConfirmScreen(
            message=(
                f"O diretorio sugerido nao existe: {label}\n\n"
                "Deseja cria-lo antes de salvar a nota?"
            ),
            yes_label="Criar diretorio",
            no_label="Escolher outro",
        )
        return await self._await_screen_result(screen)

    async def _prompt_existing_directory(self, missing_directory: str | None) -> str | None:
        directories = await asyncio.to_thread(
            list_existing_directories,
            self.config.obsidian_vault_path,
        )
        screen = DirectorySelectionScreen(directories, missing_directory=missing_directory)
        return await self._await_screen_result(screen)

    async def _await_screen_result(self, screen: ModalScreen[ScreenResult]) -> ScreenResult:
        loop = asyncio.get_running_loop()
        future: asyncio.Future[ScreenResult] = loop.create_future()

        def handle_result(result: ScreenResult) -> None:
            if not future.done():
                future.set_result(result)

        self.push_screen(screen, callback=handle_result)
        return await future

    def _refresh_command_menu(self, raw_value: str) -> None:
        menu = self.query_one(CommandMenu)
        if self._busy or not raw_value.startswith("/"):
            menu.hide_menu()
            return

        matches = self.command_registry.filter(raw_value[1:].strip())
        menu.set_commands(matches)

    def _conversation_for_model(self) -> list[ChatMessage]:
        recent_messages = self.messages[-self.config.chat_history_limit :]
        return [ChatMessage(role="developer", content=CHAT_DEVELOPER_MESSAGE), *recent_messages]

    async def _append_message(self, role: str, content: str) -> None:
        history = self.query_one("#history", VerticalScroll)
        await history.mount(MessageBubble(role, content))
        history.scroll_end(animate=False)

    def _set_busy(self, busy: bool, subtitle: str | None = None) -> None:
        self._busy = busy
        input_widget = self.query_one("#chat-input", Input)
        input_widget.disabled = busy
        if busy:
            input_widget.placeholder = subtitle or DEFAULT_INPUT_PLACEHOLDER
        else:
            input_widget.placeholder = DEFAULT_INPUT_PLACEHOLDER

        if busy:
            self.sub_title = subtitle or "Processando..."
            self.query_one(CommandMenu).hide_menu()
        else:
            self.sub_title = self.config.openai_model
            input_widget.focus()
