from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


IGNORED_DIRECTORIES = {
    ".git",
    ".obsidian",
    ".venv",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    "node_modules",
}


@dataclass(slots=True)
class VaultTreeOptions:
    max_depth: int = 4
    max_entries_per_directory: int = 12
    max_output_characters: int = 4000


def build_vault_tree(vault_root: Path, options: VaultTreeOptions | None = None) -> str:
    settings = options or VaultTreeOptions()
    lines = ["Vault/"]
    _append_directory(
        root=vault_root.resolve(),
        current=vault_root.resolve(),
        prefix="",
        depth=0,
        lines=lines,
        options=settings,
    )

    tree_text = "\n".join(lines)
    if len(tree_text) <= settings.max_output_characters:
        return tree_text

    truncated_lines: list[str] = []
    current_size = 0
    for line in lines:
        projected = current_size + len(line) + 1
        if projected > settings.max_output_characters:
            truncated_lines.append("... (tree truncated)")
            break
        truncated_lines.append(line)
        current_size = projected

    return "\n".join(truncated_lines)


def _append_directory(
    *,
    root: Path,
    current: Path,
    prefix: str,
    depth: int,
    lines: list[str],
    options: VaultTreeOptions,
) -> None:
    if depth >= options.max_depth:
        return

    children = [child for child in _iter_visible_children(current)][: options.max_entries_per_directory + 1]
    displayed = children[: options.max_entries_per_directory]

    for index, child in enumerate(displayed):
        is_last = index == len(displayed) - 1 and len(children) <= options.max_entries_per_directory
        branch = "└── " if is_last else "├── "
        connector_prefix = "    " if is_last else "│   "

        label = f"{child.name}/" if child.is_dir() else child.name
        lines.append(f"{prefix}{branch}{label}")

        if child.is_dir():
            _append_directory(
                root=root,
                current=child,
                prefix=prefix + connector_prefix,
                depth=depth + 1,
                lines=lines,
                options=options,
            )

    remaining = len(children) - len(displayed)
    if remaining > 0:
        lines.append(f"{prefix}└── ... ({remaining} more items)")


def _iter_visible_children(directory: Path) -> list[Path]:
    children: list[Path] = []
    for child in directory.iterdir():
        if child.name.startswith("."):
            continue
        if child.is_dir():
            if child.name in IGNORED_DIRECTORIES:
                continue
            children.append(child)
            continue

        if child.suffix.lower() != ".md":
            continue
        if child.name.endswith("~") or child.name.startswith("~$"):
            continue
        children.append(child)

    return sorted(children, key=lambda path: (path.is_file(), path.name.lower()))
