import asyncio
import datetime
import os
import traceback

import aiohttp
import discord
import dotenv
from cachetools import TTLCache
from discord import app_commands as app
from discord.ext import commands

import utils
import views
from schema import Achievement, EmbedHost, Presence, SeasonalEvent, UploadedFile

dotenv.load_dotenv()

VERSION = utils.VERSION


class ServerEggs(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(
            commands.when_mentioned,
            intents=intents,
            allowed_mentions=discord.AllowedMentions.none(),
        )

        self.locales = {}
        self.lang_cache = TTLCache(10000, ttl=60)
        self._resolved_lines_cache: dict[tuple[str, str], dict] = {}

        self.presences = []
        self.embed_hosts = []
        self.achievements = []
        self.events = []
        self.guild_boost_tiers: dict[int, int] = {}

        self.startup_announced = False
        self.locale_warnings = []

    async def setup_hook(self):
        self.http_session = aiohttp.ClientSession()
        self.api = utils.ApiClient(self)

        self.add_dynamic_items(*views.PERSISTENT_DYNAMIC_ITEMS)

        self.locales, warnings = await asyncio.to_thread(utils.load_locales, str(utils.BASE_DIR / "lang"))
        self.locale_warnings = warnings

        await self.tree.set_translator(utils.UITranslator(self))

        cogs_dir = utils.BASE_DIR / "cogs"
        for file in os.listdir(cogs_dir):
            if file.endswith(".py") and not file.startswith("__"):
                await self.load_extension(f"cogs.{file[:-3]}")
        await self.load_extension("jishaku")

        await self.tree.sync()

        dev_guild = utils.developer_guild()
        if dev_guild is not None:
            await self.tree.sync(guild=dev_guild)

        try:
            await self.refresh_presences()
        except Exception as e:  # noqa: BLE001
            print(f"log: failed to load initial presences: {e}")

        try:
            await self.refresh_embed_hosts()
        except Exception as e:  # noqa: BLE001
            print(f"log: failed to load initial embed hosts: {e}")

        try:
            await self.refresh_achievements()
        except Exception as e:  # noqa: BLE001
            print(f"log: failed to load initial achievements: {e}")

        try:
            await self.refresh_events()
        except Exception as e:  # noqa: BLE001
            print(f"log: failed to load initial events: {e}")

        try:
            await self.refresh_guild_boost_tiers()
        except Exception as e:  # noqa: BLE001
            print(f"log: failed to load initial guild boost tiers: {e}")

        self._resume_scans_task = asyncio.create_task(self._resume_scans(), name="csam-scan-resume")

    async def _resume_scans(self):
        try:
            await self.api.resume_scans()
        except Exception as e:  # noqa: BLE001
            await utils.log_error(self, f"Failed to resume pending CSAM scans: {e}")

    async def refresh_presences(self) -> list[Presence]:
        presences = await self.api.list_presences()

        for presence in presences:
            presence.current = False

        self.presences[:] = presences

        return self.presences

    async def refresh_embed_hosts(self) -> list[EmbedHost]:
        embed_hosts = await self.api.list_embed_hosts()

        self.embed_hosts[:] = embed_hosts

        return self.embed_hosts

    async def refresh_achievements(self) -> list[Achievement]:
        achievements = await self.api.list_achievements()

        self.achievements[:] = achievements

        return self.achievements

    async def refresh_events(self) -> list[SeasonalEvent]:
        events = await self.api.list_events()

        self.events[:] = events

        return self.events

    async def refresh_guild_boost_tiers(self) -> dict[int, int]:
        tiers = await self.api.get_active_guild_boost_tiers()

        self.guild_boost_tiers = tiers

        return self.guild_boost_tiers

    async def get_lang(self, ctx: discord.Interaction) -> str:
        if not ctx.guild:
            cache_key = f"user_{ctx.user.id}"
            user_lang = self.lang_cache.get(cache_key)

            if user_lang is None:
                user = await self.api.get_user(ctx.user.id, ensure=True)
                user_lang = user.lang if user else ""
                self.lang_cache[cache_key] = user_lang

            return user_lang or "en"

        guild_lang_key = f"guild_{ctx.guild.id}"
        guild_allow_key = f"guild_{ctx.guild.id}_allowextlang"

        guild_lang = self.lang_cache.get(guild_lang_key)
        allow_ext_lang = self.lang_cache.get(guild_allow_key)

        if guild_lang is None or allow_ext_lang is None:
            guild = await self.api.get_guild(ctx.guild.id, ensure=True)
            guild_lang = guild.lang if guild else "en"
            allow_ext_lang = guild.allow_ext_lang if guild else True
            self.lang_cache[guild_lang_key] = guild_lang
            self.lang_cache[guild_allow_key] = allow_ext_lang

        if allow_ext_lang:
            user_key = f"user_{ctx.user.id}"
            user_lang = self.lang_cache.get(user_key)

            if user_lang is None:
                user = await self.api.get_user(ctx.user.id, ensure=True)
                user_lang = user.lang if user else ""
                self.lang_cache[user_key] = user_lang

            return user_lang or guild_lang
        else:
            return guild_lang

    def resolved_lines(self, lang_code: str | None, ui_locale: str | None = None) -> dict:
        lang_key = lang_code or utils.FALLBACK_LANG
        ui_key = ui_locale or lang_key
        cache_key = (lang_key, ui_key)
        cached = self._resolved_lines_cache.get(cache_key)
        if cached is not None:
            return cached

        locale = utils.pick_locale(self.locales, lang_key)
        resolved = utils.resolve_tokens(
            locale["lines"],
            utils.token_resolvers(self.locales, ui_key),
        )
        self._resolved_lines_cache[cache_key] = resolved
        return resolved

    def clear_resolved_lines_cache(self) -> None:
        self._resolved_lines_cache.clear()

    def invalidate_eggboard_cache(self, guild_id: int | None) -> None:
        if guild_id is None:
            return
        cog = self.get_cog("Eggboard")
        if cog is not None:
            cog.invalidate_guild(guild_id)

    async def fetch_lines(self, ctx: discord.Interaction):
        lang = await self.get_lang(ctx)

        return utils.pick_locale(self.locales, lang)["lines"]

    def get_lines(self, path: str, lines: dict):
        return utils.recursive_find(path, lines)

    async def get_section(self, ctx: discord.Interaction, path: str):
        lang = await self.get_lang(ctx)
        ui_locale = ctx.locale.value if ctx.locale else lang
        lines = self.resolved_lines(lang, ui_locale)

        return lines, self.get_lines(path, lines)

    async def close(self):
        session = getattr(self, "http_session", None)
        if session is not None and not session.closed:
            await session.close()

        await super().close()


bot = ServerEggs()


@bot.event
async def on_ready():
    if bot.startup_announced:
        return

    bot.launch_time = datetime.datetime.now(tz=datetime.UTC)

    try:
        logch_id = int(os.getenv("DEVELOPER_LOG_CHANNEL") or 0)
    except ValueError:
        logch_id = 0
    logch = bot.get_channel(logch_id) if logch_id else None

    if logch is not None:
        try:
            await logch.send(f"**{utils.BRAND['name']}** has started on **discord.py {discord.__version__}**")
        except discord.HTTPException:
            pass

        for warning in getattr(bot, "locale_warnings", []):
            await utils.log_long(bot, warning)

    bot.locale_warnings = []

    await utils.grant_dev_entitlements(bot)

    bot.startup_announced = True


@bot.event
async def on_guild_join(guild: discord.Guild):
    invite_url = None
    target = guild.rules_channel or (guild.text_channels[0] if guild.text_channels else None)
    if target is not None:
        try:
            invite = await target.create_invite()
            invite_url = invite.url
        except (discord.Forbidden, discord.HTTPException):
            pass

    try:
        await bot.api.update_guild(guild.id, invite=invite_url)
    except Exception as e:  # noqa: BLE001
        await utils.log_error(bot, f"Failed to register joined guild {guild.id}: {e}")

    e = discord.Embed(
        title=utils.BRAND["name"],
        color=discord.Color.blurple(),
        description=f"**{utils.BRAND['name']}** has joined **{guild.name}**!",
    )
    e.add_field(
        name="What to do now",
        value="- Set an **enticing description** for your server with `/config server-description`.\n- If you **don't want strangers** to join this server through the **Egg**s, use `/config privacy public:False`.\n- Set your **language** with `/config lang`, if it's **not English**.\n- If you want to **enforce your server language**, use `/config allow-ext-lang allow:False`.\n- If you want to **keep track of Egg creations and edits**, use `/config log`.",
        inline=False,
    )
    e.add_field(
        name="For Server Managers",
        value="**Not always** is an **Egg worth reporting** to the global **Egg Moderators**.\nIf you feel like it's not appropriate for your members, you can simply **stop it** from **appearing here** by using `/filter`.",
        inline=False,
    )
    if invite_url is None:
        e.add_field(
            name="WARNING: No Invite Permission",
            value=f"**{utils.BRAND['name']}** was invited without **Create Invite** permissions. This means your server is now considered private.\nIf you do not want this, **grant the permission** and run `/config privacy public:True`.",
            inline=False,
        )
    utils.brand_embed(e)

    systemch = guild.system_channel
    sent = False

    if systemch and systemch.permissions_for(guild.me).send_messages:
        try:
            await systemch.send(embed=e)
            sent = True
        except (discord.Forbidden, discord.HTTPException):
            pass

    if not sent:
        for channel in guild.text_channels:
            if channel.permissions_for(guild.me).send_messages:
                try:
                    await channel.send(embed=e)
                    break
                except (discord.Forbidden, discord.HTTPException):
                    continue


@bot.event
async def on_guild_remove(guild: discord.Guild):
    try:
        await bot.api.delete_guild(guild.id)
    except Exception as e:  # noqa: BLE001
        await utils.log_error(bot, f"Failed to delete removed guild {guild.id}: {e}")


@bot.tree.error
async def app_command_error(ctx: discord.Interaction, error):
    ratelimited = error if isinstance(error, utils.RateLimited) else getattr(error, "__cause__", None)
    if isinstance(ratelimited, utils.RateLimited):
        await utils.send_ratelimited(ctx, ratelimited.retry_after)
        return

    try:
        lines, myloc = await bot.get_section(ctx, "error")
    except Exception:  # noqa: BLE001
        locale_tag = ctx.locale.value if ctx.locale else "en"
        if bot.locales:
            lines = bot.resolved_lines(locale_tag)
        else:
            fallback = {
                "embed": {"author": utils.BRAND["name"], "footer": utils.brand_values()["footer"]},
                "error": {"title": "An error occurred"},
            }
            lines = utils.resolve_tokens(fallback, utils.token_resolvers(None, locale_tag))
        myloc = lines.get("error", {"title": "An error occurred"})

    if isinstance(error, (app.CheckFailure, utils.ApiError)):
        safe_desc = utils.truncate(str(error), 3990)
    else:
        safe_desc = myloc.get("generic", "An unexpected error occurred. Please try again later.")

    e = discord.Embed(title=myloc["title"], color=0xD62450, description=safe_desc)
    utils.brand_embed(e, lines)

    try:
        if ctx.response.is_done():
            await ctx.followup.send(embed=e, ephemeral=True)
        else:
            await ctx.response.send_message(embed=e, ephemeral=True)
    except discord.HTTPException:
        pass

    if isinstance(error, app.CheckFailure):
        return

    cmd_name = ctx.command.qualified_name if ctx.command is not None else "unknown"
    guild_id = ctx.guild.id if ctx.guild is not None else "DM"
    tb_text = "".join(traceback.format_exception(type(error), error, error.__traceback__))
    await utils.log_long(
        bot,
        f"Command `{cmd_name}` failed for user `{ctx.user.id}` in `{guild_id}`:\n```py\n{tb_text}\n```",
    )


@bot.tree.context_menu(name="eggify")
@app.allowed_installs(guilds=True, users=False)
@app.allowed_contexts(guilds=True, dms=False, private_channels=False)
async def eggify(ctx: discord.Interaction, message: discord.Message):
    if not await utils.ensure_not_ratelimited_peek(ctx, "create"):
        return

    await ctx.response.defer(ephemeral=True)

    lines, myloc = await bot.get_section(ctx, "eggs/eggify")

    content, file, link, error_key = utils.extract_eggify_content(message)
    if error_key is not None:
        if error_key in ("too_big", "supported_only"):
            err_msg = bot.get_lines("eggs/create_edit", lines)[error_key]
        else:
            err_msg = myloc[error_key]
        await ctx.followup.send(content=err_msg, ephemeral=True)
        return

    upload: UploadedFile | None = None
    if file is not None:
        try:
            raw_bytes = await file.read()
        except discord.HTTPException:
            err_msg = bot.get_lines("eggs/create_edit", lines)["could_not_scan"]
            await ctx.followup.send(content=err_msg, ephemeral=True)
            return
        if len(raw_bytes) > utils.UPLOAD_LIMIT:
            err_msg = bot.get_lines("eggs/create_edit", lines)["too_big"]
            await ctx.followup.send(content=err_msg, ephemeral=True)
            return
        upload = UploadedFile(
            filename=file.filename or "upload.bin",
            content_type=file.content_type,
            data=raw_bytes,
        )

    guild = await bot.api.get_guild(ctx.guild.id, ensure=True) if ctx.guild else None
    _, default_rating = utils.modal_rating_options(guild, ctx.channel)
    server_default = utils.pick_locale(bot.locales, ctx.locale.value).get(
        "lang_default", "Server Default"
    )
    draft = views.EggDraft(
        guild=guild,
        channel=ctx.channel,
        text=content,
        file=upload,
        link=link,
        rating=default_rating,
        server_default_label=server_default,
    )

    await ctx.followup.send(
        view=views.EggDraftView(bot, lines, draft),
        ephemeral=True,
    )


@bot.tree.context_menu(name="challenge_user")
@app.allowed_installs(guilds=True, users=False)
@app.allowed_contexts(guilds=True, dms=False, private_channels=False)
async def challenge_user(ctx: discord.Interaction, user: discord.Member):
    if not await utils.ensure_not_ratelimited_peek(ctx, "battle"):
        return

    lines, myloc = await bot.get_section(ctx, "battles/challenge")

    if user.id == ctx.user.id:
        await ctx.response.send_message(myloc["self"], ephemeral=True)
        return

    if user.bot:
        await ctx.response.send_message(myloc["bot"], ephemeral=True)
        return

    await ctx.response.send_modal(views.ChallengeStartModal(bot, lines, user))


if __name__ == "__main__":
    bot.run(os.getenv("DISCORD_TOKEN"))
