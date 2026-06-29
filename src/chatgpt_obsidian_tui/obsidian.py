from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
IGNORED_DIRECTORIES = {
    ".git",
    ".obsidian",
    ".venv",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
}


class ObsidianPathError(ValueError):
    """Raised when a path would escape the configured vault."""


@dataclass(slots=True)
class SavedNote:
    absolute_path: Path
    relative_path: str


def normalize_relative_directory(directory: str | None) -> str:
    if directory is None:
        return ""

    raw = directory.strip().replace("\\", "/")
    if raw in {"", ".", "/"}:
        return ""

    if raw.startswith("~"):
        raise ObsidianPathError("Home-relative paths are not allowed.")

    candidate = Path(raw)
    if candidate.is_absolute():
        raise ObsidianPathError("Absolute paths are not allowed.")

    safe_parts: list[str] = []
    for part in candidate.parts:
        if part in {"", "."}:
            continue
        if part == "..":
            raise ObsidianPathError("Path traversal is not allowed.")
        if part.startswith("~"):
            raise ObsidianPathError("Home-relative paths are not allowed.")
        safe_parts.append(part)

    return Path(*safe_parts).as_posix() if safe_parts else ""


def sanitize_filename(filename: str) -> str:
    cleaned = filename.strip().replace("/", "-").replace("\\", "-")
    cleaned = INVALID_FILENAME_CHARS.sub("-", cleaned).strip(" .")
    if not cleaned:
        cleaned = "chatgpt-note.md"
    if not cleaned.lower().endswith(".md"):
        cleaned = f"{cleaned}.md"
    return cleaned


def resolve_note_path(vault_root: Path, directory: str | None, filename: str) -> Path:
    vault = vault_root.expanduser().resolve()
    safe_directory = normalize_relative_directory(directory)
    safe_filename = sanitize_filename(filename)

    target = (vault / safe_directory / safe_filename).resolve(strict=False)
    ensure_within_vault(vault, target)
    return target


def ensure_within_vault(vault_root: Path, target_path: Path) -> None:
    try:
        target_path.relative_to(vault_root)
    except ValueError as exc:
        raise ObsidianPathError(f"Path escapes the vault: {target_path}") from exc


def ensure_unique_note_path(path: Path) -> Path:
    if not path.exists():
        return path

    counter = 2
    while True:
        candidate = path.with_name(f"{path.stem}-{counter}{path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def directory_exists(vault_root: Path, directory: str | None) -> bool:
    target = (vault_root.resolve() / normalize_relative_directory(directory)).resolve(strict=False)
    ensure_within_vault(vault_root.resolve(), target)
    return target.is_dir()


def create_directory(vault_root: Path, directory: str | None) -> Path:
    target = (vault_root.resolve() / normalize_relative_directory(directory)).resolve(strict=False)
    ensure_within_vault(vault_root.resolve(), target)
    target.mkdir(parents=True, exist_ok=True)
    return target


def list_existing_directories(vault_root: Path) -> list[str]:
    vault = vault_root.resolve()
    directories = [""]

    for root, dirnames, _ in os.walk(vault):
        dirnames[:] = [
            name
            for name in dirnames
            if not name.startswith(".") and name not in IGNORED_DIRECTORIES
        ]
        root_path = Path(root)
        if root_path == vault:
            continue
        relative = root_path.relative_to(vault).as_posix()
        directories.append(relative)

    return sorted(set(directories), key=lambda item: item.lower())


def save_markdown_note(
    vault_root: Path,
    directory: str | None,
    filename: str,
    content: str,
    *,
    create_missing_directory: bool = False,
) -> SavedNote:
    target = resolve_note_path(vault_root, directory, filename)
    parent = target.parent

    if not parent.exists():
        if not create_missing_directory:
            raise FileNotFoundError(f"Directory does not exist: {parent}")
        parent.mkdir(parents=True, exist_ok=True)

    unique_target = ensure_unique_note_path(target)
    unique_target.write_text(content, encoding="utf-8")

    return SavedNote(
        absolute_path=unique_target,
        relative_path=unique_target.relative_to(vault_root.resolve()).as_posix(),
    )
