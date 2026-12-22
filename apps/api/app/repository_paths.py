"""Lexical repository path rules shared by the API and read-only scope workers."""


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
