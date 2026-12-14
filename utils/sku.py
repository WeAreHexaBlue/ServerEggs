import os

import discord
import dotenv
from discord.ext import commands

dotenv.load_dotenv()

user_supporter_env = os.getenv("USER_SUPPORTER_SKU_ID", "0")
try:
    USER_SUPPORTER_SKU_ID = int(user_supporter_env if user_supporter_env != "" else 0)
except ValueError:
    USER_SUPPORTER_SKU_ID = 0


async def is_ctx_supporter(ctx: discord.Interaction) -> bool:
    for entitlement in ctx.entitlements:
        if entitlement.sku_id == USER_SUPPORTER_SKU_ID and not entitlement.deleted and not entitlement.is_expired():
            return True

    return False


async def fetch_supporter_ids(bot) -> set[int]:
    if not USER_SUPPORTER_SKU_ID:
        return set()

    sku = discord.Object(id=USER_SUPPORTER_SKU_ID)

    ids = set()

    async for entitlement in bot.entitlements(limit=None, skus=[sku], exclude_ended=True):
        if entitlement.deleted or entitlement.is_expired():
            continue

        if entitlement.user_id is not None:
            ids.add(entitlement.user_id)

    return ids


async def grant_dev_entitlements(bot: commands.Bot) -> None:
    if not USER_SUPPORTER_SKU_ID:
        return

    try:
        dev_guild_id = int(os.getenv("DEVELOPER_GUILD_ID") or 0)
        dev_role_id = int(os.getenv("DEVELOPER_ROLE_ID") or 0)
    except ValueError:
        return

    if not dev_guild_id or not dev_role_id:
        return

    devguild = bot.get_guild(dev_guild_id)
    if devguild is None:
        return

    role = devguild.get_role(dev_role_id)
    if role is None:
        return

    entitled = await fetch_supporter_ids(bot)
    sku_obj = discord.Object(id=USER_SUPPORTER_SKU_ID)

    for user_id in await bot.api.get_user_ids():
        if user_id in entitled:
            continue

        try:
            member = await devguild.fetch_member(user_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            continue

        if any(r.id == role.id for r in member.roles):
            await bot.create_entitlement(sku_obj, discord.Object(id=user_id), discord.EntitlementOwnerType.user)
