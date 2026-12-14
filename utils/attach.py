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
        kind = get_content_type(egg.media_filename)

        if kind in ("image", "video"):
            try:
                raw = await bot.api.download_media(egg.media_filename)
            except (api.ApiError, aiohttp.ClientError, TimeoutError) as e:
                await log.log_error(bot, f"ERROR: Failed to fetch media {egg.media_filename}: {e}")
                return None, None, None, None

            item = discord.MediaGalleryItem(media=f"attachment://{egg.media_filename}")
            return item, discord.File(io.BytesIO(raw), filename=egg.media_filename), None, None

        return None, None, egg.media_filename, None
    elif getattr(egg, "attach_link", None) and egg.attach_link.startswith(("http://", "https://")):
        if get_content_type(egg.attach_link) in ("image", "video"):
            return discord.MediaGalleryItem(media=egg.attach_link), None, None, None

        return None, None, None, egg.attach_link

    return None, None, None, None


async def send_extra(ctx: discord.Interaction, bot, media_filename: str | None, link: str | None):
    if not ctx.response.is_done():
        await ctx.response.defer(ephemeral=True)

    extra = None
    if media_filename:
        try:
            raw = await bot.api.download_media(media_filename)
            extra = discord.File(io.BytesIO(raw), filename=media_filename)
        except (api.ApiError, aiohttp.ClientError, TimeoutError) as e:
            await log.log_error(bot, f"ERROR: Failed to fetch extra media {media_filename}: {e}")
            if not link:
                await ctx.followup.send("Failed to fetch extra attachment.", ephemeral=True)
                return

    await ctx.followup.send(
        content=link or discord.utils.MISSING,
        file=extra or discord.utils.MISSING,
        ephemeral=True,
    )


def normalize_host(value: str) -> str:
    value = value.strip().lower()

    if "//" in value:
        value = urlparse(value).netloc
    else:
        value = value.split("/")[0]

    return value.split(":")[0].strip(".").removeprefix("www.")
