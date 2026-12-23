import asyncio

import discord
from discord import app_commands as app
from discord.ext import commands

import utils
import views
from schema import Rating
from utils.api import ApiError

RATING_CHOICES = utils.RATING_CHOICES

SEND_RENAMES = {"id": "get_id", "rating": "get_rating"}
SEND_DESCRIBES = {"id": "get_id_description", "rating": "get_rating_description"}

DELETE_RENAMES = {"id": "delete_id"}
DELETE_DESCRIBES = {"id": "delete_id_description"}


def build_edit_payload_diff(draft: views.EggDraft) -> dict | None:
    existing = draft.existing
    if existing is None:
        return None

    diff: dict = {}

    norm_text = (draft.text or "").strip() or None
    if norm_text != existing.text:
        diff["text"] = norm_text
        diff["has_text"] = True

    has_new_file = draft.file is not None
    if has_new_file:
        diff["file"] = draft.file

    norm_link = (draft.link or "").strip() or None
    if norm_link is not None and (norm_link != existing.attach_link or has_new_file):
        diff["link"] = norm_link

    if (
        draft.clear_attachment
        and not has_new_file
        and norm_link is None
        and (existing.attach_path or existing.attach_link)
    ):
        diff["clear_attachment"] = True

    norm_credit = (draft.credit or "").strip() or None
    if norm_credit != existing.media_credit:
        diff["media_credit"] = norm_credit
        diff["has_media_credit"] = True

    if draft.rating != existing.rating:
        diff["rating"] = draft.rating

    if draft.secret != existing.secret:
        diff["secret"] = draft.secret

    if draft.lang is not None and draft.lang != existing.lang:
        diff["lang"] = draft.lang

    existing_tags = list(existing.tags or [])
    if draft.tags != existing_tags:
        diff["tags"] = list(draft.tags)
        diff["has_tags"] = True

    return diff or None


def create_command(name: str):
    def apply(fn):
        fn = app.allowed_contexts(guilds=True, dms=False, private_channels=False)(fn)
        fn = app.allowed_installs(guilds=True, users=False)(fn)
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

    async def manage_check(self, ctx: discord.Interaction, egg) -> tuple[bool, bool]:
        creatorchk = ctx.user.id == egg.creator_id
        modchk = bool(ctx.guild and ctx.permissions.manage_guild and egg.origin_id == ctx.guild.id)
        globalmodchk = await utils.is_global_mod(self.bot, ctx.user.id)
        is_mod_override = modchk or globalmodchk

        return creatorchk or is_mod_override, is_mod_override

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
                can_manage, is_mod_override = await self.manage_check(ctx, existing)
                if not can_manage:
                    await processing.edit(content=myloc["cannot"])
                    return

                egg = await self.bot.api.edit_egg(
                    id,
                    actor_id=ctx.user.id,
                    can_manage=is_mod_override,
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

        reveal_private = await utils.can_override_user_privacy(self.bot, ctx)
        container, resfile = await utils.get_egg_layout(
            self.bot,
            lines,
            egg,
            title=utils.egg_title(
                egg,
                myloc["title"].format(egg_id=egg.id, action=myloc["created"] if not id else myloc["edited"]),
            ),
            created=not id,
            reveal_private=reveal_private,
        )

        await processing.edit(
            content=None,
            attachments=[resfile] if resfile else [],
            view=views.CreateEgg(container),
        )

    async def open_create_modal(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited_peek(ctx, "create"):
            return

        if ctx.guild is not None:
            (lines, _), guild = await asyncio.gather(
                self.bot.get_section(ctx, "eggs/create_edit"),
                self.bot.api.get_guild(ctx.guild.id, ensure=True),
            )
        else:
            lines, _ = await self.bot.get_section(ctx, "eggs/create_edit")
            guild = None

        _, default_rating = utils.modal_rating_options(guild, ctx.channel)
        server_default = utils.pick_locale(self.bot.locales, ctx.locale.value).get(
            "lang_default", "Server Default"
        )
        draft = views.EggDraft(
            guild=guild,
            channel=ctx.channel,
            rating=default_rating,
            server_default_label=server_default,
        )
        await ctx.response.send_modal(views.EggStep1Modal(self.bot, lines, draft))

    async def submit_draft(self, ctx: discord.Interaction, lines: dict, draft: views.EggDraft):
        if draft.submitting:
            await ctx.response.defer()
            return

        if not await utils.ensure_not_ratelimited(ctx, "create"):
            return

        draft.submitting = True
        try:
            myloc = self.bot.get_lines("eggs/create_edit", lines)
            modal_loc = self.bot.get_lines("eggs/modal", lines)
            is_edit = draft.egg_id is not None

            err = views.validate_draft(self.bot, draft, myloc)
            if err:
                view = views.EggDraftView(self.bot, lines, draft, error=err, can_submit=False)
                await ctx.response.edit_message(view=view)
                return

            if is_edit:
                diff = build_edit_payload_diff(draft)
                if diff is None:
                    view = views.EggDraftView(
                        self.bot, lines, draft, error=myloc["empty_edit"], can_submit=True
                    )
                    await ctx.response.edit_message(view=view)
                    return
            else:
                diff = None

            await ctx.response.edit_message(attachments=[], view=views.text_view(myloc["processing"]))

            guild_id = ctx.guild.id if ctx.guild else None
            channel_id = ctx.channel.id if ctx.channel else None
            is_nsfw = utils.channel_is_nsfw(ctx.channel)

            try:
                if not is_edit:
                    egg, creator_egg_count = await self.bot.api.create_egg(
                        creator_id=ctx.user.id,
                        origin_id=guild_id,
                        channel_id=channel_id,
                        is_nsfw=is_nsfw,
                        text=draft.text,
                        file=draft.file,
                        link=draft.link,
                        media_credit=draft.credit,
                        rating=draft.rating,
                        secret=draft.secret,
                        lang=draft.lang,
                        tags=draft.tags or None,
                    )
                    await utils.beg(myloc, ctx, creator_egg_count)
                else:
                    existing = draft.existing
                    can_manage, is_mod_override = await self.manage_check(ctx, existing)
                    if not can_manage:
                        view = views.EggDraftView(
                            self.bot, lines, draft, error=myloc["cannot"], can_submit=True
                        )
                        await ctx.edit_original_response(view=view)
                        return

                    egg = await self.bot.api.edit_egg(
                        draft.egg_id,
                        actor_id=ctx.user.id,
                        can_manage=is_mod_override,
                        guild_id=guild_id,
                        is_nsfw=is_nsfw,
                        text=diff.get("text"),
                        has_text=diff.get("has_text", False),
                        file=diff.get("file"),
                        link=diff.get("link"),
                        clear_attachment=diff.get("clear_attachment", False),
                        media_credit=diff.get("media_credit"),
                        has_media_credit=diff.get("has_media_credit", False),
                        rating=diff.get("rating"),
                        secret=diff.get("secret"),
                        lang=diff.get("lang"),
                        tags=diff.get("tags"),
                        has_tags=diff.get("has_tags", False),
                    )
            except ApiError as api_err:
                err_text = self._format_create_edit_error(myloc, api_err, fallback_id=draft.egg_id)
                view = views.EggDraftView(self.bot, lines, draft, error=err_text, can_submit=True)
                await ctx.edit_original_response(view=view)
                return

            draft.file = None
            done_key = "done_edit" if is_edit else "done_create"
            await ctx.edit_original_response(
                view=views.text_view(modal_loc[done_key].format(egg_id=egg.id))
            )

            is_ephemeral = False
            if is_edit:
                if egg.secret or (egg.rating == Rating.EXPLICIT and not is_nsfw):
                    is_ephemeral = True
                elif guild_id is not None:
                    try:
                        filtered_ids = await self.bot.api.get_filtered_egg_ids(guild_id)
                        if egg.id in filtered_ids:
                            is_ephemeral = True
                    except ApiError:
                        pass

            reveal_private = await utils.can_override_user_privacy(self.bot, ctx)
            container, resfile = await utils.get_egg_layout(
                self.bot,
                lines,
                egg,
                title=utils.egg_title(
                    egg,
                    myloc["title"].format(
                        egg_id=egg.id, action=myloc["edited"] if is_edit else myloc["created"]
                    ),
                ),
                created=not is_edit,
                reveal_private=reveal_private,
            )

            await ctx.followup.send(
                file=resfile or discord.utils.MISSING,
                view=views.CreateEgg(container),
                ephemeral=is_ephemeral,
            )
        finally:
            draft.submitting = False

    @create_command("create")
    async def create(self, ctx: discord.Interaction):
        await self.open_create_modal(ctx)

    @create_command("lay")
    async def lay(self, ctx: discord.Interaction):
        await self.open_create_modal(ctx)

    async def send_egg(
        self,
        ctx: discord.Interaction,
        lines: dict,
        egg,
        guild,
        *,
        collected: bool = False,
        allow_roll: bool = False,
        roll_rating: Rating | None = None,
    ):
        creator = await utils.get_or_fetch_user(self.bot, egg.creator_id)
        reveal_private = await utils.can_override_user_privacy(self.bot, ctx)

        container, sfile = await utils.get_egg_layout(
            self.bot,
            lines,
            egg,
            creator,
            collected,
            guild=guild,
            include_links=True,
            reveal_private=reveal_private,
        )

        await ctx.followup.send(
            file=sfile or discord.utils.MISSING,
            view=views.GetEgg(
                self.bot,
                lines,
                egg,
                container,
                collected=collected,
                allow_roll=allow_roll,
                roll_rating=roll_rating,
                allow_battle=(guild is not None),
            ),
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

        await self.send_egg(
            ctx,
            lines,
            egg,
            guild,
            collected=collected,
            allow_roll=True,
            roll_rating=(rating if id is None else None),
        )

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

        await self.send_egg(ctx, lines, egg, guild, allow_roll=True, roll_rating=None)

    @app.command(name="edit", description="edit_description")
    @app.rename(id="edit_id")
    @app.describe(id="edit_id_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def edit(self, ctx: discord.Interaction, id: int):
        if not await utils.ensure_not_ratelimited_peek(ctx, "create"):
            return

        try:
            if ctx.guild is not None:
                (lines, myloc), existing, guild = await asyncio.gather(
                    self.bot.get_section(ctx, "eggs/create_edit"),
                    self.bot.api.get_egg(id, skip_preview=True),
                    self.bot.api.get_guild(ctx.guild.id, ensure=True),
                )
            else:
                (lines, myloc), existing = await asyncio.gather(
                    self.bot.get_section(ctx, "eggs/create_edit"),
                    self.bot.api.get_egg(id, skip_preview=True),
                )
                guild = None
        except ApiError as err:
            _, err_loc = await self.bot.get_section(ctx, "eggs/create_edit")
            msg = self._format_create_edit_error(err_loc, err, fallback_id=id)
            await ctx.response.send_message(msg, ephemeral=True)
            return

        can_manage, _ = await self.manage_check(ctx, existing)
        if not can_manage:
            await ctx.response.send_message(myloc["cannot"], ephemeral=True)
            return

        _, default_rating = utils.modal_rating_options(
            guild, ctx.channel, current_rating=existing.rating
        )
        server_default = utils.pick_locale(self.bot.locales, ctx.locale.value).get(
            "lang_default", "Server Default"
        )
        draft = views.EggDraft(
            egg_id=existing.id,
            existing=existing,
            guild=guild,
            channel=ctx.channel,
            text=existing.text,
            link=existing.attach_link,
            rating=default_rating,
            secret=existing.secret,
            credit=existing.media_credit,
            lang=existing.lang,
            tags=list(existing.tags or []),
            server_default_label=server_default,
        )
        await ctx.response.send_modal(views.EggStep1Modal(self.bot, lines, draft))

    async def confirm_flow(self, ctx: discord.Interaction, path: str, id: int, view_class, *, check_manage: bool = False):
        if not check_manage:
            if not await utils.ensure_not_ratelimited_peek(ctx, "report"):
                return
        elif not await utils.ensure_not_ratelimited(ctx, "interact"):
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

        can_manage, _ = await self.manage_check(ctx, egg)
        if check_manage and not can_manage:
            await ctx.followup.send(myloc["cannot"], ephemeral=True)
            return

        sfile = None
        if not check_manage:
            prompt_text: str | None = None
            if egg.secret and not can_manage:
                try:
                    collected = await self.bot.api.list_eggs(
                        mode="collected",
                        user_id=ctx.user.id,
                        check_id=egg.id,
                        is_nsfw=True,
                    )
                    has_collected = len(collected) > 0
                except ApiError:
                    has_collected = False
                if not has_collected:
                    prompt_text = myloc["secret_unseen_confirm"].format(egg_id=egg.id)

            if prompt_text is None:
                if egg.rating == Rating.EXPLICIT and not utils.channel_is_nsfw(ctx.channel):
                    prompt_text = myloc["redacted_confirm"].format(egg_id=egg.id)
                elif ctx.guild is not None:
                    try:
                        filtered_ids = await self.bot.api.get_filtered_egg_ids(ctx.guild.id)
                        if egg.id in filtered_ids:
                            prompt_text = myloc["redacted_confirm"].format(egg_id=egg.id)
                    except ApiError:
                        pass

            if prompt_text is not None:
                container = discord.ui.Container(accent_color=discord.Color.blurple())
                container.add_item(
                    discord.ui.TextDisplay(
                        utils.brand_header(lines, myloc["ready"]["title"].format(egg_id=egg.id))
                    )
                )
                container.add_item(discord.ui.TextDisplay(prompt_text))
                container.add_item(discord.ui.TextDisplay(utils.brand_footer(lines)))
                await ctx.followup.send(
                    view=view_class(self.bot, lines, egg, container),
                    ephemeral=True,
                )
                return

        reveal_private = await utils.can_override_user_privacy(self.bot, ctx)
        container, sfile = await utils.get_egg_layout(
            self.bot, lines, egg, reveal_private=reveal_private
        )

        await ctx.followup.send(
            file=sfile or discord.utils.MISSING,
            view=view_class(self.bot, lines, egg, container),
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

    @app.command(name="tags", description="tags_description")
    @app.rename(id="tags_id", tags="tags_tags")
    @app.describe(id="tags_id_description", tags="tags_tags_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def tags(self, ctx: discord.Interaction, id: int, tags: str | None = None):
        is_edit = tags is not None
        if not await utils.ensure_not_ratelimited(ctx, "interact" if is_edit else "read"):
            return

        lines, myloc = await self.bot.get_section(ctx, "eggs/tags")

        try:
            egg = await self.bot.api.get_egg(id, skip_preview=True)
        except ApiError as err:
            if err.status == 404:
                await ctx.response.send_message(myloc["not_found"].format(egg_id=id), ephemeral=is_edit)
            else:
                await ctx.response.send_message(err.message, ephemeral=is_edit)
            return

        ephemeral = is_edit or egg.secret
        await ctx.response.defer(ephemeral=ephemeral)

        can_manage, is_mod_override = await self.manage_check(ctx, egg)

        if not is_edit:
            if egg.pending_scan and not can_manage:
                await ctx.followup.send(myloc["not_found"].format(egg_id=id), ephemeral=ephemeral)
                return
            if egg.secret and not can_manage:
                try:
                    collected = await self.bot.api.list_eggs(
                        mode="collected",
                        user_id=ctx.user.id,
                        check_id=egg.id,
                        is_nsfw=True,
                    )
                    has_collected = len(collected) > 0
                except ApiError:
                    has_collected = False
                if not has_collected:
                    await ctx.followup.send(myloc["secret"].format(egg_id=id), ephemeral=ephemeral)
                    return

            if egg.tags:
                tag_text = " ".join(f"`#{t}`" for t in egg.tags)
                await ctx.followup.send(
                    myloc["current"].format(egg_id=id, tags=tag_text), ephemeral=ephemeral
                )
            else:
                await ctx.followup.send(myloc["none"].format(egg_id=id), ephemeral=ephemeral)
            return

        if not can_manage:
            await ctx.followup.send(myloc["cannot"], ephemeral=True)
            return

        cleaned = tags.strip()
        tags_payload: list[str] | str = [] if cleaned.lower() in ("", "clear", "none", "-") else cleaned

        guild_id = ctx.guild.id if ctx.guild else None
        is_nsfw = utils.channel_is_nsfw(ctx.channel)
        try:
            updated = await self.bot.api.edit_egg(
                id,
                actor_id=ctx.user.id,
                can_manage=is_mod_override,
                bypass_channel_rating=True,
                guild_id=guild_id,
                is_nsfw=is_nsfw,
                tags=tags_payload,
                has_tags=True,
            )
        except ApiError as err:
            if err.code == "invalid_tags":
                await ctx.followup.send(err.message, ephemeral=True)
            else:
                create_loc = self.bot.get_lines("eggs/create_edit", lines)
                await ctx.followup.send(
                    self._format_create_edit_error(create_loc, err, fallback_id=id),
                    ephemeral=True,
                )
            return

        if updated.tags:
            tag_text = " ".join(f"`#{t}`" for t in updated.tags)
            await ctx.followup.send(myloc["updated"].format(egg_id=id, tags=tag_text), ephemeral=True)
        else:
            await ctx.followup.send(myloc["cleared"].format(egg_id=id), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Eggs(bot))
