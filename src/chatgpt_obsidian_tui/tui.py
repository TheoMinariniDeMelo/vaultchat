from __future__ import annotations

import asyncio
import inspect
from typing import Sequence, TypeVar

from rich.markdown import Markdown
from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Header, Input, Static

from .commands import CommandDefinition, CommandRegistry, build_default_registry
from .config import AppConfig
from .history import (
    ConversationHistoryStore,
    ConversationSummary,
    build_conversation_title,
    normalize_preview,
)
from .markdown import build_obsidian_note
from .obsidian import directory_exists, list_existing_directories, save_markdown_note
from .openai_client import ChatMessage, OpenAIChatClient, SaveLocationSuggestion
from .vault_tree import build_vault_tree


CHAT_DEVELOPER_MESSAGE = (
    "Voce e um assistant util, direto e tecnico. "
    "Responda com clareza e use Markdown quando isso melhorar a legibilidade."
)
DEFAULT_INPUT_PLACEHOLDER = "Digite uma mensagem ou / para comandos"
SIDEBAR_CLOSED_NOTICE = "Sidebar de conversas fechado."

ScreenResult = TypeVar("ScreenResult")


ROLE_LABELS = {
    "user": "You",
    "assistant": "Assistant",
    "system": "System",
}


class ChatInput(Input):
    BINDINGS = [
        Binding("up", "history_previous", show=False, priority=True),
        Binding("down", "history_next", show=False, priority=True),
    ]

    class HistoryPreviousRequested(Message):
        pass

    class HistoryNextRequested(Message):
        pass

    def action_history_previous(self) -> None:
        self.post_message(self.HistoryPreviousRequested())

    def action_history_next(self) -> None:
        self.post_message(self.HistoryNextRequested())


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

    #workspace {
        height: 1fr;
        padding: 1 2;
    }

    #sidebar {
        width: 34;
        min-width: 28;
        border: round $panel;
        background: $surface;
        padding: 1;
        margin-right: 1;
    }

    #sidebar-header {
        height: auto;
        margin-bottom: 1;
        layout: vertical;
    }

    #sidebar-title {
        width: 100%;
        content-align: left middle;
        text-style: bold;
        margin-bottom: 1;
    }

    #sidebar-actions {
        height: auto;
    }

    #conversation-list {
        height: 1fr;
        overflow-y: auto;
    }

    .conversation-item {
        width: 100%;
        height: auto;
        margin-bottom: 1;
    }

    .conversation-item.active {
        border: round $accent;
    }

    #shell {
        width: 1fr;
        height: 1fr;
    }

    #toolbar {
        height: auto;
        margin-bottom: 1;
    }

    #active-conversation-label {
        width: 1fr;
        content-align: left middle;
        padding-left: 1;
        color: $text-muted;
    }

    #history {
        height: 1fr;
        border: round $panel;
        padding: 1;
        background: $surface;
        overflow-y: auto;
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

    def __init__(
        self,
        config: AppConfig,
        openai_client: OpenAIChatClient,
        history_store: ConversationHistoryStore,
    ) -> None:
        super().__init__()
        self.config = config
        self.openai_client = openai_client
        self.history_store = history_store
        self.command_registry: CommandRegistry = build_default_registry(
            self.action_send_last_assistant_response_to_obsidian,
            self.action_close_sidebar_command,
        )
        self.messages: list[ChatMessage] = []
        self.last_assistant_response: str | None = None
        self.active_conversation_id: int | None = None
        self.active_conversation_title = "New conversation"
        self._busy = False
        self._sidebar_visible = True
        self._input_history_values: list[str] = []
        self._input_history_cursor: int | None = None
        self._input_history_draft = ""
        self._ignore_input_change_once = False
        self._conversation_summaries: list[ConversationSummary] = []

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="workspace"):
            with Container(id="sidebar"):
                with Container(id="sidebar-header"):
                    yield Static("Conversas", id="sidebar-title")
                    with Horizontal(id="sidebar-actions"):
                        yield Button("Nova", id="new-conversation", variant="primary")
                        yield Button("Fechar", id="close-sidebar")
                yield VerticalScroll(id="conversation-list")
            with Container(id="shell"):
                with Horizontal(id="toolbar"):
                    yield Button("Historico", id="toggle-sidebar")
                    yield Static("Nova conversa", id="active-conversation-label")
                yield VerticalScroll(id="history")
                with Container(id="composer"):
                    yield CommandMenu()
                    yield ChatInput(placeholder=DEFAULT_INPUT_PLACEHOLDER, id="chat-input")
        yield Footer()

    async def on_mount(self) -> None:
        self.title = "ChatGPT Obsidian TUI"
        self.sub_title = self.config.openai_model
        await self._initialize_conversations()
        self.query_one("#chat-input", ChatInput).focus()

    async def on_resize(self, _: events.Resize) -> None:
        if self.active_conversation_id is None:
            return
        await self._refresh_conversation_list(fetch=False)
        self._update_active_conversation_label()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        raw_input = event.value
        raw_value = raw_input.strip()

        if not raw_value:
            return

        if self._busy:
            self.notify("Aguarde a operacao atual terminar.", severity="warning")
            self._set_input_value(raw_input, from_history=False)
            return

        self._set_input_value("", from_history=False)
        self._refresh_command_menu("")
        self._reset_input_history_navigation()

        if raw_value.startswith("/"):
            await self._run_command(raw_value[1:].strip())
            return

        await self._handle_user_message(raw_value)

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id or ""

        if button_id == "toggle-sidebar":
            self._toggle_sidebar()
            return

        if button_id == "close-sidebar":
            self._hide_sidebar()
            return

        if button_id == "new-conversation":
            if self._busy:
                self.notify("Aguarde a operacao atual terminar.", severity="warning")
                return
            if self._active_conversation_is_empty():
                self.notify(
                    "Use a conversa atual antes de criar uma nova.",
                    severity="warning",
                )
                return
            await self._create_new_conversation()
            return

        if button_id.startswith("conversation-"):
            if self._busy:
                self.notify("Aguarde a operacao atual terminar.", severity="warning")
                return
            conversation_id = int(button_id.removeprefix("conversation-"))
            await self._load_conversation(conversation_id)

    def on_input_changed(self, event: Input.Changed) -> None:
        self._refresh_command_menu(event.value)
        if self._ignore_input_change_once:
            self._ignore_input_change_once = False
            return
        if self._input_history_cursor is not None:
            self._input_history_cursor = None
            self._input_history_draft = event.value

    def on_chat_input_history_previous_requested(
        self,
        _: ChatInput.HistoryPreviousRequested,
    ) -> None:
        self._navigate_input_history(-1)

    def on_chat_input_history_next_requested(
        self,
        _: ChatInput.HistoryNextRequested,
    ) -> None:
        self._navigate_input_history(1)

    async def _initialize_conversations(self) -> None:
        summaries = await asyncio.to_thread(self.history_store.list_conversations)

        if summaries:
            await self._load_conversation(summaries[0].id)
            return

        await self._create_new_conversation()

    async def _create_new_conversation(self) -> None:
        summary = await asyncio.to_thread(self.history_store.create_conversation)
        await self._load_conversation(summary.id)

    async def _load_conversation(self, conversation_id: int) -> None:
        summary = await asyncio.to_thread(self.history_store.get_conversation, conversation_id)
        if summary is None:
            self.notify("Conversa nao encontrada.", severity="warning")
            return

        stored_messages = await asyncio.to_thread(
            self.history_store.load_messages,
            conversation_id,
        )

        self.active_conversation_id = conversation_id
        self.active_conversation_title = summary.title
        self.messages = [
            ChatMessage(role=message.role, content=message.content)
            for message in stored_messages
            if message.role in {"user", "assistant"}
        ]
        self.last_assistant_response = next(
            (message.content for message in reversed(self.messages) if message.role == "assistant"),
            None,
        )
        self._refresh_input_history_cache()
        self._reset_input_history_navigation()
        self._set_input_value("", from_history=False)
        self._update_active_conversation_label()

        await self._render_active_conversation()
        await self._refresh_conversation_list()

    async def _refresh_conversation_list(self, *, fetch: bool = True) -> None:
        sidebar_list = self.query_one("#conversation-list", VerticalScroll)
        await self._clear_children(sidebar_list)

        if fetch:
            self._conversation_summaries = await asyncio.to_thread(
                self.history_store.list_conversations
            )

        for summary in self._conversation_summaries:
            label = self._format_conversation_label(summary)
            classes = "conversation-item"
            if summary.id == self.active_conversation_id:
                classes = f"{classes} active"
            await sidebar_list.mount(
                Button(
                    label,
                    id=f"conversation-{summary.id}",
                    classes=classes,
                )
            )

    def _format_conversation_label(self, summary: ConversationSummary) -> str:
        max_width = self._sidebar_title_width()
        title = truncate_text(summary.title, max_width)
        preview = summary.last_message_preview or "Sem mensagens ainda."
        preview = truncate_text(normalize_preview(preview), max_width)
        return f"{title}\n{preview}"

    async def _render_active_conversation(self) -> None:
        history = self.query_one("#history", VerticalScroll)
        await self._clear_children(history)

        if not self.messages:
            await history.mount(
                MessageBubble(
                    "system",
                    "Nova conversa pronta. Digite uma mensagem ou use `/` para abrir os comandos.",
                )
            )
            history.scroll_end(animate=False)
            return

        for message in self.messages:
            await history.mount(MessageBubble(message.role, message.content))
        history.scroll_end(animate=False)

    async def _run_command(self, query: str) -> None:
        if self._busy:
            self.notify("Aguarde a operacao atual terminar.", severity="warning")
            return

        try:
            await self.command_registry.execute(query)
        except KeyError:
            self.notify("Comando nao encontrado.", severity="warning")
        except Exception as exc:
            await self._append_transient_message(
                "system",
                f"Falha ao executar o comando.\n\n```text\n{exc}\n```",
            )
            self.notify("Falha ao executar o comando.", severity="error")

    async def _handle_user_message(self, user_text: str) -> None:
        if self.active_conversation_id is None:
            await self._create_new_conversation()

        conversation_id = self.active_conversation_id
        if conversation_id is None:
            raise RuntimeError("No active conversation available.")

        self.messages.append(ChatMessage(role="user", content=user_text))
        await asyncio.to_thread(
            self.history_store.append_message,
            conversation_id,
            "user",
            user_text,
        )
        self._refresh_input_history_cache()
        await self._append_message("user", user_text)
        await self._refresh_conversation_list()

        self._set_busy(True, "Consultando OpenAI...")
        try:
            assistant_text = await asyncio.to_thread(
                self.openai_client.generate_reply,
                self._conversation_for_model(),
            )
        except Exception as exc:
            await self._append_transient_message(
                "system",
                f"Falha ao consultar a OpenAI.\n\n```text\n{exc}\n```",
            )
            self.notify("Falha ao consultar a OpenAI.", severity="error")
            return
        finally:
            self._set_busy(False)

        self.messages.append(ChatMessage(role="assistant", content=assistant_text))
        self.last_assistant_response = assistant_text
        await asyncio.to_thread(
            self.history_store.append_message,
            conversation_id,
            "assistant",
            assistant_text,
        )
        await self._append_message("assistant", assistant_text)
        await self._refresh_conversation_metadata()
        await self._maybe_generate_conversation_title(user_text, assistant_text)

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
            await self._append_transient_message(
                "system",
                f"Falha ao salvar no Obsidian.\n\n```text\n{exc}\n```",
            )
            self.notify("Falha ao salvar nota no Obsidian.", severity="error")
            return
        finally:
            self._set_busy(False)

        await self._append_transient_message(
            "system",
            f"Nota salva em `{saved_note.relative_path}`.",
        )
        self.notify(f"Nota salva em {saved_note.relative_path}")

    async def action_close_sidebar_command(self) -> None:
        if not self._sidebar_visible:
            self.notify(SIDEBAR_CLOSED_NOTICE)
            return
        self._hide_sidebar()
        self.notify(SIDEBAR_CLOSED_NOTICE)

    async def _refresh_conversation_metadata(self) -> None:
        if self.active_conversation_id is None:
            return

        summary = await asyncio.to_thread(
            self.history_store.get_conversation,
            self.active_conversation_id,
        )
        if summary is None:
            return

        self.active_conversation_title = summary.title
        self._update_active_conversation_label()
        await self._refresh_conversation_list()

    async def _maybe_generate_conversation_title(
        self,
        first_user_message: str,
        first_assistant_response: str,
    ) -> None:
        if len(self.messages) != 2 or self.active_conversation_id is None:
            return

        conversation_id = self.active_conversation_id

        try:
            generated_title = await asyncio.to_thread(
                self.openai_client.generate_conversation_title,
                first_user_message,
                first_assistant_response,
            )
        except Exception:
            generated_title = build_conversation_title(first_user_message)

        normalized_title = build_conversation_title(generated_title)
        await asyncio.to_thread(
            self.history_store.update_conversation_title,
            conversation_id,
            normalized_title,
        )

        if self.active_conversation_id == conversation_id:
            self.active_conversation_title = normalized_title
            self._update_active_conversation_label()
        await self._refresh_conversation_list()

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

    async def _append_transient_message(self, role: str, content: str) -> None:
        await self._append_message(role, content)

    def _set_busy(self, busy: bool, subtitle: str | None = None) -> None:
        self._busy = busy
        input_widget = self.query_one("#chat-input", ChatInput)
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

    def _toggle_sidebar(self) -> None:
        if self._sidebar_visible:
            self._hide_sidebar()
            return
        self._show_sidebar()

    def _hide_sidebar(self) -> None:
        if not self._sidebar_visible:
            return
        self._sidebar_visible = False
        self.query_one("#sidebar", Container).add_class("hidden")

    def _show_sidebar(self) -> None:
        if self._sidebar_visible:
            return
        self._sidebar_visible = True
        self.query_one("#sidebar", Container).remove_class("hidden")
        self._update_active_conversation_label()

    def _navigate_input_history(self, direction: int) -> None:
        if not self._input_history_values:
            return

        if direction < 0:
            if self._input_history_cursor is None:
                current_value = self.query_one("#chat-input", ChatInput).value
                self._input_history_draft = current_value
                self._input_history_cursor = len(self._input_history_values) - 1
            elif self._input_history_cursor > 0:
                self._input_history_cursor -= 1
        else:
            if self._input_history_cursor is None:
                return
            if self._input_history_cursor < len(self._input_history_values) - 1:
                self._input_history_cursor += 1
            else:
                self._input_history_cursor = None
                self._set_input_value(self._input_history_draft, from_history=True)
                return

        if self._input_history_cursor is None:
            return

        value = self._input_history_values[self._input_history_cursor]
        self._set_input_value(value, from_history=True)

    def _refresh_input_history_cache(self) -> None:
        self._input_history_values = [
            message.content
            for message in self.messages
            if message.role == "user"
        ]

    def _reset_input_history_navigation(self) -> None:
        self._input_history_cursor = None
        self._input_history_draft = ""

    def _set_input_value(self, value: str, *, from_history: bool) -> None:
        input_widget = self.query_one("#chat-input", ChatInput)
        self._ignore_input_change_once = from_history
        input_widget.value = value
        if hasattr(input_widget, "cursor_position"):
            input_widget.cursor_position = len(value)

    def _active_conversation_is_empty(self) -> bool:
        return len(self.messages) == 0

    def _update_active_conversation_label(self) -> None:
        label = self.query_one("#active-conversation-label", Static)
        label.update(truncate_text(self.active_conversation_title, self._toolbar_title_width()))

    def _sidebar_title_width(self) -> int:
        sidebar_list = self.query_one("#conversation-list", VerticalScroll)
        width = getattr(sidebar_list.size, "width", 0)
        return max(14, width - 6) if width else 26

    def _toolbar_title_width(self) -> int:
        label = self.query_one("#active-conversation-label", Static)
        width = getattr(label.size, "width", 0)
        return max(16, width - 2) if width else 36

    async def _clear_children(self, widget: object) -> None:
        remove_children = getattr(widget, "remove_children", None)
        if callable(remove_children):
            result = remove_children()
            if inspect.isawaitable(result):
                await result
            return

        for child in list(getattr(widget, "children", [])):
            result = child.remove()
            if inspect.isawaitable(result):
                await result


def truncate_text(text: str, max_length: int) -> str:
    normalized = " ".join(text.split())
    if max_length <= 1:
        return normalized[:max_length]
    if len(normalized) <= max_length:
        return normalized
    return f"{normalized[: max_length - 1].rstrip()}…"
