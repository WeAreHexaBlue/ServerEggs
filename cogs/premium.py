import asyncio
import datetime
import random

import discord
from discord.ext import commands, tasks

import utils
import views
from schema import User

DAILY_BATCH_SIZE = 20


class Premium(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.send_daily_eggs.start()

    async def cog_unload(self):
        self.send_daily_eggs.cancel()

    def lines_for(self, user: User) -> dict:
        return utils.pick_locale(self.bot.locales, user.lang or "en")["lines"]

    async def send_daily_egg(self, dbuser: User, now: datetime.datetime):
        first = dbuser.last_daily_at is None

        user = await utils.get_or_fetch_user(self.bot, dbuser.id)

        if user is None:
            await self.bot.api.update_user(dbuser.id, last_daily_at=now)
            return

        egg, collected = await self.bot.api.roll_daily_egg(dbuser.id)

        if egg is None:
            await self.bot.api.update_user(dbuser.id, last_daily_at=now)
            return

        lines = utils.resolve_tokens(
            self.lines_for(dbuser),
            utils.token_resolvers(self.bot.locales, dbuser.lang or "en"),
        )
        myloc = self.bot.get_lines("premium/daily", lines)

        creator = await utils.get_or_fetch_user(self.bot, egg.creator_id)

        container, sfile = await utils.get_egg_layout(
            self.bot,
            lines,
            egg,
            creator,
            collected,
            guild=None,
            include_links=True,
            title=utils.egg_title(egg, myloc["title"].format(egg_id=egg.id)),
            intro=myloc["text"].format(date=now.strftime("%d/%m/%Y")),
        )

        try:
            await user.send(
                file=sfile or discord.utils.MISSING,
                view=views.GetEgg(self.bot, lines, egg, container, collected=collected),
            )
        except discord.Forbidden as e:
            await self.bot.api.update_user(dbuser.id, last_daily_at=now)
            await utils.log_error(self.bot, f"Daily Egg DM forbidden for {dbuser.id}: {e} (code {getattr(e, 'code', '?')})")
            return
        except discord.HTTPException as e:
            await utils.log_error(self.bot, f"Daily Egg DM failed for {dbuser.id}: {e} (code {getattr(e, 'code', '?')})")
            return
        else:
            if first and not dbuser.allow_explicit_dms:
                try:
                    await user.send(view=views.ExplicitConsentView(self.bot, lines))
                except Exception as e:  # noqa: BLE001
                    await utils.log_error(self.bot, f"Explicit consent view failed for {dbuser.id}: {e}")

        await self.bot.api.update_user(dbuser.id, last_daily_at=now)

    @tasks.loop(minutes=10)
    async def send_daily_eggs(self):
        try:
            if not utils.USER_SUPPORTER_SKU_ID:
                return

            try:
                supporter_ids = await utils.fetch_supporter_ids(self.bot)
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
