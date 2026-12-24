import re

import discord

from . import attach

TRAILING_URL_RE = re.compile(r"(?<!\]\()<?(https?://[^\s>]+)>?\s*$")


def truncate(text: str | None, limit: int) -> str | None:
    if text is None or len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    if limit == 1:
        return "…"
    return text[: limit - 1] + "…"


def extract_message_content(
    message: discord.Message,
) -> tuple[str | None, str | None, discord.Attachment | None, str | None]:
    raw_content = (getattr(message, "content", None) or "").strip()
    raw_text = truncate(raw_content, 4000) if raw_content else None

    picked_attachment: discord.Attachment | None = None
    for att in getattr(message, "attachments", ()) or ():
        kind = attach.get_content_type(att)
        size = getattr(att, "size", 0) or 0
        if kind in {"image", "video", "audio"} and size <= attach.UPLOAD_LIMIT:
            picked_attachment = att
            break

    link: str | None = None
    stripped_text = raw_text

    if picked_attachment is None and raw_content:
        match = TRAILING_URL_RE.search(raw_content)
        if match:
            link = match.group(1)
            stripped_part = raw_content[: match.start()].strip()
            stripped_text = truncate(stripped_part, 4000) if stripped_part else None

    return raw_text, stripped_text, picked_attachment, link


def format_eggify_quote(text: str, author_name: str | None, *, limit: int = 4000) -> str:
    clean = (text or "").strip()
    if not clean:
        return ""

    normalized = clean.replace("\r\n", "\n").replace("\r", "\n")
    name = " ".join((author_name or "").split()).strip()
    attribution = f"\n— {discord.utils.escape_markdown(name)}" if name else ""
    quoted = "\n".join(f"> {line}" for line in normalized.split("\n"))

    if attribution:
        body_budget = limit - len(attribution)
        if body_budget <= 0:
            return truncate(quoted, limit) or ""
        if len(quoted) > body_budget:
            quoted = truncate(quoted, body_budget) or ""
        return f"{quoted}{attribution}"

    return truncate(quoted, limit) or ""


def extract_eggify_content(
    message: discord.Message,
) -> tuple[str | None, discord.Attachment | None, str | None, str | None]:
    attachments = tuple(getattr(message, "attachments", ()) or ())
    file: discord.Attachment | None = None
    saw_too_big = False

    for att in attachments:
        kind = attach.get_content_type(att)
        if getattr(att, "content_type", None) and kind in {"image", "video", "audio"}:
            size = getattr(att, "size", 0) or 0
            if size > attach.UPLOAD_LIMIT:
                saw_too_big = True
                continue
            file = att
            break

    if attachments and file is None:
        return None, None, None, "too_big" if saw_too_big else "supported_only"

    raw_content = (getattr(message, "content", None) or "").strip()
    link: str | None = None
    content = raw_content

    if file is None and raw_content:
        url_match = TRAILING_URL_RE.search(raw_content)
        if url_match:
            link = url_match.group(1)
            content = raw_content[: url_match.start()].strip()

    if file is None and link is None and not content:
        return None, None, None, "no_content"

    if file is None and link is None:
        author = getattr(message, "author", None)
        author_name = getattr(author, "display_name", None) or getattr(author, "name", None)
        text = format_eggify_quote(content, author_name, limit=4000)
    else:
        text = truncate(content, 4000) if content else None

    return text, file, link, None


async def egg_delete(bot, egg_id: int, *, actor_id: int, can_manage: bool = False) -> bool:
    return await bot.api.delete_egg(egg_id, actor_id=actor_id, can_manage=can_manage)
