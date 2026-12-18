import aiohttp
import discord
from discord import app_commands as app
from discord.ext import commands

from schema import Rating, default_ratings

from . import sku

RATING_CHOICES = [
    app.Choice(name=app.locale_str("rating_safe"), value=Rating.SAFE),
    app.Choice(name=app.locale_str("rating_questionable"), value=Rating.QUESTIONABLE),
    app.Choice(name=app.locale_str("rating_explicit"), value=Rating.EXPLICIT),
]


def recursive_find(path: str, dictionary: dict):
    deconstructed_path = path.split("/", 1)

    inner = dictionary[deconstructed_path[0]]

    if len(deconstructed_path) == 1:
        return inner

    return recursive_find(deconstructed_path[1], inner)


def channel_is_nsfw(channel) -> bool:
    return bool(channel and hasattr(channel, "is_nsfw") and channel.is_nsfw())


def coerce_rating(value):
    if value is None or isinstance(value, Rating):
        return value

    return Rating(value)


def channel_ratings(guild, channel) -> list[Rating]:
    default = default_ratings()

    key = "nsfw" if channel_is_nsfw(channel) else "normal"

    if guild is None:
        return default[key]

    stored = getattr(guild, "ratings", None) or {}

    return stored.get(key, default[key])


async def get_or_fetch_user(bot: commands.Bot, user_id: int | None):
    if not user_id:
        return None

    user = bot.get_user(user_id)

    if user is not None:
        return user

    try:
        return await bot.fetch_user(user_id)
    except (discord.NotFound, discord.HTTPException):
        return None


def http_session(bot: commands.Bot) -> aiohttp.ClientSession:
    session = getattr(bot, "http_session", None)

    if session is None or session.closed:
        session = aiohttp.ClientSession()
        bot.http_session = session

    return session


def format_user_display(user, *, username: str | None = None, user_id: int | None = None) -> str:
    base = f"**{discord.utils.escape_markdown(user.display_name)}**"

    detail = discord.utils.escape_markdown(username) if username else ""
    if user_id is not None:
        detail = f"{detail}, {user_id}" if detail else str(user_id)

    return f"{base} ({detail})" if detail else base


async def beg(myloc: dict, ctx: discord.Interaction, creator_egg_count: int):
    if creator_egg_count <= 0:
        return

    is_supporter = await sku.is_ctx_supporter(ctx)

    line = myloc["beg"] if not is_supporter else myloc["beg_supporter"]

    if (is_supporter and creator_egg_count % 90 == 0) or (not is_supporter and creator_egg_count % 20 == 0):
        try:
            await ctx.user.send(line.format(user=ctx.user.display_name))
        except discord.HTTPException:
            pass
