from __future__ import annotations

from dataclasses import dataclass, field
from typing import Awaitable, Callable, Sequence


AsyncHandler = Callable[[], Awaitable[None]]


@dataclass(slots=True)
class CommandDefinition:
    name: str
    label: str
    description: str
    handler: AsyncHandler
    aliases: tuple[str, ...] = field(default_factory=tuple)

    def matches(self, query: str) -> bool:
        normalized = query.strip().lower()
        if not normalized:
            return True

        candidates = [self.name.lower(), self.label.lower(), *(alias.lower() for alias in self.aliases)]
        return any(
            normalized in candidate or candidate.startswith(normalized)
            for candidate in candidates
        )

    def is_exact_match(self, query: str) -> bool:
        normalized = query.strip().lower()
        if not normalized:
            return False

        exact_candidates = {self.name.lower(), self.label.lower(), *(alias.lower() for alias in self.aliases)}
        return normalized in exact_candidates


class CommandRegistry:
    def __init__(self, commands: Sequence[CommandDefinition]) -> None:
        self._commands = list(commands)

    def list_commands(self) -> list[CommandDefinition]:
        return list(self._commands)

    def filter(self, query: str) -> list[CommandDefinition]:
        return [command for command in self._commands if command.matches(query)]

    def resolve(self, query: str) -> CommandDefinition | None:
        normalized = query.strip()
        if not normalized:
            return self._commands[0] if self._commands else None

        for command in self._commands:
            if command.is_exact_match(normalized):
                return command

        matches = self.filter(normalized)
        return matches[0] if matches else None

    async def execute(self, query: str) -> None:
        command = self.resolve(query)
        if command is None:
            raise KeyError(query)
        await command.handler()


def build_default_registry(
    send_to_obsidian: AsyncHandler,
    close_sidebar: AsyncHandler,
) -> CommandRegistry:
    return CommandRegistry(
        [
            CommandDefinition(
                name="send-last-assistant-response-to-obsidian",
                label="Send last assistant response to Obsidian",
                description="Converte a ultima resposta e salva como nota no vault.",
                aliases=("obsidian", "save", "export"),
                handler=send_to_obsidian,
            ),
            CommandDefinition(
                name="close-conversation-sidebar",
                label="Close conversation sidebar",
                description="Fecha o sidebar com o historico de conversas.",
                aliases=("close sidebar", "hide sidebar", "fechar sidebar", "fechar historico"),
                handler=close_sidebar,
            ),
        ]
    )
