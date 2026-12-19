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


async def egg_delete(bot, egg_id: int, *, actor_id: int, can_manage: bool = False) -> bool:
    return await bot.api.delete_egg(egg_id, actor_id=actor_id, can_manage=can_manage)
