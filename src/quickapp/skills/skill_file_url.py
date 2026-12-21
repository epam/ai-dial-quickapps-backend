from urllib.parse import quote

from quickapp.common.url_classification import skill_root_of_file_url

SKILL_REFERENCE_PREFIX = "skill://"


def is_skill_reference(value: str) -> bool:
    return value.startswith(SKILL_REFERENCE_PREFIX)


def format_skill_reference(skill_name: str, file_path: str) -> str:
    return f"{SKILL_REFERENCE_PREFIX}{skill_name}/{file_path}"


def parse_skill_reference(value: str) -> tuple[str, str] | None:
    """Split ``skill://<name>/<path>`` into ``(name, path)``; ``None`` unless both are non-empty."""
    if not is_skill_reference(value):
        return None
    name, _, path = value[len(SKILL_REFERENCE_PREFIX) :].partition("/")
    if not name or not path:
        return None
    return name, path


def normalize_skill_file_path(file_path: str, skill_name: str) -> str:
    """Strip the decorations a model tends to add around a listed path.

    Only the skill's own ``skill://<name>/`` prefix is dropped; a reference to another
    skill stays as is and fails the inventory check.
    """
    return (
        file_path.strip()
        .removeprefix(f"{SKILL_REFERENCE_PREFIX}{skill_name}/")
        .lstrip("/")
        .removeprefix("./")
    )


def build_skill_file_url(skill_url: str, file_path: str) -> str:
    return f"{skill_url.rstrip('/')}/files/{quote(file_path, safe='/')}"


__all__ = [
    "SKILL_REFERENCE_PREFIX",
    "build_skill_file_url",
    "format_skill_reference",
    "is_skill_reference",
    "normalize_skill_file_path",
    "parse_skill_reference",
    "skill_root_of_file_url",
]
