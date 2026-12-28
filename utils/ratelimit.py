import collections
import math
import time

import discord
from discord import app_commands as app

from . import sku


class RateLimited(Exception):
    def __init__(self, retry_after: float, scope: str, tier: str):
        self.retry_after = retry_after
        self.scope = scope
        self.tier = tier
        super().__init__(f"Rate limited ({scope}/{tier}): retry in {retry_after:.1f}s")

LIMITS = {
    "create": {
        "user": {"normal": (3, 300), "supporter": (6, 300)},
        "guild": (10, 300)
    },
    "search": {
        "user": {"normal": (5, 60), "supporter": (10, 60)},
        "guild": (15, 60)
    },
    "battle": {
        "user": {"normal": (3, 60), "supporter": (6, 60)},
        "guild": (10, 60)
    },
    "read": {
        "user": {"normal": (8, 30), "supporter": (16, 30)},
        "guild": (30, 30)
    },
    "interact": {
        "user": {"normal": (5, 15), "supporter": (10, 15)},
        "guild": (20, 15)
    },
    "report": {
        "user": {"normal": (3, 300), "supporter": (6, 300)}, 
        "guild": (10, 300)
    }
}

buckets: collections.OrderedDict[tuple[str, int, str], collections.deque] = collections.OrderedDict()
_last_prune_at: float = 0.0

def prune(key: tuple[str, int, str], window: int, now: float) -> collections.deque:
    dq = buckets.get(key)

    if dq is None:
        return collections.deque()

    cutoff = now - window
    while dq and dq[0] <= cutoff:
        dq.popleft()

    if not dq:
        buckets.pop(key, None)

    return dq


def _prune_stale_buckets(now: float) -> None:
    global _last_prune_at
    if len(buckets) <= 10000:
        return
    if (now - _last_prune_at) < 30.0 and len(buckets) <= 20000:
        return
    _last_prune_at = now
    for key in list(buckets.keys()):
        tier = key[2]
        limits = LIMITS.get(tier)
        if not limits:
            buckets.pop(key, None)
            continue
        window = max(
            limits["user"]["normal"][1],
            limits["user"]["supporter"][1],
            limits["guild"][1],
        )
        prune(key, window, now)
    if len(buckets) > 20000:
        while len(buckets) > 15000:
            buckets.popitem(last=False)

def guild_multiplier_for_tier(tier: int) -> float:
    if tier >= 2:
        return 2.0
    if tier == 1:
        return 1.5
    return 1.0


def _guild_multiplier_for_ctx(ctx: discord.Interaction, guild_id: int | None) -> float:
    if guild_id is None:
        return 1.0
    tiers = getattr(ctx.client, "guild_boost_tiers", None)
    if not isinstance(tiers, dict):
        return 1.0
    return guild_multiplier_for_tier(int(tiers.get(guild_id, 0) or 0))


def check(
    user_id: int,
    guild_id: int | None,
    tier: str,
    is_supporter: bool = False,
    guild_multiplier: float = 1.0,
) -> tuple[bool, float, str]:
    limits = LIMITS[tier]
    now = time.monotonic()

    user_key = ("user", int(user_id), tier)
    user_max, user_window = limits["user"]["normal"] if not is_supporter else limits["user"]["supporter"]
    user_dq = prune(user_key, user_window, now)
    if user_key in buckets:
        buckets.move_to_end(user_key)
    if len(user_dq) >= user_max:
        return False, max(0.0, user_dq[0] + user_window - now), "user"

    if guild_id is not None:
        guild_key = ("guild", int(guild_id), tier)
        base_guild_max, guild_window = limits["guild"]
        guild_max = max(1, math.ceil(base_guild_max * guild_multiplier))
        guild_dq = prune(guild_key, guild_window, now)
        if guild_key in buckets:
            buckets.move_to_end(guild_key)
        if len(guild_dq) >= guild_max:
            return False, max(0.0, guild_dq[0] + guild_window - now), "guild"

    return True, 0.0, ""


def check_and_consume(
    user_id: int,
    guild_id: int | None,
    tier: str,
    is_supporter: bool = False,
    guild_multiplier: float = 1.0,
) -> tuple[bool, float, str]:
    allowed, retry_after, scope = check(
        user_id,
        guild_id,
        tier,
        is_supporter=is_supporter,
        guild_multiplier=guild_multiplier,
    )
    if not allowed:
        return False, retry_after, scope

    now = time.monotonic()
    _prune_stale_buckets(now)
    user_key = ("user", int(user_id), tier)
    user_dq = buckets.setdefault(user_key, collections.deque())
    user_dq.append(now)
    buckets.move_to_end(user_key)
    if guild_id is not None:
        guild_key = ("guild", int(guild_id), tier)
        guild_dq = buckets.setdefault(guild_key, collections.deque())
        guild_dq.append(now)
        buckets.move_to_end(guild_key)
    return True, 0.0, ""

def reset() -> None:
    buckets.clear()

async def is_bypassed(bot, user_id: int) -> bool:
    from .mod import is_global_mod

    try:
        return await is_global_mod(bot, user_id)
    except (discord.DiscordException, TimeoutError):
        return False

def ratelimit_message(retry_after: float) -> str:
    secs = max(1, math.ceil(retry_after))
    return f"You are being **rate-limited**. Try again in **{secs}s**."

async def send_ratelimited(ctx: discord.Interaction, retry_after: float) -> None:
    try:
        _, myloc = await ctx.client.get_section(ctx, "error")
        template = (myloc or {}).get("ratelimited")
    except Exception:  # noqa: BLE001
        template = None

    secs = max(1, math.ceil(retry_after))
    content = template.format(seconds=secs) if template else ratelimit_message(retry_after)

    try:
        if ctx.response.is_done():
            await ctx.followup.send(content=content, ephemeral=True)
        else:
            await ctx.response.send_message(content=content, ephemeral=True)
    except discord.HTTPException:
        pass

async def consume(ctx: discord.Interaction, tier: str) -> tuple[bool, float, str]:
    if await is_bypassed(ctx.client, ctx.user.id):
        return True, 0.0, ""

    guild_id = ctx.guild.id if ctx.guild else None
    return check_and_consume(
        ctx.user.id,
        guild_id,
        tier,
        is_supporter=await sku.is_ctx_supporter(ctx),
        guild_multiplier=_guild_multiplier_for_ctx(ctx, guild_id),
    )

async def ensure_not_ratelimited_peek(ctx: discord.Interaction, tier: str) -> bool:
    if await is_bypassed(ctx.client, ctx.user.id):
        return True

    guild_id = ctx.guild.id if ctx.guild else None
    is_supporter = await sku.is_ctx_supporter(ctx)
    allowed, retry_after, _ = check(
        ctx.user.id,
        guild_id,
        tier,
        is_supporter=is_supporter,
        guild_multiplier=_guild_multiplier_for_ctx(ctx, guild_id),
    )
    if not allowed:
        await send_ratelimited(ctx, retry_after)
        return False

    return True


async def ensure_not_ratelimited(ctx: discord.Interaction, tier: str) -> bool:
    allowed, retry_after, _ = await consume(ctx, tier)

    if not allowed:
        await send_ratelimited(ctx, retry_after)
        return False

    return True

def ratelimit(tier: str):
    async def predicate(ctx: discord.Interaction) -> bool:
        allowed, retry_after, scope = await consume(ctx, tier)

        if not allowed:
            raise RateLimited(retry_after, scope, tier)

        return True

    return app.check(predicate)