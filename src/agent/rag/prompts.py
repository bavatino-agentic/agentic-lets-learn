"""Versioned prompt loading."""

from src.agent.settings import PROMPTS_DIR, PROMPT_VERSION


def load_prompts(version: str = PROMPT_VERSION) -> tuple[str, str]:
    prompt_dir = PROMPTS_DIR / version
    system = (prompt_dir / "system.txt").read_text(encoding="utf-8")
    user_template = (prompt_dir / "user_template.txt").read_text(encoding="utf-8")
    return system, user_template
