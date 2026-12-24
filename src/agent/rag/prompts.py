"""Versioned prompt loading."""

import re

from src.agent.settings import PROMPTS_DIR, PROMPT_VERSION

_SECTION_HEADER_PATTERN = re.compile(r"(?m)^\[([A-Z_]+)\]\s*$")


def load_prompts(version: str | None = None) -> tuple[str, str]:
    prompt_dir = PROMPTS_DIR / version if version else PROMPTS_DIR
    system = (prompt_dir / "system.txt").read_text(encoding="utf-8")
    user_template = (prompt_dir / "user_template.txt").read_text(encoding="utf-8")
    return system, user_template


def load_extraction_prompt(version: str = PROMPT_VERSION) -> tuple[str, str, str]:
    prompt_path = PROMPTS_DIR / version / "extraction.txt"
    raw = prompt_path.read_text(encoding="utf-8")
    matches = list(_SECTION_HEADER_PATTERN.finditer(raw))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        name = match.group(1)
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        sections[name] = raw[start:end].strip()

    required = ("SYSTEM", "USER", "RETRY")
    missing = [name for name in required if not sections.get(name)]
    if missing:
        raise ValueError(
            f"Extraction prompt {prompt_path} is missing required section(s): "
            f"{', '.join(missing)}"
        )
    return sections["SYSTEM"], sections["USER"], sections["RETRY"]
