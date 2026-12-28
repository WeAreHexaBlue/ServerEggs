import io
import mimetypes
from urllib.parse import urlparse

import aiohttp
from cachetools import TTLCache
import discord

from . import api, log

UPLOAD_LIMIT = 20 * 1024 * 1024
_failed_preview_cache: TTLCache[int, bool] = TTLCache(500, ttl=300)

_EXT_KINDS = {
    "gif": "image",
    "png": "image",
    "jpg": "image",
    "jpeg": "image",
    "webp": "image",
    "avif": "image",
    "mp4": "video",
    "webm": "video",
    "mov": "video",
    "m4v": "video",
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

    link = getattr(egg, "attach_link", None)
    if link and link.lower().startswith(("http://", "https://")):
        if get_content_type(link) in ("image", "video"):
            return discord.MediaGalleryItem(media=link), None, None

        existing_preview = getattr(egg, "embed_preview", None)
        if (
            (existing_preview is None or getattr(existing_preview, "failed", False))
            and getattr(bot, "api", None) is not None
            and egg.id not in _failed_preview_cache
        ):
            try:
                refreshed = await bot.api.fetch_egg_preview(egg.id)
                egg.embed_preview = refreshed.embed_preview
                if refreshed.embed_preview is None or getattr(refreshed.embed_preview, "failed", False):
                    _failed_preview_cache[egg.id] = True
            except (api.ApiError, aiohttp.ClientError, TimeoutError):
                _failed_preview_cache[egg.id] = True

        preview = getattr(egg, "embed_preview", None)
        media_url = (preview.direct_media_url or preview.thumbnail_url) if preview else None
        media = (
            discord.MediaGalleryItem(media=media_url)
            if media_url and media_url.lower().startswith(("http://", "https://"))
            else None
        )
        return media, None, (link, preview)

    return None, None, None


def normalize_host(value: str) -> str:
    value = value.strip().lower()
    if not value:
        return ""

    candidate = value if "://" in value else f"https://{value.lstrip('/')}"
    try:
        hostname = urlparse(candidate).hostname or ""
    except ValueError:
        return ""

    return hostname.strip(".").removeprefix("www.")
