from datetime import timedelta

import discord
from discord import app_commands as app
from discord.ext import commands

import utils
from schema import Rating, default_ratings


class Config(commands.GroupCog, group_name="config", group_description="config_description"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def guild_setting(self, ctx: discord.Interaction, section: str):
        await ctx.response.defer(ephemeral=True)

        _, myloc = await self.bot.get_section(ctx, f"config/{section}")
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
    @app.checks.has_permissions(manage_guild=True)
    @utils.ratelimit("read")
    async def allow_ext_lang(self, ctx: discord.Interaction, allow: bool):
        myloc, guild = await self.guild_setting(ctx, "allow-ext-lang")

        cache_key = f"guild_{ctx.guild.id}_allowextlang"

        if guild.allow_ext_lang == allow:
            self.bot.lang_cache[cache_key] = allow
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        updated = await self.bot.api.update_guild(ctx.guild.id, allow_ext_lang=allow)
        self.bot.lang_cache[cache_key] = updated.allow_ext_lang

        await ctx.followup.send(myloc["success_enabled"] if allow else myloc["success_disabled"], ephemeral=True)

    @app.command(name="server-description", description="server-description_description")
    @app.rename(desc="server-description_desc")
    @app.describe(desc="server-description_desc_description")
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @app.checks.has_permissions(manage_guild=True)
    @utils.ratelimit("read")
    async def server_description(self, ctx: discord.Interaction, desc: str | None):
        myloc, _guild = await self.guild_setting(ctx, "server-description")

        clean_desc = utils.truncate(desc, 300) or None
        updated = await self.bot.api.update_guild(ctx.guild.id, description=clean_desc)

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
                    await ctx.followup.send(myloc["missing_guild_perms"], ephemeral=True)
                    return

                try:
                    inviteobj = await base_channel.create_invite()
                    invite = inviteobj.url
                except discord.Forbidden:
                    await ctx.followup.send(myloc["missing_invite_perms"], ephemeral=True)
                    return

            await self.bot.api.update_guild(ctx.guild.id, invite=invite)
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
    @app.checks.has_permissions(manage_guild=True)
    @utils.ratelimit("read")
    async def log(self, ctx: discord.Interaction, channel: discord.TextChannel):
        myloc, guild = await self.guild_setting(ctx, "log")

        if channel.id == guild.logch:
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        perms = channel.permissions_for(ctx.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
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

        await ctx.followup.send(myloc["success"], ephemeral=True)

    @allowed_ratings.command(name="allowed-ratings_normal", description="allowed-ratings_normal_description")
    @app.rename(safe="allowed-ratings_normal_s", questionable="allowed-ratings_normal_q", explicit="allowed-ratings_normal_e")
    @app.describe(safe="allowed-ratings_normal_s_description", questionable="allowed-ratings_normal_q_description", explicit="allowed-ratings_normal_e_description")
    @app.checks.has_permissions(manage_guild=True)
    @utils.ratelimit("read")
    async def allowed_ratings_normal(self, ctx: discord.Interaction, safe: bool | None, questionable: bool | None, explicit: bool | None):
        await self.set_allowed_ratings(ctx, "normal", safe, questionable, explicit)

    @allowed_ratings.command(name="allowed-ratings_nsfw", description="allowed-ratings_nsfw_description")
    @app.rename(safe="allowed-ratings_nsfw_s", questionable="allowed-ratings_nsfw_q", explicit="allowed-ratings_nsfw_e")
    @app.describe(safe="allowed-ratings_nsfw_s_description", questionable="allowed-ratings_nsfw_q_description", explicit="allowed-ratings_nsfw_e_description")
    @app.checks.has_permissions(manage_guild=True)
    @utils.ratelimit("read")
    async def allowed_ratings_nsfw(self, ctx: discord.Interaction, safe: bool | None, questionable: bool | None, explicit: bool | None):
        await self.set_allowed_ratings(ctx, "nsfw", safe, questionable, explicit)

    @app.command(name="join-button", description="join-button_description")
    @app.rename(viewable="join-button_viewable")
    @app.describe(viewable="join-button_viewable_description")
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @app.checks.has_permissions(manage_guild=True)
    @utils.ratelimit("read")
    async def join_button(self, ctx: discord.Interaction, viewable: bool):
        myloc, guild = await self.guild_setting(ctx, "join-button")

        if guild.view_join_button == viewable:
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        await self.bot.api.update_guild(ctx.guild.id, view_join_button=viewable)

        await ctx.followup.send(myloc["success_enabled"] if viewable else myloc["success_disabled"], ephemeral=True)

    @app.command(name="battle-time", description="battle-time_description")
    @app.rename(minutes="battle-time_minutes")
    @app.describe(minutes="battle-time_minutes_description")
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @app.checks.has_permissions(manage_guild=True)
    @utils.ratelimit("read")
    async def battle_time(self, ctx: discord.Interaction, minutes: app.Range[int, 1, None]):
        myloc, guild = await self.guild_setting(ctx, "battle-time")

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
    @app.checks.has_permissions(manage_guild=True)
    @utils.ratelimit("read")
    async def channel_rating(self, ctx: discord.Interaction, channel: discord.TextChannel, rating: Rating):
        myloc, guild = await self.guild_setting(ctx, "channel-rating")

        category = rating.value.lower()

        if channel.id in guild.channel_ratings[category]:
            await ctx.followup.send(myloc["already"], ephemeral=True)
            return

        for key in guild.channel_ratings:
            if channel.id in guild.channel_ratings[key]:
                guild.channel_ratings[key].remove(channel.id)

        guild.channel_ratings[category].append(channel.id)
        await self.bot.api.update_guild(ctx.guild.id, channel_ratings=guild.channel_ratings)

        await ctx.followup.send(myloc["success"].format(channel=channel.mention, rating=rating), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Config(bot))
