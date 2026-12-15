import discord
from discord import app_commands as app
from discord.ext import commands

import utils
import views
from schema import Rating
from utils.api import ApiError

RATING_CHOICES = utils.RATING_CHOICES

CREATE_RENAMES = {"text": "create_text", "file": "create_file", "link": "create_link", "credit": "create_credit", "rating": "create_rating", "secret": "create_secret", "lang": "create_lang"}
CREATE_DESCRIBES = {"text": "create_text_description", "file": "create_file_description", "link": "create_link_description", "credit": "create_credit_description", "rating": "create_rating_description", "secret": "create_secret_description", "lang": "create_lang_description"}

SEND_RENAMES = {"id": "get_id", "rating": "get_rating"}
SEND_DESCRIBES = {"id": "get_id_description", "rating": "get_rating_description"}

DELETE_RENAMES = {"id": "delete_id"}
DELETE_DESCRIBES = {"id": "delete_id_description"}


def create_command(name: str):
    def apply(fn):
        fn = app.allowed_contexts(guilds=True, dms=False, private_channels=False)(fn)
        fn = app.allowed_installs(guilds=True, users=False)(fn)
        fn = app.autocomplete(lang=utils.lang_autocomplete)(fn)
        fn = app.choices(rating=list(RATING_CHOICES))(fn)
        fn = app.describe(**CREATE_DESCRIBES)(fn)
        fn = app.rename(**CREATE_RENAMES)(fn)
        return app.command(name=name, description="create_description")(fn)

    return apply


def send_command(name: str):
    def apply(fn):
        fn = app.allowed_contexts(guilds=True, dms=True, private_channels=True)(fn)
        fn = app.choices(rating=list(RATING_CHOICES))(fn)
        fn = app.describe(**SEND_DESCRIBES)(fn)
        fn = app.rename(**SEND_RENAMES)(fn)
        return app.command(name=name, description="get_description")(fn)

    return apply


def delete_command(name: str):
    def apply(fn):
        fn = app.allowed_contexts(guilds=True, dms=True, private_channels=True)(fn)
        fn = app.describe(**DELETE_DESCRIBES)(fn)
        fn = app.rename(**DELETE_RENAMES)(fn)
        return app.command(name=name, description="delete_description")(fn)

    return apply


class Eggs(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def manage_check(self, ctx: discord.Interaction, egg):
        creatorchk = ctx.user.id == egg.creator_id
        modchk = ctx.guild and ctx.permissions.manage_guild and egg.origin_id == ctx.guild.id
        globalmodchk = await utils.is_global_mod(self.bot, ctx.user.id)

        return creatorchk or modchk or globalmodchk

    @staticmethod
    def _format_create_edit_error(myloc: dict, err: ApiError, fallback_id: int | None = None) -> str:
        simple = {
            "empty_create",
            "empty_edit",
            "rating_not_allowed",
            "toomanyattach",
            "bad_lang",
            "banned",
            "cannot",
            "supported_only",
            "invalid_url",
            "could_not_scan",
            "too_big",
            "convert_failed",
        }
        if err.code in simple and err.code in myloc:
            return myloc[err.code]
        if err.code == "lang_not_allowed":
            return myloc["lang_not_allowed"].format(language=err.data.get("language", ""))
        if err.code == "not_found":
            return myloc["not_found"].format(egg_id=err.data.get("egg_id", fallback_id))
        if err.code == "duplicate":
            return myloc["duplicate"].format(egg_id=err.data.get("egg_id", ""))
        return err.message

    async def create_or_edit(
        self,
        ctx: discord.Interaction,
        id: int | None = None,
        text: str | None = None,
        file: discord.Attachment | None = None,
        link: str | None = None,
        rating: Rating | None = None,
        secret: bool | None = None,
        lang: str | None = None,
        credit: str | None = None,
        skip_ratelimit: bool = False,
    ):
        rating = utils.coerce_rating(rating)

        if lang == "":
            lang = None

        if not skip_ratelimit and not await utils.ensure_not_ratelimited(ctx, "create"):
            return

        if not ctx.response.is_done():
            await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "eggs/create_edit")

        if not id:
            if text is None and file is None and link is None:
                await ctx.followup.send(myloc["empty_create"])
                return
        else:
            if text is None and file is None and link is None and credit is None and secret is None and rating is None and lang is None:
                await ctx.followup.send(myloc["empty_edit"])
                return

        if file and link:
            await ctx.followup.send(myloc["toomanyattach"])
            return

        if lang and lang not in self.bot.locales:
            await ctx.followup.send(myloc["bad_lang"])
            return

        if file:
            content_type = utils.get_content_type(file)
            if not file.content_type or content_type not in {"image", "video", "audio"}:
                await ctx.followup.send(myloc["supported_only"])
                return

            if file.size and file.size > utils.UPLOAD_LIMIT:
                await ctx.followup.send(myloc["too_big"])
                return

        processing = await ctx.followup.send(myloc["processing"])

        guild_id = ctx.guild.id if ctx.guild else None
        channel_id = ctx.channel.id if ctx.channel else None
        is_nsfw = utils.channel_is_nsfw(ctx.channel)

        try:
            if not id:
                egg, creator_egg_count = await self.bot.api.create_egg(
                    creator_id=ctx.user.id,
                    origin_id=guild_id,
                    channel_id=channel_id,
                    is_nsfw=is_nsfw,
                    text=text,
                    file=file,
                    link=link,
                    media_credit=credit,
                    rating=rating,
                    secret=secret,
                    lang=lang,
                )
                await utils.beg(myloc, ctx, creator_egg_count)
            else:
                existing = await self.bot.api.get_egg(id)
                can_manage = await self.manage_check(ctx, existing)
                if not can_manage:
                    await processing.edit(content=myloc["cannot"])
                    return

                egg = await self.bot.api.edit_egg(
                    id,
                    actor_id=ctx.user.id,
                    can_manage=can_manage,
                    guild_id=guild_id,
                    is_nsfw=is_nsfw,
                    text=text,
                    has_text=(text is not None),
                    file=file,
                    link=link,
                    media_credit=credit,
                    has_media_credit=(credit is not None),
                    rating=rating,
                    secret=secret,
                    lang=lang,
                )
        except ApiError as err:
            await processing.edit(content=self._format_create_edit_error(myloc, err, fallback_id=id))
            return

        container, resfile, vfile, vlink = await utils.get_egg_layout(
            self.bot,
            lines,
            egg,
            title=utils.egg_title(
                egg,
                myloc["title"].format(egg_id=egg.id, action=myloc["created"] if not id else myloc["edited"]),
            ),
            created=not id,
        )

        await processing.edit(
            content=None,
            attachments=[resfile] if resfile else [],
            view=views.CreateEgg(myloc, egg.id, container, vfile, vlink),
        )

    @create_command("create")
    async def create(
        self,
        ctx: discord.Interaction,
        text: str | None,
        file: discord.Attachment | None,
        link: str | None,
        credit: str | None,
        rating: Rating | None,
        secret: bool | None,
        lang: str | None,
    ):
        await self.create_or_edit(
            ctx,
            text=text,
            file=file,
            link=link,
            rating=rating,
            secret=secret,
            lang=lang,
            credit=credit,
        )

    @create_command("lay")
    async def lay(
        self,
        ctx: discord.Interaction,
        text: str | None,
        file: discord.Attachment | None,
        link: str | None,
        credit: str | None,
        rating: Rating | None,
        secret: bool | None,
        lang: str | None,
    ):
        await self.create_or_edit(
            ctx,
            text=text,
            file=file,
            link=link,
            rating=rating,
            secret=secret,
            lang=lang,
            credit=credit,
        )

    async def send_egg(self, ctx: discord.Interaction, lines: dict, egg, guild, *, collected: bool = False):
        creator = await utils.get_or_fetch_user(self.bot, egg.creator_id)

        container, sfile, vfile, vlink = await utils.get_egg_layout(self.bot, lines, egg, creator, collected)

        await ctx.followup.send(
            file=sfile or discord.utils.MISSING,
            view=views.GetEgg(self.bot, lines, egg, guild, creator, container, vfile, vlink),
        )

    async def send(self, ctx: discord.Interaction, id: int | None, rating: Rating | None):
        if not await utils.ensure_not_ratelimited(ctx, "read"):
            return

        await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "eggs/send")

        guild_id = ctx.guild.id if ctx.guild else None
        is_nsfw = utils.channel_is_nsfw(ctx.channel)
        guild = await self.bot.api.get_guild(guild_id) if guild_id else None

        collected = False

        if id is not None:
            try:
                egg = await self.bot.api.get_egg(
                    id,
                    context="send",
                    guild_id=guild_id,
                    is_nsfw=is_nsfw,
                )
            except ApiError as err:
                if err.code in ("not_found", "pending_scan", "id_rating_not_allowed", "secret", "lang_not_allowed"):
                    await ctx.followup.send(myloc[err.code].format(egg_id=id))
                elif err.code == "filtered":
                    await ctx.followup.send(myloc["filtered"].format(egg_id=id, guild=ctx.guild.name if ctx.guild else ""))
                else:
                    await ctx.followup.send(err.message)
                return
        else:
            is_supporter = await utils.is_ctx_supporter(ctx)
            try:
                egg, collected = await self.bot.api.random_egg(
                    guild_id=guild_id,
                    is_nsfw=is_nsfw,
                    rating=rating,
                    secret_chance=0.25 if is_supporter else 0.02,
                    collect_for_user_id=ctx.user.id,
                )
            except ApiError as err:
                if err.code == "rating_not_allowed":
                    await ctx.followup.send(myloc["rating_not_allowed"])
                else:
                    await ctx.followup.send(err.message)
                return

            if egg is None:
                await ctx.followup.send(myloc["no_egg"])
                return

        await self.send_egg(ctx, lines, egg, guild, collected=collected)

    @send_command("get")
    async def get(self, ctx: discord.Interaction, id: int | None, rating: Rating | None):
        await self.send(ctx, id, rating)

    @send_command("egg")
    async def egg(self, ctx: discord.Interaction, id: int | None, rating: Rating | None):
        await self.send(ctx, id, rating)

    @app.command(name="nsfw", description="nsfw_description", nsfw=True)
    async def nsfw(self, ctx: discord.Interaction):
        await self.send(ctx, None, Rating.EXPLICIT)

    @app.command(name="latest", description="latest_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def latest(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "read"):
            return

        await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "eggs/send")

        guild_id = ctx.guild.id if ctx.guild else None
        is_nsfw = utils.channel_is_nsfw(ctx.channel)
        guild = await self.bot.api.get_guild(guild_id) if guild_id else None

        egg = await self.bot.api.latest_egg(guild_id=guild_id, is_nsfw=is_nsfw)

        if egg is None:
            await ctx.followup.send(myloc["no_egg"])
            return

        await self.send_egg(ctx, lines, egg, guild)

    @app.command(name="edit", description="edit_description")
    @app.rename(id="edit_id", text="edit_text", file="edit_file", link="edit_link", credit="edit_credit", rating="edit_rating", secret="edit_secret", lang="edit_lang")
    @app.describe(id="edit_id_description", text="edit_text_description", file="edit_file_description", link="edit_link_description", credit="edit_credit_description", rating="edit_rating_description", secret="edit_secret_description", lang="edit_lang_description")
    @app.choices(rating=list(RATING_CHOICES))
    @app.autocomplete(lang=utils.lang_autocomplete)
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def edit(
        self,
        ctx: discord.Interaction,
        id: int,
        text: str | None,
        file: discord.Attachment | None,
        link: str | None,
        credit: str | None,
        rating: Rating | None,
        secret: bool | None,
        lang: str | None,
    ):
        await self.create_or_edit(
            ctx,
            id=id,
            text=text,
            file=file,
            link=link,
            rating=rating,
            secret=secret,
            lang=lang,
            credit=credit,
        )

    async def confirm_flow(self, ctx: discord.Interaction, path: str, id: int, view_class, *, check_manage: bool = False):
        if not await utils.ensure_not_ratelimited(ctx, "report"):
            return

        await ctx.response.defer(ephemeral=True)

        lines, myloc = await self.bot.get_section(ctx, path)

        try:
            egg = await self.bot.api.get_egg(id)
        except ApiError as err:
            if err.status == 404:
                await ctx.followup.send(myloc["not_found"].format(egg_id=id), ephemeral=True)
            else:
                await ctx.followup.send(err.message, ephemeral=True)
            return

        if egg.pending_scan and not check_manage:
            await ctx.followup.send(myloc["not_found"].format(egg_id=id), ephemeral=True)
            return

        if check_manage and not await self.manage_check(ctx, egg):
            await ctx.followup.send(myloc["cannot"], ephemeral=True)
            return

        container, sfile, vfile, vlink = await utils.get_egg_layout(self.bot, lines, egg)

        await ctx.followup.send(
            file=sfile or discord.utils.MISSING,
            view=view_class(self.bot, lines, egg, container, vfile, vlink),
            ephemeral=True,
        )

    @app.command(name="report", description="report_description")
    @app.rename(id="report_id")
    @app.describe(id="report_id_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def report(self, ctx: discord.Interaction, id: int):
        await self.confirm_flow(ctx, "eggs/report", id, views.PreReportEgg)

    @delete_command("delete")
    async def delete(self, ctx: discord.Interaction, id: int):
        await self.confirm_flow(ctx, "eggs/delete", id, views.DeleteEgg, check_manage=True)

    @delete_command("crack")
    async def crack(self, ctx: discord.Interaction, id: int):
        await self.confirm_flow(ctx, "eggs/delete", id, views.DeleteEgg, check_manage=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Eggs(bot))
