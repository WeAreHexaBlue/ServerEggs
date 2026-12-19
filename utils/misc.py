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
    if channel is None:
        return False
    if hasattr(channel, "is_nsfw"):
        return bool(channel.is_nsfw())
    parent = getattr(channel, "parent", None)
    if parent is not None and hasattr(parent, "is_nsfw"):
        return bool(parent.is_nsfw())
    return False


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


def default_channel_rating(guild, channel) -> Rating:
    allowed = channel_ratings(guild, channel)
    if not allowed:
        return Rating.SAFE

    channel_id = getattr(channel, "id", None)
    parent_id = getattr(channel, "parent_id", None)
    if guild is not None:
        overrides = getattr(guild, "channel_ratings", None) or {}
        for candidate_id in (channel_id, parent_id):
            if candidate_id is None:
                continue
            for key, rating in (
                ("safe", Rating.SAFE),
                ("questionable", Rating.QUESTIONABLE),
                ("explicit", Rating.EXPLICIT),
            ):
                if candidate_id in overrides.get(key, []) and rating in allowed:
                    return rating

    if Rating.SAFE in allowed:
        return Rating.SAFE

    return allowed[0]


def modal_rating_options(
    guild,
    channel,
    *,
    current_rating: Rating | None = None,
) -> tuple[list[Rating], Rating]:
    order = (Rating.SAFE, Rating.QUESTIONABLE, Rating.EXPLICIT)
    allowed_set = set(channel_ratings(guild, channel))
    allowed = [r for r in order if r in allowed_set] or [Rating.SAFE]

    if current_rating is not None:
        coerced = coerce_rating(current_rating)
        if coerced not in allowed:
            allowed_set = set(allowed) | {coerced}
            allowed = [r for r in order if r in allowed_set]
        return allowed, coerced

    return allowed, default_channel_rating(guild, channel)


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
