import io
import mimetypes
from urllib.parse import urlparse

import aiohttp
import discord

from . import api, log

UPLOAD_LIMIT = 20 * 1024 * 1024

_EXT_KINDS = {
    "gif": "image",
    "png": "image",
    "jpg": "image",
    "jpeg": "image",
    "webp": "image",
    "mp4": "video",
    "webm": "video",
    "mp3": "audio",
    "ogg": "audio",
    "wav": "audio",
    "opus": "audio",
    "m4a": "audio",
}


def get_content_type(file: discord.Attachment | str) -> str | None:
    if isinstance(file, discord.Attachment):
        content_type = file.content_type or ""
    else:
        clean_name = file.split("?")[0].split("#")[0]
        guessed = mimetypes.guess_type(clean_name)[0]
        content_type = guessed if guessed else ""
        if not content_type and "." in clean_name:
            ext = clean_name.rsplit(".", 1)[-1].lower()
            if ext in _EXT_KINDS:
                return _EXT_KINDS[ext]

    if not content_type or not content_type.startswith(("image", "video", "audio")):
        return None

    return content_type.split("/")[0]


async def get_media(egg, bot):
    if egg.media_filename:
        try:
            raw = await bot.api.download_media(egg.media_filename)
        except (api.ApiError, aiohttp.ClientError, TimeoutError) as e:
            await log.log_error(bot, f"ERROR: Failed to fetch media {egg.media_filename}: {e}")
            return None, None, None

        item = discord.MediaGalleryItem(media=f"attachment://{egg.media_filename}")
        return item, discord.File(io.BytesIO(raw), filename=egg.media_filename), None

    if getattr(egg, "attach_link", None) and egg.attach_link.startswith(("http://", "https://")):
        if get_content_type(egg.attach_link) in ("image", "video"):
            return discord.MediaGalleryItem(media=egg.attach_link), None, None

        existing_preview = getattr(egg, "embed_preview", None)
        if (existing_preview is None or getattr(existing_preview, "failed", False)) and getattr(
            bot, "api", None
        ) is not None:
            try:
                refreshed = await bot.api.fetch_egg_preview(egg.id)
                egg.embed_preview = refreshed.embed_preview
            except (api.ApiError, aiohttp.ClientError, TimeoutError):
                pass

        preview = getattr(egg, "embed_preview", None)
        media_url = (preview.direct_media_url or preview.thumbnail_url) if preview else None
        media = (
            discord.MediaGalleryItem(media=media_url)
            if media_url and media_url.startswith(("http://", "https://"))
            else None
        )
        return media, None, (egg.attach_link, preview)

    return None, None, None


def normalize_host(value: str) -> str:
    value = value.strip().lower()

    if "//" in value:
        value = urlparse(value).netloc
    else:
        value = value.split("/")[0]

    return value.split(":")[0].strip(".").removeprefix("www.")
