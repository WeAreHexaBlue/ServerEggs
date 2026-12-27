import asyncio
from datetime import datetime

import discord
from discord import app_commands as app
from discord.ext import commands, tasks

import utils
import views
from utils.api import ApiError

AUTO_DROP_BATCH_SIZE = 20


def _iso_to_unix(iso_value: str | None) -> int | None:
    if not iso_value:
        return None
    try:
        return int(datetime.fromisoformat(iso_value.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def _format_booster_list(mentions: list[str], and_template: str) -> str:
    if len(mentions) == 1:
        return mentions[0]
    return and_template.format(items=", ".join(mentions[:-1]), last=mentions[-1])


def _build_auto_drop_header(
    boost_loc: dict,
    lang_code: str,
    *,
    public_booster_ids: list[str],
    private_booster_count: int,
    boost_count: int,
) -> str:
    mentions = [f"<@{uid}>" for uid in public_booster_ids if str(uid).isdigit()]
    if mentions:
        boosters = _format_booster_list(
            mentions,
            boost_loc.get("auto_drop_list_and", "{items} and {last}"),
        )
        if private_booster_count > 0:
            return utils.format_message(
                boost_loc["auto_drop_header_with_private"],
                locale=lang_code,
                boosters=boosters,
                public_count=len(mentions),
                private_count=private_booster_count,
            )
        return utils.format_message(
            boost_loc["auto_drop_header"],
            locale=lang_code,
            boosters=boosters,
            count=len(mentions),
        )

    anon_count = private_booster_count or max(boost_count, 1)
    return utils.format_message(
        boost_loc["auto_drop_header_anonymous"],
        locale=lang_code,
        count=anon_count,
    )


class AutoDropEggView(discord.ui.LayoutView):
    def __init__(
        self,
        bot: commands.Bot,
        lines: dict,
        egg,
        container: discord.ui.Container,
        *,
        header_text: str,
    ):
        super().__init__(timeout=None)
        send_loc = bot.get_lines("eggs/send", lines)
        boost_loc = bot.get_lines("boost", lines)
        self.add_item(
            discord.ui.TextDisplay(
                header_text,
                id=utils.AUTO_DROP_HEADER_COMPONENT_ID,
            )
        )
        self.add_item(container)
        self.add_item(
            discord.ui.ActionRow(
                views.AutoDropCollectButton(egg.id, label=boost_loc["auto_drop_collect_btn"]),
                views.EggVoteButton(egg.id, "up"),
                views.EggVoteButton(egg.id, "down"),
                views.EggBattleButton(egg.id),
                views.EggReportButton(egg.id, send_loc["button"]["report"]),
            )
        )


class Boosts(commands.GroupCog, group_name="boost", group_description="boost_description"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.run_auto_drops.start()

    async def cog_unload(self):
        self.run_auto_drops.cancel()

    def _invalidate_eggboard_cache(self, guild_id: int | None):
        if guild_id is None:
            return
        cog = self.bot.get_cog("Eggboard")
        if cog is not None:
            cog.invalidate_guild(guild_id)

    @app.command(name="boost_status", description="boost_status_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @utils.ratelimit("read")
    async def boost_status(self, ctx: discord.Interaction):
        await ctx.response.defer(ephemeral=True)
        lines, myloc = await self.bot.get_section(ctx, "boost")
        lang = await self.bot.get_lang(ctx)

        is_supporter = await utils.is_ctx_supporter(ctx)
        user_boost = await self.bot.api.get_user_boost(ctx.user.id, is_supporter=is_supporter)
        e = discord.Embed(
            title=myloc["status_title"],
            color=discord.Color(utils.SUPPORTER_COLOR),
        )

        if user_boost:
            gid = int(user_boost["guild_id"])
            cached = self.bot.get_guild(gid)
            gname = discord.utils.escape_markdown(cached.name) if cached else f"Server #{str(gid)[-4:]}"
            is_paused = bool(user_boost.get("paused")) or not is_supporter
            if is_paused:
                value = myloc["your_boost_paused"].format(guild=gname)
            else:
                switch_ts = _iso_to_unix(user_boost.get("can_switch_free_at"))
                switch_note = (
                    myloc["switch_at"].format(ts=switch_ts)
                    if switch_ts and switch_ts > int(datetime.now().timestamp())
                    else myloc["switch_ready"]
                )
                value = utils.format_message(
                    myloc["your_boost_active"],
                    locale=lang,
                    guild=gname,
                    count=int(user_boost.get("guild_boost_count") or 1),
                    tier=user_boost.get("guild_boost_tier", 1),
                    switch_note=switch_note,
                )
            e.add_field(
                name=myloc["your_boost_field"],
                value=value,
                inline=False,
            )
        else:
            e.add_field(
                name=myloc["your_boost_field"],
                value=myloc["your_boost_none"],
                inline=False,
            )

        if ctx.guild is not None:
            gboost = await self.bot.api.get_guild_boost(ctx.guild.id)
            tier = int(gboost.get("boost_tier") or 0)
            count = int(gboost.get("boost_count") or 0)
            mult = gboost.get("rate_limit_multiplier", 1.0)
            emoji = gboost.get("effective_eggboard_emoji") or "🥚"
            interval = gboost.get("effective_auto_drop_interval_hours")
            auto_drop_str = f"{interval}h" if interval else myloc["disabled"]
            e.add_field(
                name=myloc["server_boost_field"],
                value=utils.format_message(
                    myloc["server_boost_summary"],
                    locale=lang,
                    guild=discord.utils.escape_markdown(ctx.guild.name),
                    count=count,
                    tier=tier,
                    mult=f"{mult:g}×",
                    emoji=emoji,
                    auto_drop=auto_drop_str,
                ),
                inline=False,
            )

        utils.brand_embed(e, lines)
        await ctx.followup.send(embed=e, ephemeral=True)

    @app.command(name="boost_set", description="boost_set_description")
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("interact")
    async def boost_set(self, ctx: discord.Interaction):
        await ctx.response.defer(ephemeral=True)
        _, myloc = await self.bot.get_section(ctx, "boost")

        if ctx.guild is None:
            await ctx.followup.send(myloc["guild_only"], ephemeral=True)
            return

        is_supporter = await utils.is_ctx_supporter(ctx)
        if not is_supporter:
            await ctx.followup.send(
                myloc["supporter_required"],
                ephemeral=True,
            )
            return

        current = await self.bot.api.get_user_boost(ctx.user.id, is_supporter=True)
        old_gid = int(current["guild_id"]) if current and current.get("guild_id") else None
        bot_in_old_guild = (
            self.bot.get_guild(old_gid) is not None if old_gid is not None else True
        )

        try:
            res = await self.bot.api.set_user_boost(
                ctx.user.id,
                ctx.guild.id,
                is_supporter=True,
                bot_in_old_guild=bot_in_old_guild,
            )
        except ApiError as err:
            if err.code == "boost_cooldown":
                next_ts = _iso_to_unix(err.data.get("next_switch_at"))
                if next_ts:
                    await ctx.followup.send(
                        myloc["cooldown_ts"].format(ts=next_ts),
                        ephemeral=True,
                    )
                else:
                    await ctx.followup.send(err.message, ephemeral=True)
            elif err.code == "supporter_required":
                await ctx.followup.send(
                    myloc["supporter_required"],
                    ephemeral=True,
                )
            else:
                await ctx.followup.send(err.message, ephemeral=True)
            return

        await self.bot.refresh_guild_boost_tiers()
        self._invalidate_eggboard_cache(ctx.guild.id)
        if old_gid and old_gid != ctx.guild.id:
            self._invalidate_eggboard_cache(old_gid)

        boost = res.get("boost") or {}
        gname = discord.utils.escape_markdown(ctx.guild.name)
        if res.get("already"):
            await ctx.followup.send(myloc["already"].format(guild=gname), ephemeral=True)
            return

        if res.get("unlocked_tier_2"):
            await ctx.followup.send(
                myloc["set_tier_2"].format(
                    guild=gname,
                    count=boost.get("guild_boost_count", 2),
                ),
                ephemeral=True,
            )
            return

        lang = await self.bot.get_lang(ctx)
        await ctx.followup.send(
            utils.format_message(
                myloc["set_success"],
                locale=lang,
                guild=gname,
                count=int(boost.get("guild_boost_count") or 1),
                tier=boost.get("guild_boost_tier", 1),
            ),
            ephemeral=True,
        )

    @app.command(name="boost_remove", description="boost_remove_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @utils.ratelimit("interact")
    async def boost_remove(self, ctx: discord.Interaction):
        await ctx.response.defer(ephemeral=True)
        _, myloc = await self.bot.get_section(ctx, "boost")

        res = await self.bot.api.remove_user_boost(ctx.user.id)
        if not res.get("removed"):
            await ctx.followup.send(myloc["remove_none"], ephemeral=True)
            return

        old_gid = int(res["old_guild_id"]) if res.get("old_guild_id") else None
        await self.bot.refresh_guild_boost_tiers()
        self._invalidate_eggboard_cache(old_gid)

        remaining = int(res.get("old_guild_boost_count") or 0)
        key = "remove_paused" if remaining == 0 else "remove_success"
        lang = await self.bot.get_lang(ctx)
        await ctx.followup.send(
            utils.format_message(
                myloc[key],
                locale=lang,
                count=remaining,
                tier=res.get("old_guild_boost_tier", 0),
            ),
            ephemeral=True,
        )

    async def _send_auto_drop(self, item: dict):
        guild_id = int(item["guild_id"])
        channel_id = int(item["channel_id"])
        boost_tier = int(item.get("boost_tier") or 1)
        lang_code = item.get("lang") or "en"

        guild = self.bot.get_guild(guild_id)
        if guild is None:
            await self.bot.api.mark_auto_drop_sent(guild_id)
            return

        channel = guild.get_channel_or_thread(channel_id)
        if channel is None:
            try:
                channel = await guild.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                await self.bot.api.mark_auto_drop_sent(guild_id)
                return

        perms = channel.permissions_for(guild.me)
        can_send = perms.send_messages_in_threads if isinstance(channel, discord.Thread) else perms.send_messages
        if not (perms.view_channel and can_send and perms.embed_links and perms.attach_files):
            await self.bot.api.mark_auto_drop_sent(guild_id)
            return

        egg, _ = await self.bot.api.random_egg(
            guild_id=guild_id,
            is_nsfw=utils.channel_is_nsfw(channel),
            secret_chance=0.05 if boost_tier >= 2 else 0.02,
        )
        if egg is None:
            await self.bot.api.mark_auto_drop_sent(guild_id)
            return

        guild_cfg = await self.bot.api.get_guild(guild_id)
        creator = await utils.get_or_fetch_user(self.bot, egg.creator_id) if egg.creator_id else None
        lines = utils.resolve_tokens(
            utils.pick_locale(self.bot.locales, lang_code)["lines"],
            utils.token_resolvers(self.bot.locales, lang_code),
        )
        boost_loc = self.bot.get_lines("boost", lines)
        boost_count = int(item.get("boost_count") or boost_tier)
        public_booster_ids = [str(uid) for uid in (item.get("public_booster_ids") or [])]
        private_booster_count = int(item.get("private_booster_count") or 0)
        header_text = _build_auto_drop_header(
            boost_loc,
            lang_code,
            public_booster_ids=public_booster_ids,
            private_booster_count=private_booster_count,
            boost_count=boost_count,
        )
        header_len = len(header_text)
        container, sfile = await utils.get_egg_layout(
            self.bot,
            lines,
            egg,
            creator,
            guild=guild_cfg,
            include_links=True,
            max_total=utils.CV2_TEXT_LIMIT - header_len - 100,
        )
        view = AutoDropEggView(self.bot, lines, egg, container, header_text=header_text)
        send_kwargs: dict = {
            "view": view,
            "allowed_mentions": discord.AllowedMentions.none(),
        }
        if sfile is not None:
            send_kwargs["file"] = sfile

        try:
            await channel.send(**send_kwargs)
        except (discord.Forbidden, discord.HTTPException) as err:
            await utils.log_error(
                self.bot,
                f"Auto-Drop failed in guild {guild_id} ch {channel_id}: {err}",
            )
        finally:
            await self.bot.api.mark_auto_drop_sent(guild_id)

    @tasks.loop(minutes=5)
    async def run_auto_drops(self):
        try:
            await self.bot.refresh_guild_boost_tiers()
            due = await self.bot.api.get_due_auto_drops(limit=AUTO_DROP_BATCH_SIZE)
            for item in due:
                try:
                    await self._send_auto_drop(item)
                except Exception as err:  # noqa: BLE001
                    await utils.log_error(
                        self.bot,
                        f"Auto-Drop dispatch error for guild {item.get('guild_id')}: {err}",
                    )
                await asyncio.sleep(1.0)
        except Exception as err:  # noqa: BLE001
            await utils.log_error(self.bot, f"Auto-Drop loop failed: {err}")

    @run_auto_drops.before_loop
    async def before_run_auto_drops(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(Boosts(bot))
