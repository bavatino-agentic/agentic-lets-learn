"""Versioned and category-learned prompt loading."""

from collections import Counter
import os
from pathlib import Path
import re

from src.agent.settings import PROMPTS_DIR, PROMPT_VERSION

_SECTION_HEADER_PATTERN = re.compile(r"(?m)^\[([A-Z_]+)\]\s*$")
_SAFE_CATEGORY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_LEARNED_START = "<!-- LEARNED_CATEGORY_GUIDANCE_START -->"
_LEARNED_END = "<!-- LEARNED_CATEGORY_GUIDANCE_END -->"
_LEARNED_BLOCK_PATTERN = re.compile(
    rf"\s*{re.escape(_LEARNED_START)}.*?{re.escape(_LEARNED_END)}\s*",
    flags=re.DOTALL,
)
_RECORD_PREFIX_PATTERN = re.compile(r"^([A-Za-z][A-Za-z _-]*?)\s*(\d+)$")
_NUMBERED_HEADING_PATTERN = re.compile(r"^\d+(?:\.\d+)*[.)]?\s+")
_ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_MONTH_PATTERN = re.compile(r"^\d{4}-\d{2}$")


def load_prompts(version: str | None = None) -> tuple[str, str]:
    prompt_dir = PROMPTS_DIR / version if version else PROMPTS_DIR
    system = (prompt_dir / "system.txt").read_text(encoding="utf-8")
    user_template = (prompt_dir / "user_template.txt").read_text(encoding="utf-8")
    return system, user_template


def _parse_extraction_prompt(raw: str, prompt_path: Path) -> tuple[str, str, str]:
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


def category_extraction_prompt_path(
    category: str | None,
    prompts_dir: Path = PROMPTS_DIR,
    version: str = PROMPT_VERSION,
) -> Path | None:
    slug = (category or "").strip().casefold()
    if not slug or not _SAFE_CATEGORY_PATTERN.fullmatch(slug):
        return None
    if slug == "extraction":
        return None
    version_dir = (Path(prompts_dir) / version).resolve()
    candidate = (version_dir / f"{slug}.txt").resolve()
    if candidate.parent != version_dir:
        return None
    return candidate


def _base_extraction_prompt_path(
    version: str = PROMPT_VERSION, prompts_dir: Path = PROMPTS_DIR
) -> Path:
    local_candidate = Path(prompts_dir) / version / "extraction.txt"
    if local_candidate.is_file():
        return local_candidate
    return PROMPTS_DIR / version / "extraction.txt"


def load_extraction_prompt(
    version: str = PROMPT_VERSION,
    category: str | None = None,
    prompts_dir: Path = PROMPTS_DIR,
) -> tuple[str, str, str]:
    if category:
        cat_path = category_extraction_prompt_path(
            category, prompts_dir=prompts_dir, version=version
        )
        if cat_path is not None and cat_path.is_file():
            try:
                raw = cat_path.read_text(encoding="utf-8")
                return _parse_extraction_prompt(raw, cat_path)
            except (OSError, ValueError):
                pass
    prompt_path = _base_extraction_prompt_path(version=version, prompts_dir=prompts_dir)
    raw = prompt_path.read_text(encoding="utf-8")
    return _parse_extraction_prompt(raw, prompt_path)


def build_category_guidance(category: str, approved_records: list[dict]) -> str:
    """Summarize structural extraction conventions from approved records."""
    count = len(approved_records)
    lines = [
        f'Category-specific conventions learned from {count} approved "{category}" record(s):'
    ]

    # record_key conventions
    record_keys = [
        str(rec.get("record_key") or "").strip()
        for rec in approved_records
        if str(rec.get("record_key") or "").strip()
    ]
    if record_keys:
        prefix_counts: Counter[str] = Counter()
        for key in record_keys:
            match = _RECORD_PREFIX_PATTERN.match(key)
            if match:
                prefix_counts[match.group(1).strip()] += 1
        examples = ", ".join(f'"{k}"' for k in list(dict.fromkeys(record_keys))[:5])
        if prefix_counts:
            top_prefix, top_count = prefix_counts.most_common(1)[0]
            if top_count >= 2:
                lines.append(
                    f'- record_key: Follow the "{top_prefix} <number>" convention when the document specifies one (examples: {examples}).'
                )
            else:
                lines.append(
                    f"- record_key: Preserve the document identifier (examples: {examples})."
                )
        else:
            lines.append(
                f"- record_key: Preserve the document identifier (examples: {examples})."
            )

    # effective_date format
    dates = [
        str(rec.get("effective_date") or "").strip()
        for rec in approved_records
        if str(rec.get("effective_date") or "").strip()
    ]
    if not dates:
        lines.append("- effective_date: Set to null when no effective date is printed.")
    elif all(_ISO_DATE_PATTERN.fullmatch(d) for d in dates):
        lines.append("- effective_date: Use YYYY-MM-DD when printed, otherwise null.")
    elif all(_ISO_MONTH_PATTERN.fullmatch(d) for d in dates):
        lines.append("- effective_date: Use YYYY-MM when printed, otherwise null.")
    else:
        lines.append(
            f"- effective_date: Follow approved date style (examples: {', '.join(list(dict.fromkeys(dates))[:3])})."
        )

    # summary convention
    summaries = [str(rec.get("summary") or "").strip() for rec in approved_records]
    non_empty_summaries = [s for s in summaries if s]
    if non_empty_summaries:
        lengths = [len(s) for s in non_empty_summaries]
        min_len, max_len = min(lengths), max(lengths)
        lines.append(
            f"- summary: Include a concise factual summary (approved records typically ~{min_len}-{max_len} characters)."
        )
    else:
        lines.append('- summary: Leave as "" when the document has no overview summary.')

    # sections convention
    section_counts: list[int] = []
    heading_counter: Counter[str] = Counter()
    all_headings: list[str] = []
    numbered_headings = 0
    total_headings = 0
    for rec in approved_records:
        secs = [s for s in (rec.get("sections") or []) if isinstance(s, dict)]
        section_counts.append(len(secs))
        for sec in secs:
            heading = str(sec.get("heading") or "").strip()
            if not heading:
                continue
            total_headings += 1
            if _NUMBERED_HEADING_PATTERN.match(heading):
                numbered_headings += 1
            heading_counter[heading] += 1
            if heading not in all_headings:
                all_headings.append(heading)

    if section_counts:
        min_sec, max_sec = min(section_counts), max(section_counts)
        sec_parts = [f"typical count {min_sec}-{max_sec} section(s)"]
        if total_headings and numbered_headings / total_headings >= 0.4:
            sec_parts.append("preserve numbered section headings")
        recurring = [h for h, c in heading_counter.most_common() if c >= 2]
        sample_headings = (recurring + [h for h in all_headings if h not in recurring])[:8]
        if sample_headings:
            quoted = ", ".join(f'"{h}"' for h in sample_headings)
            sec_parts.append(f"representative headings: {quoted}")
        lines.append(f"- sections: {'; '.join(sec_parts)}.")

    # qa_pairs convention
    qa_lists = [
        [q for q in (rec.get("qa_pairs") or []) if isinstance(q, dict)]
        for rec in approved_records
    ]
    non_empty_qa = [q for q in qa_lists if q]
    if not non_empty_qa:
        lines.append(
            "- qa_pairs: Keep as [] unless the document explicitly contains printed questions."
        )
    else:
        has_answers = sum(
            1 for qlist in non_empty_qa for q in qlist if str(q.get("answer") or "").strip()
        )
        total_qa = sum(len(qlist) for qlist in non_empty_qa)
        if has_answers == 0:
            lines.append(
                '- qa_pairs: Extract printed questions with answer set to "" when no printed answers/choices exist.'
            )
        elif has_answers == total_qa:
            lines.append(
                "- qa_pairs: Extract every printed question together with its printed answer/choices (one choice per line)."
            )
        else:
            lines.append(
                '- qa_pairs: Extract printed questions with printed answers/choices (one choice per line), or "" for open-ended questions.'
            )

    return "\n".join(lines)


def _inject_learned_block(prompt_text: str, learned_block: str) -> str:
    if _LEARNED_START in prompt_text and _LEARNED_END in prompt_text:
        return _LEARNED_BLOCK_PATTERN.sub(
            f"\n\n{learned_block}\n\n", prompt_text, count=1
        ).strip() + "\n"

    retry_match = re.search(r"(?m)^\[RETRY\]\s*$", prompt_text)
    if retry_match:
        before = prompt_text[: retry_match.start()].rstrip()
        after = prompt_text[retry_match.start() :].lstrip()
        return f"{before}\n\n{learned_block}\n\n{after}\n"

    return f"{prompt_text.rstrip()}\n\n{learned_block}\n"


def upsert_category_extraction_prompt(
    category: str,
    approved_records: list[dict],
    prompts_dir: Path = PROMPTS_DIR,
    base_version: str = PROMPT_VERSION,
) -> Path | None:
    """Create or update data/prompts/<base_version>/<category>.txt from approved records."""
    if not approved_records:
        return None
    target = category_extraction_prompt_path(
        category, prompts_dir=prompts_dir, version=base_version
    )
    if target is None:
        return None

    slug = (category or "").strip().casefold()
    guidance = build_category_guidance(slug, approved_records)
    learned_block = f"{_LEARNED_START}\n{guidance}\n{_LEARNED_END}"

    if target.is_file():
        base_text = target.read_text(encoding="utf-8")
    else:
        base_path = _base_extraction_prompt_path(
            version=base_version, prompts_dir=prompts_dir
        )
        base_text = base_path.read_text(encoding="utf-8")

    updated_text = _inject_learned_block(base_text, learned_block)
    _parse_extraction_prompt(updated_text, target)

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(".txt.tmp")
    tmp_path.write_text(updated_text, encoding="utf-8")
    os.replace(tmp_path, target)
    return target
