import asyncio
import datetime
import random

import discord
from discord import app_commands as app
from discord.ext import commands, tasks

import utils
import views
from schema import Egg, User

DAILY_BATCH_SIZE = 20


class Premium(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.send_daily_eggs.start()

    async def cog_unload(self):
        self.send_daily_eggs.cancel()

    def lines_for(self, user: User) -> dict:
        return utils.pick_locale(self.bot.locales, user.lang or "en")["lines"]

    @staticmethod
    def build_daily_intro(
        myloc: dict,
        status: dict,
        *,
        is_dm: bool = False,
        freezes_consumed: int = 0,
        is_milestone: bool = False,
        rerolled_from: int | None = None,
        locale: str | None = None,
    ) -> str:
        return views.build_daily_intro(
            myloc,
            status,
            is_dm=is_dm,
            freezes_consumed=freezes_consumed,
            is_milestone=is_milestone,
            rerolled_from=rerolled_from,
            locale=locale,
        )

    @app.command(name="daily", description="daily_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def daily(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "premium/daily")
        is_supporter = await utils.is_ctx_supporter(ctx)
        guild_id = ctx.guild.id if ctx.guild else None
        is_nsfw = utils.channel_is_nsfw(ctx.channel)

        payload = await self.bot.api.claim_daily_egg(
            ctx.user.id,
            is_supporter=is_supporter,
            guild_id=guild_id,
            is_nsfw=is_nsfw,
            source="command",
        )
        status = payload.get("status") or {}

        if payload.get("already_claimed"):
            reset_ts = views.daily_reset_unix(status.get("next_reset_at")) or int(
                datetime.datetime.now(tz=datetime.UTC).timestamp()
            )
            egg_id = status.get("daily_egg_id")
            if egg_id is not None:
                msg = myloc["already_claimed"].format(
                    egg_id=egg_id,
                    streak=int(status.get("streak") or 0),
                    ts=reset_ts,
                )
            else:
                msg = myloc["already_claimed_no_egg"].format(
                    streak=int(status.get("streak") or 0),
                    ts=reset_ts,
                )
            try:
                await ctx.delete_original_response()
            except discord.HTTPException:
                pass
            await ctx.followup.send(
                view=views.DailyAlreadyClaimedView(
                    msg,
                    owner_id=ctx.user.id,
                    day=status.get("today_utc") or datetime.datetime.now(tz=datetime.UTC).strftime("%Y-%m-%d"),
                    reroll_label=myloc["reroll_button"],
                    can_reroll=bool(status.get("can_reroll")),
                ),
                ephemeral=True,
            )
            return

        egg_data = payload.get("egg")
        if not egg_data:
            try:
                await ctx.delete_original_response()
            except discord.HTTPException:
                pass
            await ctx.followup.send(myloc["no_eggs"], ephemeral=True)
            return

        egg = Egg.from_api(egg_data)
        collected = bool(payload.get("collected", False))
        guild = await self.bot.api.get_guild(ctx.guild.id) if ctx.guild else None
        creator = await utils.get_or_fetch_user(self.bot, egg.creator_id)
        intro = self.build_daily_intro(
            myloc,
            status,
            is_dm=ctx.guild is None,
            freezes_consumed=int(payload.get("freezes_consumed") or 0),
            is_milestone=bool(payload.get("is_milestone", False)),
            locale=await self.bot.get_lang(ctx),
        )
        reveal_private = await utils.can_override_user_privacy(self.bot, ctx)

        container, sfile = await utils.get_egg_layout(
            self.bot,
            lines,
            egg,
            creator,
            collected,
            guild=guild,
            include_links=True,
            title=utils.egg_title(egg, myloc["title"].format(egg_id=egg.id)),
            intro=intro,
            reveal_private=reveal_private,
        )

        view = views.DailyEggView(
            self.bot,
            lines,
            egg,
            container,
            owner_id=ctx.user.id,
            day=status.get("today_utc") or datetime.datetime.now(tz=datetime.UTC).strftime("%Y-%m-%d"),
            collected=collected,
            can_reroll=bool(status.get("can_reroll")),
            allow_battle=ctx.guild is not None,
        )
        await ctx.followup.send(
            file=sfile or discord.utils.MISSING,
            view=view,
        )

    async def send_daily_egg(self, dbuser: User, now: datetime.datetime):
        user = await utils.get_or_fetch_user(self.bot, dbuser.id)

        payload = await self.bot.api.claim_daily_egg(
            dbuser.id,
            is_supporter=True,
            source="dm",
        )
        if payload.get("already_claimed"):
            return

        egg_data = payload.get("egg")
        if not egg_data:
            return

        egg = Egg.from_api(egg_data)
        dm_rollback = payload.get("dm_rollback")
        first = bool(
            dm_rollback
            and dm_rollback.get("last_daily_at") is None
            and dm_rollback.get("daily_last_claim_date") is None
        )

        rollback_claim_date = (
            (dm_rollback.get("claim_date") if dm_rollback else None)
            or (payload.get("status") or {}).get("today_utc")
            or now.strftime("%Y-%m-%d")
        )

        if user is None:
            if dm_rollback:
                await self.bot.api.revert_daily_dm(
                    dbuser.id,
                    egg_id=egg.id,
                    mark_dm_attempted=True,
                    previous=dm_rollback,
                    claim_date=rollback_claim_date,
                )
            return

        try:
            collected = bool(payload.get("collected", False))
            status = payload.get("status") or {}

            lines = self.bot.resolved_lines(dbuser.lang or "en")
            myloc = self.bot.get_lines("premium/daily", lines)

            creator = await utils.get_or_fetch_user(self.bot, egg.creator_id)
            intro = self.build_daily_intro(
                myloc,
                status,
                is_dm=True,
                freezes_consumed=int(payload.get("freezes_consumed") or 0),
                is_milestone=bool(payload.get("is_milestone", False)),
                locale=dbuser.lang or "en",
            )

            container, sfile = await utils.get_egg_layout(
                self.bot,
                lines,
                egg,
                creator,
                collected,
                guild=None,
                include_links=True,
                title=utils.egg_title(egg, myloc["title"].format(egg_id=egg.id)),
                intro=intro,
            )

            await user.send(
                file=sfile or discord.utils.MISSING,
                view=views.DailyEggView(
                    self.bot,
                    lines,
                    egg,
                    container,
                    owner_id=dbuser.id,
                    day=status.get("today_utc") or now.strftime("%Y-%m-%d"),
                    collected=collected,
                    can_reroll=bool(status.get("can_reroll")),
                    allow_battle=False,
                ),
            )
        except discord.Forbidden as e:
            await utils.log_error(
                self.bot,
                f"Daily Egg DM forbidden for {dbuser.id}: {e} (code {getattr(e, 'code', '?')})",
            )
            if dm_rollback:
                await self.bot.api.revert_daily_dm(
                    dbuser.id,
                    egg_id=egg.id,
                    mark_dm_attempted=True,
                    previous=dm_rollback,
                    claim_date=rollback_claim_date,
                )
            return
        except Exception as e:  # noqa: BLE001
            await utils.log_error(
                self.bot,
                f"Daily Egg DM failed for {dbuser.id}: {e} (code {getattr(e, 'code', '?')})",
            )
            if dm_rollback:
                await self.bot.api.revert_daily_dm(
                    dbuser.id,
                    egg_id=egg.id,
                    mark_dm_attempted=False,
                    previous=dm_rollback,
                    claim_date=rollback_claim_date,
                )
            return
        else:
            if first and not dbuser.allow_explicit_dms:
                try:
                    await user.send(view=views.ExplicitConsentView(self.bot, lines))
                except Exception as e:  # noqa: BLE001
                    await utils.log_error(self.bot, f"Explicit consent view failed for {dbuser.id}: {e}")

    @tasks.loop(minutes=10)
    async def send_daily_eggs(self):
        try:
            if not utils.is_supporter_enabled():
                return

            try:
                supporter_ids = await utils.get_supporter_ids(self.bot)
            except (discord.HTTPException, discord.Forbidden) as e:
                await utils.log_error(self.bot, f"Supporter entitlement fetch failed: {e}")
                return

            if not supporter_ids:
                return

            now = datetime.datetime.now(tz=datetime.UTC)
            due = await self.bot.api.get_due_daily_users(list(supporter_ids), limit=DAILY_BATCH_SIZE)

            for dbuser in due:
                try:
                    await self.send_daily_egg(dbuser, now)
                except Exception as e:  # noqa: BLE001
                    await utils.log_error(self.bot, f"Daily Egg failed for {dbuser.id}: {e}")

                await asyncio.sleep(random.uniform(1.0, 5.0))
        except Exception as e:  # noqa: BLE001
            await utils.log_error(self.bot, f"Daily Egg loop failed: {e}")

    @send_daily_eggs.before_loop
    async def before_send_daily_eggs(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(Premium(bot))
