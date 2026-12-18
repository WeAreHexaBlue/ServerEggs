import os

import discord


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

    try:
        member = await devguild.fetch_member(user_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return False

    return any(role.id == modrole.id for role in member.roles)
