import os

import discord
from discord.ext import commands


async def log_error(bot: commands.Bot | None, message: str) -> None:
    if bot is None:
        print(message)
        return

    try:
        logch_id = int(os.getenv("DEVELOPER_LOG_CHANNEL") or 0)
    except ValueError:
        return

    if not logch_id:
        return

    logch = bot.get_channel(logch_id)
    if logch is None:
        try:
            logch = await bot.fetch_channel(logch_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return

    content = f"⚠️ {message}"
    if len(content) > 1950:
        content = content[:1949] + "…"

    try:
        await logch.send(content)
    except discord.HTTPException:
        pass


async def log_long(bot: commands.Bot | None, message: str, *, limit: int = 1900) -> None:
    print(message)

    if len(message) <= limit:
        await log_error(bot, message)
        return

    await log_error(bot, message[:limit] + f"\n… ({len(message) - limit} more characters, see console)")
