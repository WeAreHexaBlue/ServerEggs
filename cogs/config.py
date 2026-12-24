import re
from datetime import timedelta

import discord
from discord import app_commands as app
from discord.ext import commands

import utils
from schema import Rating, default_ratings
from utils.api import ApiError

_CUSTOM_EMOJI_RE = re.compile(r"^<a?:[A-Za-z0-9_]{2,32}:(\d{15,22})>$")
_ASCII_WORD_RE = re.compile(r"[A-Za-z0-9]")
_BAD_EMOJI_PUNCT_RE = re.compile(r"[<>\[\]{}()\\/:;,.!?@#$%^&*+=|~`\"']")


class Config(commands.GroupCog, group_name="config", group_description="config_description"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def _invalidate_eggboard_cache(self, guild_id: int | None):
        if guild_id is None:
            return
        cog = self.bot.get_cog("Eggboard")
        if cog is not None:
            cog.invalidate_guild(guild_id)

    async def guild_setting(self, ctx: discord.Interaction, section: str):
        await ctx.response.defer(ephemeral=True)

        lines, myloc = await self.bot.get_section(ctx, f"config/{section}")
        if ctx.guild is None:
            battle_loc = self.bot.get_lines("battles/battle", lines)
            await ctx.followup.send(
                battle_loc.get("guild_only", "This command can only be used in servers."),
                ephemeral=True,
            )
            return None, None
        guild = await self.bot.api.get_guild(ctx.guild.id, ensure=True)

        return myloc, guild

    @app.command(name="lang", description="lang_description")
    @app.rename(code="lang_language")
    @app.describe(code="lang_language_description")
    @app.autocomplete(code=utils.lang_autocomplete)
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @utils.ratelimit("read")
    async def lang(self, ctx: discord.Interaction, code: str):
        await ctx.response.defer(ephemeral=True)

        if code != "" and code not in self.bot.locales:
            _, myloc = await self.bot.get_section(ctx, "config/lang")
            await ctx.followup.send(myloc["invalid"], ephemeral=True)
            return

        if ctx.guild:
            _, myloc = await self.bot.get_section(ctx, "config/lang")

            if code == "":
                await ctx.followup.send(myloc["no_default"], ephemeral=True)
                return

            if not ctx.permissions.manage_guild:
                await ctx.followup.send(myloc["missing_perms"], ephemeral=True)
                return

            cache_key = f"guild_{ctx.guild.id}"
            await self.bot.api.update_guild(ctx.guild.id, lang=code)
            self._invalidate_eggboard_cache(ctx.guild.id)
        else:
            cache_key = f"user_{ctx.user.id}"
            await self.bot.api.update_user(ctx.user.id, lang=code)

        self.bot.lang_cache[cache_key] = code

        _, myloc = await self.bot.get_section(ctx, "config/lang")

        language = (self.bot.locales.get(code) or {}).get("language_name")
        if language is None:
            language = utils.pick_locale(self.bot.locales, ctx.locale.value).get("lang_default", "Server Default")

        await ctx.followup.send(myloc["success"].format(language=language), ephemeral=True)

    @app.command(name="allow-ext-lang", description="allow-ext-lang_description")
    @app.rename(allow="allow-ext-lang_allow")
    @app.describe(allow="allow-ext-lang_allow_description")
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def allow_ext_lang(self, ctx: discord.Interaction, allow: bool):
        myloc, guild = await self.guild_setting(ctx, "allow-ext-lang")
        if myloc is None or guild is None:
            return

        cache_key = f"guild_{ctx.guild.id}_allowextlang"

        if guild.allow_ext_lang == allow:
            self.bot.lang_cache[cache_key] = allow
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        updated = await self.bot.api.update_guild(ctx.guild.id, allow_ext_lang=allow)
        self.bot.lang_cache[cache_key] = updated.allow_ext_lang
        self._invalidate_eggboard_cache(ctx.guild.id)

        await ctx.followup.send(myloc["success_enabled"] if allow else myloc["success_disabled"], ephemeral=True)

    @app.command(name="server-description", description="server-description_description")
    @app.rename(desc="server-description_desc")
    @app.describe(desc="server-description_desc_description")
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def server_description(self, ctx: discord.Interaction, desc: str | None):
        myloc, _guild = await self.guild_setting(ctx, "server-description")
        if myloc is None or _guild is None:
            return

        clean_desc = utils.truncate(desc, 300) or None
        updated = await self.bot.api.update_guild(ctx.guild.id, description=clean_desc)
        self._invalidate_eggboard_cache(ctx.guild.id)

        await ctx.followup.send(
            myloc["success"] + "\n" + updated.description if updated.description else myloc["cleared"],
            ephemeral=True,
        )

    @app.command(name="privacy", description="privacy_description")
    @app.rename(public="privacy_public")
    @app.describe(public="privacy_public_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @utils.ratelimit("read")
    async def privacy(self, ctx: discord.Interaction, public: bool):
        await ctx.response.defer(ephemeral=True)

        _, myloc = await self.bot.get_section(ctx, "config/privacy")

        if ctx.guild:
            if not ctx.permissions.manage_guild:
                await ctx.followup.send(myloc["missing_guild_perms"], ephemeral=True)
                return

            guild = await self.bot.api.get_guild(ctx.guild.id, ensure=True)

            has_invite = bool(guild.invite)

            if (has_invite and public) or (not has_invite and not public):
                await ctx.followup.send(myloc["already"], ephemeral=True)
                return

            invite = None
            if public:
                base_channel = ctx.guild.rules_channel or (ctx.guild.text_channels[0] if ctx.guild.text_channels else None)

                if base_channel is None:
                    await ctx.followup.send(myloc["missing_invite_perms"], ephemeral=True)
                    return

                try:
                    inviteobj = await base_channel.create_invite()
                    invite = inviteobj.url
                except (discord.Forbidden, discord.HTTPException):
                    await ctx.followup.send(myloc["missing_invite_perms"], ephemeral=True)
                    return

            await self.bot.api.update_guild(ctx.guild.id, invite=invite)
            self._invalidate_eggboard_cache(ctx.guild.id)
        else:
            user = await self.bot.api.get_user(ctx.user.id, ensure=True)

            if user.public == public:
                await ctx.followup.send(myloc["already"], ephemeral=True)
                return

            await self.bot.api.update_user(ctx.user.id, public=public)

        await ctx.followup.send(
            myloc["success"]["public" if public else "private"]["guild" if ctx.guild else "user"],
            ephemeral=True,
        )

    @app.command(name="log", description="log_description")
    @app.rename(channel="log_channel")
    @app.describe(channel="log_channel_description")
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def log(self, ctx: discord.Interaction, channel: discord.TextChannel | None = None):
        myloc, guild = await self.guild_setting(ctx, "log")
        if myloc is None or guild is None:
            return

        if channel is None:
            if guild.logch is None:
                await ctx.followup.send(myloc["already"], ephemeral=True)
                return
            await self.bot.api.update_guild(ctx.guild.id, logch=None)
            await ctx.followup.send(myloc["cleared"], ephemeral=True)
            return

        if channel.id == guild.logch:
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        perms = channel.permissions_for(ctx.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links and perms.attach_files):
            await ctx.followup.send(myloc["missing_perms"], ephemeral=True)
            return

        await self.bot.api.update_guild(ctx.guild.id, logch=channel.id)

        await ctx.followup.send(myloc["success"].format(channel=channel.mention), ephemeral=True)

    allowed_ratings = app.Group(
        name="allowed-ratings",
        description="allowed-ratings_description",
        allowed_contexts=app.AppCommandContext(guild=True, dm_channel=False, private_channel=False),
    )

    async def set_allowed_ratings(self, ctx: discord.Interaction, group: str, safe: bool | None, questionable: bool | None, explicit: bool | None):
        myloc, guild = await self.guild_setting(ctx, "allowed-ratings")
        if myloc is None or guild is None:
            return

        changes = {
            Rating.SAFE: safe,
            Rating.QUESTIONABLE: questionable,
            Rating.EXPLICIT: explicit,
        }

        if all(value is None for value in changes.values()):
            await ctx.followup.send(myloc["no_changes"], ephemeral=True)
            return

        if group == "normal" and changes[Rating.EXPLICIT]:
            await ctx.followup.send(myloc["no_explicit_in_normal"], ephemeral=True)
            return

        ratings = dict(guild.ratings or default_ratings())
        setting = set(ratings.get(group, []))

        for rating, value in changes.items():
            if value is None:
                continue

            if value:
                setting.add(rating)
            else:
                setting.discard(rating)

        ordered = [rating for rating in (Rating.SAFE, Rating.QUESTIONABLE, Rating.EXPLICIT) if rating in setting]

        if len(ordered) == 0:
            await ctx.followup.send(myloc["at_least_one"], ephemeral=True)
            return

        if ratings.get(group) == ordered:
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        ratings[group] = ordered
        await self.bot.api.update_guild(ctx.guild.id, ratings=ratings)
        self._invalidate_eggboard_cache(ctx.guild.id)

        await ctx.followup.send(myloc["success"], ephemeral=True)

    @allowed_ratings.command(name="allowed-ratings_normal", description="allowed-ratings_normal_description")
    @app.rename(safe="allowed-ratings_normal_s", questionable="allowed-ratings_normal_q", explicit="allowed-ratings_normal_e")
    @app.describe(safe="allowed-ratings_normal_s_description", questionable="allowed-ratings_normal_q_description", explicit="allowed-ratings_normal_e_description")
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def allowed_ratings_normal(self, ctx: discord.Interaction, safe: bool | None, questionable: bool | None, explicit: bool | None):
        await self.set_allowed_ratings(ctx, "normal", safe, questionable, explicit)

    @allowed_ratings.command(name="allowed-ratings_nsfw", description="allowed-ratings_nsfw_description")
    @app.rename(safe="allowed-ratings_nsfw_s", questionable="allowed-ratings_nsfw_q", explicit="allowed-ratings_nsfw_e")
    @app.describe(safe="allowed-ratings_nsfw_s_description", questionable="allowed-ratings_nsfw_q_description", explicit="allowed-ratings_nsfw_e_description")
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def allowed_ratings_nsfw(self, ctx: discord.Interaction, safe: bool | None, questionable: bool | None, explicit: bool | None):
        await self.set_allowed_ratings(ctx, "nsfw", safe, questionable, explicit)

    @app.command(name="join-button", description="join-button_description")
    @app.rename(viewable="join-button_viewable")
    @app.describe(viewable="join-button_viewable_description")
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def join_button(self, ctx: discord.Interaction, viewable: bool):
        myloc, guild = await self.guild_setting(ctx, "join-button")
        if myloc is None or guild is None:
            return

        if guild.view_join_button == viewable:
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        await self.bot.api.update_guild(ctx.guild.id, view_join_button=viewable)
        self._invalidate_eggboard_cache(ctx.guild.id)

        await ctx.followup.send(myloc["success_enabled"] if viewable else myloc["success_disabled"], ephemeral=True)

    @app.command(name="battle-time", description="battle-time_description")
    @app.rename(minutes="battle-time_minutes")
    @app.describe(minutes="battle-time_minutes_description")
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def battle_time(self, ctx: discord.Interaction, minutes: app.Range[int, 1, 1000000]):
        myloc, guild = await self.guild_setting(ctx, "battle-time")
        if myloc is None or guild is None:
            return

        newdelta = timedelta(minutes=minutes)

        if guild.battle_time == newdelta:
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        await self.bot.api.update_guild(ctx.guild.id, battle_time_minutes=minutes)

        await ctx.followup.send(myloc["success"].format(minutes=minutes), ephemeral=True)

    @app.command(name="channel-rating", description="channel-rating_description")
    @app.rename(channel="channel-rating_channel", rating="channel-rating_rating")
    @app.describe(channel="channel-rating_channel_description", rating="channel-rating_rating_description")
    @app.choices(rating=[
        app.Choice(name=app.locale_str("rating_safe"), value=Rating.SAFE),
        app.Choice(name=app.locale_str("rating_questionable"), value=Rating.QUESTIONABLE),
        app.Choice(name=app.locale_str("rating_explicit"), value=Rating.EXPLICIT),
    ])
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def channel_rating(
        self,
        ctx: discord.Interaction,
        channel: discord.TextChannel,
        rating: Rating | None = None,
    ):
        myloc, guild = await self.guild_setting(ctx, "channel-rating")
        if myloc is None or guild is None:
            return

        if rating is None:
            removed = False
            for key in guild.channel_ratings:
                if channel.id in guild.channel_ratings[key]:
                    guild.channel_ratings[key].remove(channel.id)
                    removed = True
            if not removed:
                await ctx.followup.send(myloc["already"], ephemeral=True)
                return
            await self.bot.api.update_guild(ctx.guild.id, channel_ratings=guild.channel_ratings)
            self._invalidate_eggboard_cache(ctx.guild.id)
            await ctx.followup.send(myloc["cleared"].format(channel=channel.mention), ephemeral=True)
            return

        if rating == Rating.EXPLICIT and not utils.channel_is_nsfw(channel):
            await ctx.followup.send(myloc["explicit_requires_nsfw"], ephemeral=True)
            return

        category = rating.value.lower()

        if channel.id in guild.channel_ratings[category]:
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        for key in guild.channel_ratings:
            if channel.id in guild.channel_ratings[key]:
                guild.channel_ratings[key].remove(channel.id)

        guild.channel_ratings[category].append(channel.id)
        await self.bot.api.update_guild(ctx.guild.id, channel_ratings=guild.channel_ratings)
        self._invalidate_eggboard_cache(ctx.guild.id)

        await ctx.followup.send(myloc["success"].format(channel=channel.mention, rating=rating), ephemeral=True)

    eggboard = app.Group(
        name=app.locale_str("eggboard", key="eggboard"),
        description=app.locale_str("Configure the server Eggboard.", key="eggboard_description"),
        allowed_contexts=app.AppCommandContext(guild=True, dm_channel=False, private_channel=False),
    )

    @eggboard.command(
        name=app.locale_str("set", key="eggboard_set"),
        description=app.locale_str("Enable or move the Eggboard to a text channel.", key="eggboard_set_description"),
    )
    @app.rename(
        channel=app.locale_str("channel", key="eggboard_set_channel"),
        threshold=app.locale_str("threshold", key="eggboard_set_threshold"),
    )
    @app.describe(
        channel=app.locale_str("The text channel to post Eggboard Eggs in.", key="eggboard_set_channel_description"),
        threshold=app.locale_str("How many 🥚 reactions a message needs (1-1000).", key="eggboard_set_threshold_description"),
    )
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def eggboard_set(
        self,
        ctx: discord.Interaction,
        channel: discord.TextChannel,
        threshold: app.Range[int, 1, 1000] | None = None,
    ):
        myloc, guild = await self.guild_setting(ctx, "eggboard")
        if myloc is None or guild is None:
            return

        perms = channel.permissions_for(ctx.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links and perms.attach_files):
            await ctx.followup.send(myloc["missing_perms"].format(channel=channel.mention), ephemeral=True)
            return

        if channel.id == guild.eggboard_channel_id and (threshold is None or threshold == guild.eggboard_threshold):
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        fields: dict = {"eggboard_channel_id": channel.id}
        if threshold is not None:
            fields["eggboard_threshold"] = threshold

        updated = await self.bot.api.update_guild(ctx.guild.id, **fields)
        self._invalidate_eggboard_cache(ctx.guild.id)

        await ctx.followup.send(
            myloc["set_success"].format(channel=channel.mention, threshold=updated.eggboard_threshold),
            ephemeral=True,
        )

    @eggboard.command(
        name=app.locale_str("threshold", key="eggboard_threshold"),
        description=app.locale_str("Change how many 🥚 reactions a message needs.", key="eggboard_threshold_description"),
    )
    @app.rename(count=app.locale_str("count", key="eggboard_threshold_count"))
    @app.describe(count=app.locale_str("Number of 🥚 reactions required (1-1000).", key="eggboard_threshold_count_description"))
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def eggboard_threshold(self, ctx: discord.Interaction, count: app.Range[int, 1, 1000]):
        myloc, guild = await self.guild_setting(ctx, "eggboard")
        if myloc is None or guild is None:
            return

        if guild.eggboard_threshold == count:
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        updated = await self.bot.api.update_guild(ctx.guild.id, eggboard_threshold=count)
        self._invalidate_eggboard_cache(ctx.guild.id)

        key = "threshold_success" if updated.eggboard_channel_id else "threshold_success_disabled"
        await ctx.followup.send(myloc[key].format(threshold=updated.eggboard_threshold), ephemeral=True)

    @eggboard.command(
        name=app.locale_str("secret", key="eggboard_secret"),
        description=app.locale_str("Toggle making Eggboard Eggs secret at 2x the threshold.", key="eggboard_secret_description"),
    )
    @app.rename(enabled=app.locale_str("enabled", key="eggboard_secret_enabled"))
    @app.describe(enabled=app.locale_str("Make Eggboard Eggs secret when they reach 2x the reaction threshold.", key="eggboard_secret_enabled_description"))
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def eggboard_secret(self, ctx: discord.Interaction, enabled: bool):
        myloc, guild = await self.guild_setting(ctx, "eggboard")
        if myloc is None or guild is None:
            return

        if guild.eggboard_secret_enabled == enabled:
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        await self.bot.api.update_guild(ctx.guild.id, eggboard_secret_enabled=enabled)
        self._invalidate_eggboard_cache(ctx.guild.id)

        await ctx.followup.send(
            myloc["secret_enabled"] if enabled else myloc["secret_disabled"],
            ephemeral=True,
        )

    @eggboard.command(
        name=app.locale_str("disable", key="eggboard_disable"),
        description=app.locale_str("Disable the Eggboard in this server.", key="eggboard_disable_description"),
    )
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def eggboard_disable(self, ctx: discord.Interaction):
        myloc, guild = await self.guild_setting(ctx, "eggboard")
        if myloc is None or guild is None:
            return

        if guild.eggboard_channel_id is None:
            await ctx.followup.send(myloc["already_disabled"], ephemeral=True)
            return

        await self.bot.api.update_guild(ctx.guild.id, eggboard_channel_id=None)
        self._invalidate_eggboard_cache(ctx.guild.id)

        await ctx.followup.send(myloc["disabled_success"], ephemeral=True)

    @eggboard.command(
        name=app.locale_str("emoji", key="eggboard_emoji"),
        description=app.locale_str("Set a custom Eggboard reaction emoji (Supporter Boost perk).", key="eggboard_emoji_description"),
    )
    @app.rename(emoji=app.locale_str("emoji", key="eggboard_emoji_emoji"))
    @app.describe(emoji=app.locale_str("Unicode emoji or custom server emoji. Leave blank to reset to 🥚.", key="eggboard_emoji_emoji_description"))
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def eggboard_emoji(self, ctx: discord.Interaction, emoji: str | None = None):
        myloc, _ = await self.guild_setting(ctx, "eggboard")
        if myloc is None:
            return
        clean = (emoji or "").strip()

        if not clean or clean.lower() in ("reset", "default", "🥚"):
            await self.bot.api.update_guild(ctx.guild.id, eggboard_emoji=None)
            self._invalidate_eggboard_cache(ctx.guild.id)
            await ctx.followup.send(myloc["emoji_reset"], ephemeral=True)
            return

        custom_match = _CUSTOM_EMOJI_RE.match(clean)
        if custom_match:
            custom_id = int(custom_match.group(1))
            if not any(e.id == custom_id for e in ctx.guild.emojis):
                await ctx.followup.send(myloc["emoji_not_in_guild"], ephemeral=True)
                return
        elif (
            len(clean) > 64
            or len(clean) > 16
            or any(ch.isspace() for ch in clean)
            or _ASCII_WORD_RE.search(clean)
            or _BAD_EMOJI_PUNCT_RE.search(clean)
        ):
            await ctx.followup.send(myloc["emoji_invalid"], ephemeral=True)
            return

        try:
            await self.bot.api.update_guild(ctx.guild.id, eggboard_emoji=clean)
        except ApiError as err:
            if err.code == "boost_required":
                await ctx.followup.send(myloc["emoji_boost_required"], ephemeral=True)
            elif err.code == "invalid_eggboard_emoji":
                await ctx.followup.send(myloc["emoji_invalid"], ephemeral=True)
            else:
                await ctx.followup.send(err.message, ephemeral=True)
            return

        self._invalidate_eggboard_cache(ctx.guild.id)
        await ctx.followup.send(myloc["emoji_success"].format(emoji=clean), ephemeral=True)

    auto_drop = app.Group(
        name=app.locale_str("auto-drop", key="auto_drop"),
        description=app.locale_str("Configure boosted Auto-Drop Eggs.", key="auto_drop_description"),
        allowed_contexts=app.AppCommandContext(guild=True, dm_channel=False, private_channel=False),
    )

    @auto_drop.command(
        name=app.locale_str("set", key="auto_drop_set"),
        description=app.locale_str("Schedule automatic random Eggs (Supporter Boost perk).", key="auto_drop_set_description"),
    )
    @app.rename(
        channel=app.locale_str("channel", key="auto_drop_set_channel"),
        interval=app.locale_str("interval", key="auto_drop_set_interval"),
    )
    @app.describe(
        channel=app.locale_str("The text channel for Auto-Drop Eggs.", key="auto_drop_set_channel_description"),
        interval=app.locale_str("How often to post a random Egg (3h requires Tier 2).", key="auto_drop_set_interval_description"),
    )
    @app.choices(
        interval=[
            app.Choice(name="Every 24 hours", value=24),
            app.Choice(name="Every 12 hours", value=12),
            app.Choice(name="Every 6 hours", value=6),
            app.Choice(name="Every 3 hours (Tier 2)", value=3),
        ]
    )
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def auto_drop_set(
        self,
        ctx: discord.Interaction,
        channel: discord.TextChannel,
        interval: app.Choice[int],
    ):
        myloc, _ = await self.guild_setting(ctx, "auto_drop")
        if myloc is None:
            return

        perms = channel.permissions_for(ctx.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links and perms.attach_files):
            await ctx.followup.send(myloc["missing_perms"].format(channel=channel.mention), ephemeral=True)
            return

        try:
            await self.bot.api.update_guild(
                ctx.guild.id,
                auto_drop_channel_id=channel.id,
                auto_drop_interval_hours=interval.value,
            )
        except ApiError as err:
            if err.code == "boost_required":
                await ctx.followup.send(myloc["boost_required"], ephemeral=True)
            elif err.code == "boost_tier_2_required":
                await ctx.followup.send(myloc["tier_2_required"], ephemeral=True)
            else:
                await ctx.followup.send(err.message, ephemeral=True)
            return

        await ctx.followup.send(
            myloc["set_success"].format(channel=channel.mention, hours=interval.value),
            ephemeral=True,
        )

    @auto_drop.command(
        name=app.locale_str("disable", key="auto_drop_disable"),
        description=app.locale_str("Disable Auto-Drop Eggs in this server.", key="auto_drop_disable_description"),
    )
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def auto_drop_disable(self, ctx: discord.Interaction):
        myloc, _ = await self.guild_setting(ctx, "auto_drop")
        if myloc is None:
            return
        await self.bot.api.update_guild(
            ctx.guild.id,
            auto_drop_channel_id=None,
            auto_drop_interval_hours=None,
        )
        await ctx.followup.send(myloc["disabled_success"], ephemeral=True)

    @app.command(name="notifications", description="notifications_description")
    @app.rename(
        web="notifications_web",
        dm="notifications_dm",
        collections="notifications_collections",
        votes="notifications_votes",
        eggboard_secret="notifications_eggboard_secret",
        battle_wins="notifications_battle_wins",
    )
    @app.describe(
        web="notifications_web_description",
        dm="notifications_dm_description",
        collections="notifications_collections_description",
        votes="notifications_votes_description",
        eggboard_secret="notifications_eggboard_secret_description",
        battle_wins="notifications_battle_wins_description",
    )
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @utils.ratelimit("read")
    async def notifications(
        self,
        ctx: discord.Interaction,
        web: bool | None = None,
        dm: bool | None = None,
        collections: bool | None = None,
        votes: bool | None = None,
        eggboard_secret: bool | None = None,
        battle_wins: bool | None = None,
    ):
        await ctx.response.defer(ephemeral=True)
        _, myloc = await self.bot.get_section(ctx, "config/notifications")

        patch = {}
        if web is not None:
            patch["notify_web"] = web
        if dm is not None:
            patch["notify_dm"] = dm
        if collections is not None:
            patch["notify_collections"] = collections
        if votes is not None:
            patch["notify_votes"] = votes
        if eggboard_secret is not None:
            patch["notify_eggboard_secret"] = eggboard_secret
        if battle_wins is not None:
            patch["notify_battle_wins"] = battle_wins

        if patch:
            user = await self.bot.api.update_user(ctx.user.id, **patch)
        else:
            user = await self.bot.api.get_user(ctx.user.id, ensure=True)

        on_lbl = myloc["on"]
        off_lbl = myloc["off"]
        summary = myloc["summary"].format(
            web=on_lbl if user.notify_web else off_lbl,
            dm=on_lbl if user.notify_dm else off_lbl,
            collections=on_lbl if user.notify_collections else off_lbl,
            votes=on_lbl if user.notify_votes else off_lbl,
            eggboard_secret=on_lbl if user.notify_eggboard_secret else off_lbl,
            battle_wins=on_lbl if user.notify_battle_wins else off_lbl,
        )
        header = myloc["updated"] if patch else myloc["current"]
        await ctx.followup.send(f"{header}\n{summary}", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Config(bot))
