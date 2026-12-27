import re

MAX_EGG_TAGS = 3
MAX_TAG_LENGTH = 24
_VALID_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")


def normalize_tag(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip().lstrip("#").lower()
    cleaned = re.sub(r"[\s_]+", "-", cleaned)
    cleaned = re.sub(r"[^a-z0-9-]", "", cleaned)
    cleaned = re.sub(r"-+", "-", cleaned).strip("-")
    if not cleaned or len(cleaned) > MAX_TAG_LENGTH:
        return None
    return cleaned if _VALID_TAG_RE.match(cleaned) else None


def parse_and_validate_tags(raw: str | None) -> tuple[list[str], str | None]:
    if raw is None or not raw.strip():
        return [], None
    tokens = [tok.strip() for tok in re.split(r"[\s,]+", raw) if tok.strip()]
    out: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        norm = normalize_tag(token)
        if norm is None:
            return (
                [],
                f'Invalid tag "{token}". Use lowercase letters, numbers, and hyphens (max {MAX_TAG_LENGTH} chars).',
            )
        if norm in seen:
            continue
        seen.add(norm)
        out.append(norm)
    if len(out) > MAX_EGG_TAGS:
        return [], f"An **Egg** can have at most {MAX_EGG_TAGS} tags."
    return out, None
