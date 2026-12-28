import asyncio
import os
import re
import time

import discord
import dotenv
from discord.ext import commands

from .log import log_error

dotenv.load_dotenv()

user_supporter_env = os.getenv("USER_SUPPORTER_SKU_ID", "0")
try:
    USER_SUPPORTER_SKU_ID = int(user_supporter_env if user_supporter_env != "" else 0)
except ValueError:
    USER_SUPPORTER_SKU_ID = 0


SUPPORTER_BADGE = "💎"
SUPPORTER_COLOR = 0x55ACEE
SUPPORTER_CACHE_TTL = 300.0

_supporter_cache_ids: set[int] | None = None
_supporter_cache_at: float = 0.0
_supporter_cache_lock: asyncio.Lock | None = None


def parse_dev_supporter_ids(raw: str | None) -> frozenset[int]:
    ids: set[int] = set()
    for token in re.split(r"[\s,]+", raw or ""):
        if token.isascii() and token.isdigit():
            uid = int(token)
            if uid > 0:
                ids.add(uid)
    return frozenset(ids)


DEV_SUPPORTER_IDS = parse_dev_supporter_ids(os.getenv("DEV_SUPPORTER_IDS"))


def is_supporter_enabled() -> bool:
    return bool(USER_SUPPORTER_SKU_ID or DEV_SUPPORTER_IDS)


async def is_ctx_supporter(ctx: discord.Interaction) -> bool:
    if ctx.user.id in DEV_SUPPORTER_IDS:
        return True

    if not USER_SUPPORTER_SKU_ID:
        return False

    for entitlement in ctx.entitlements:
        if entitlement.sku_id == USER_SUPPORTER_SKU_ID and not entitlement.deleted and not entitlement.is_expired():
            if _supporter_cache_ids is not None and (time.monotonic() - _supporter_cache_at) < SUPPORTER_CACHE_TTL:
                _supporter_cache_ids.add(ctx.user.id)
            return True

    return False


async def get_supporter_ids(bot) -> set[int]:
    global _supporter_cache_ids, _supporter_cache_at, _supporter_cache_lock

    if not is_supporter_enabled():
        return set()

    if not USER_SUPPORTER_SKU_ID:
        return set(DEV_SUPPORTER_IDS)

    if _supporter_cache_lock is None:
        _supporter_cache_lock = asyncio.Lock()

    async with _supporter_cache_lock:
        now = time.monotonic()
        if _supporter_cache_ids is not None and (now - _supporter_cache_at) < SUPPORTER_CACHE_TTL:
            return set(_supporter_cache_ids)

        try:
            ids = await fetch_supporter_ids(bot)
        except (discord.Forbidden, discord.HTTPException) as err:
            await log_error(bot, f"Failed to refresh supporter ID cache: {err}")
            if _supporter_cache_ids is not None:
                return set(_supporter_cache_ids)
            return set(DEV_SUPPORTER_IDS)

        _supporter_cache_ids = set(ids)
        _supporter_cache_at = time.monotonic()
        return set(_supporter_cache_ids)


async def is_user_supporter(bot, user_id: int | None) -> bool:
    if not user_id:
        return False

    if user_id in DEV_SUPPORTER_IDS:
        return True

    return user_id in (await get_supporter_ids(bot))


async def fetch_supporter_ids(bot, *, include_dev: bool = True) -> set[int]:
    ids = set(DEV_SUPPORTER_IDS) if include_dev else set()

    if not USER_SUPPORTER_SKU_ID:
        return ids

    sku = discord.Object(id=USER_SUPPORTER_SKU_ID)

    async for entitlement in bot.entitlements(limit=None, skus=[sku], exclude_ended=True):
        if entitlement.deleted or entitlement.is_expired():
            continue

        if entitlement.user_id is not None:
            ids.add(entitlement.user_id)

    return ids


async def grant_dev_entitlements(bot: commands.Bot) -> None:
    if not USER_SUPPORTER_SKU_ID:
        return

    owner_ids: set[int] = set()
    if bot.owner_id:
        owner_ids.add(bot.owner_id)
    if bot.owner_ids:
        owner_ids.update(bot.owner_ids)

    try:
        app_info = await bot.application_info()
    except (discord.Forbidden, discord.HTTPException) as err:
        await log_error(bot, f"Failed to fetch application info for owner entitlements: {err}")
        if not owner_ids:
            return
    else:
        if app_info.team:
            owner_ids.update(member.id for member in app_info.team.members)
        elif app_info.owner:
            owner_ids.add(app_info.owner.id)

    if not owner_ids:
        return

    try:
        entitled = await fetch_supporter_ids(bot, include_dev=False)
    except (discord.Forbidden, discord.HTTPException) as err:
        await log_error(bot, f"Failed to fetch supporter entitlements: {err}")
        return

    sku_obj = discord.Object(id=USER_SUPPORTER_SKU_ID)

    for uid in owner_ids:
        if uid in entitled:
            continue

        try:
            db_user = await bot.api.get_user(uid)
        except Exception as err:  # noqa: BLE001
            await log_error(bot, f"Failed to check DB user {uid} for owner entitlements: {err}")
            continue
        if db_user is None:
            continue

        try:
            await bot.create_entitlement(sku_obj, discord.Object(id=uid), discord.EntitlementOwnerType.user)
        except (discord.Forbidden, discord.HTTPException) as err:
            await log_error(bot, f"Failed to grant dev entitlement to {uid}: {err}")
