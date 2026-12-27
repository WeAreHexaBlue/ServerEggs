import asyncio
import random

import discord
from discord.ext import commands, tasks

import utils

NOTIF_BATCH_SIZE = 20


class Notifications(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.dispatch_notifications.start()

    async def cog_unload(self):
        self.dispatch_notifications.cancel()

    @staticmethod
    def format_dm_message(myloc: dict, item: dict, *, locale: str | None = None) -> str:
        kind = item.get("kind") or ""
        egg_id = item.get("egg_id")
        threshold = int(item.get("threshold") or 0)
        template = myloc.get(kind) or myloc["fallback"]
        text = utils.format_message(
            template,
            locale=locale,
            egg_id=egg_id if egg_id is not None else "?",
            count=threshold,
        )
        if egg_id is not None:
            text += f"\n{utils.egg_web_url(int(egg_id))}"
        return text

    async def send_one(self, item: dict):
        notif_id = item["id"]
        user_id = int(item["user_id"])
        user = await utils.get_or_fetch_user(self.bot, user_id)
        if user is None:
            await self.bot.api.mark_notification_dm_result(notif_id, sent=False, failed=True)
            return

        lang_code = item.get("lang") or "en"
        lines = utils.resolve_tokens(
            utils.pick_locale(self.bot.locales, lang_code)["lines"],
            utils.token_resolvers(self.bot.locales, lang_code),
        )
        myloc = self.bot.get_lines("notifications", lines)
        message = self.format_dm_message(myloc, item, locale=lang_code)

        try:
            await user.send(message)
        except discord.Forbidden:
            await self.bot.api.mark_notification_dm_result(notif_id, sent=False, failed=True)
        except discord.HTTPException as err:
            await utils.log_error(
                self.bot,
                f"Milestone notification DM failed for {user_id} ({notif_id}): {err}",
            )
        else:
            await self.bot.api.mark_notification_dm_result(notif_id, sent=True, failed=False)

    @tasks.loop(minutes=2)
    async def dispatch_notifications(self):
        try:
            pending = await self.bot.api.get_pending_dm_notifications(limit=NOTIF_BATCH_SIZE)
            for item in pending:
                try:
                    await self.send_one(item)
                except Exception as err:  # noqa: BLE001
                    await utils.log_error(
                        self.bot,
                        f"Milestone notification dispatch error ({item.get('id')}): {err}",
                    )
                await asyncio.sleep(random.uniform(0.5, 2.0))
        except Exception as err:  # noqa: BLE001
            await utils.log_error(self.bot, f"Notifications loop failed: {err}")

    @dispatch_notifications.before_loop
    async def before_dispatch_notifications(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(Notifications(bot))
