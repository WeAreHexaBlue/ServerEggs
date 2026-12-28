import os

import discord
from cachetools import TTLCache

_GLOBAL_MOD_CACHE: TTLCache[int, bool] = TTLCache(maxsize=2048, ttl=60)


def developer_guild() -> discord.Object | None:
    raw = os.getenv("DEVELOPER_GUILD_ID")

    if not raw:
        return None

    try:
        return discord.Object(id=int(raw))
    except ValueError:
        return None


def _env_int(name: str) -> int | None:
    raw = os.getenv(name)
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


async def is_global_mod(bot, user_id: int) -> bool:
    cached = _GLOBAL_MOD_CACHE.get(user_id)
    if cached is not None:
        return cached

    dev_guild_id = _env_int("DEVELOPER_GUILD_ID")
    mod_role_id = _env_int("MOD_ROLE_ID")
    if dev_guild_id is None or mod_role_id is None:
        return False

    devguild = bot.get_guild(dev_guild_id)
    if devguild is None:
        return False

    modrole = devguild.get_role(mod_role_id)
    if modrole is None:
        return False

    member = devguild.get_member(user_id)
    if member is None:
        try:
            member = await devguild.fetch_member(user_id)
        except discord.NotFound:
            _GLOBAL_MOD_CACHE[user_id] = False
            return False
        except (discord.Forbidden, discord.HTTPException):
            return False

    result = any(role.id == modrole.id for role in member.roles)
    _GLOBAL_MOD_CACHE[user_id] = result
    return result


async def can_override_user_privacy(bot, ctx: discord.Interaction) -> bool:
    dev_guild_id = _env_int("DEVELOPER_GUILD_ID")
    mod_role_id = _env_int("MOD_ROLE_ID")
    if dev_guild_id is None or mod_role_id is None:
        return False

    if ctx.guild is None or ctx.guild.id != dev_guild_id or ctx.channel is None:
        return False

    if not await is_global_mod(bot, ctx.user.id):
        return False

    base_channel = ctx.channel.parent if isinstance(ctx.channel, discord.Thread) else ctx.channel
    if base_channel is None:
        return False

    mod_role = ctx.guild.get_role(mod_role_id)
    everyone = ctx.guild.default_role
    if mod_role is None or everyone is None:
        return False

    if not (
        base_channel.overwrites_for(everyone).view_channel is False
        and base_channel.overwrites_for(mod_role).view_channel is True
    ):
        return False

    me = ctx.guild.me
    for target, overwrite in base_channel.overwrites.items():
        if overwrite.view_channel is not True:
            continue
        if isinstance(target, discord.Role):
            if target.id == mod_role.id or target.is_bot_managed():
                continue
            return False
        if me is not None and target.id == me.id:
            continue
        return False

    return True
