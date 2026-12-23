"""Lexical repository path rules shared by the API and read-only scope workers."""

import os


def protected_repository_path_category(path: object, *, case_sensitive: bool | None = None) -> str | None:
    """Classify repository components. Snapshot callers use the observed volume case rule."""
    if not isinstance(path, str):
        return None
    if case_sensitive is None:
        case_sensitive = os.name != "nt"
    for component in path.split("/"):
        name = component if case_sensitive else component.casefold()
        if name in {".git", "node_modules", "secrets"}:
            return name
        if name.startswith(".env"):
            return ".env"
    return None


def is_canonical_repository_path(path: object) -> bool:
    if (
        not isinstance(path, str)
        or not path
        or path != path.strip()
        or "\\" in path
        or path.startswith("/")
        or "*" in path
        or "?" in path
        or any(ord(character) < 32 or ord(character) == 127 for character in path)
    ):
        return False
    components = path.split("/")
    return all(
        component not in {"", ".", ".."} and ":" not in component
        for component in components
    )
