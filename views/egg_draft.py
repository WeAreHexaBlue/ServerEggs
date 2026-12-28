from dataclasses import dataclass, field
from datetime import datetime, timezone

import discord
from discord.ext import commands

import utils
from schema import Egg, Guild, Rating, UploadedFile

from .base import action_button, text_view

SERVER_DEFAULT_VALUE = "server_default"


def clip_modal(text: str | None, limit: int) -> str | None:
    if text is None or len(text) <= limit:
        return text
    return f"{text[: limit - 1]}…"


@dataclass
class EggDraft:
    egg_id: int | None = None
    existing: Egg | None = None
    guild: Guild | None = None
    channel: object | None = None
    text: str | None = None
    file: UploadedFile | discord.Attachment | None = None
    link: str | None = None
    rating: Rating = Rating.SAFE
    secret: bool = False
    eggboard: bool = False
    credit: str | None = None
    lang: str | None = None
    tags: list[str] = field(default_factory=list)
    tags_raw: str | None = None
    event: object | None = None
    clear_attachment: bool = False
    server_default_label: str = "Server Default"
    submitting: bool = False
    _active_view: object | None = field(default=None, repr=False)


def _match_draft_event(bot: commands.Bot, draft: EggDraft):
    if not draft.tags:
        return None
    events = getattr(bot, "events", None) or []
    if not events:
        return None
    ref_dt = (
        draft.existing.created_at
        if (draft.existing is not None and draft.existing.created_at is not None)
        else datetime.now(timezone.utc)
    )
    if ref_dt.tzinfo is None:
        ref_dt = ref_dt.replace(tzinfo=timezone.utc)

    fallback = None
    for ev in events:
        if ev.tag not in draft.tags:
            continue
        if ev.starts_at is None or ev.ends_at is None:
            continue
        start = ev.starts_at if ev.starts_at.tzinfo is not None else ev.starts_at.replace(tzinfo=timezone.utc)
        end = ev.ends_at if ev.ends_at.tzinfo is not None else ev.ends_at.replace(tzinfo=timezone.utc)
        if not (start <= ref_dt <= end):
            continue
        if getattr(ev, "status", None) == "active":
            return ev
        if fallback is None:
            fallback = ev
    return fallback


def build_lang_options(
    bot: commands.Bot,
    guild: Guild | None,
    *,
    current_lang: str | None,
    server_default: str,
    is_edit: bool,
) -> list[discord.SelectOption]:
    locales = getattr(bot, "locales", {}) or {}
    guild_base = utils.lang_base(guild.lang) if guild is not None and not guild.allow_ext_lang else None

    if is_edit:
        selected = current_lang
        if guild_base is not None:
            codes = [code for code in sorted(locales) if utils.lang_base(code) == guild_base]
            if selected and selected not in codes:
                codes.insert(0, selected)
        else:
            codes = sorted(locales)
            if selected and selected not in codes:
                codes.insert(0, selected)

        if selected and selected in codes[25:]:
            codes = [selected] + [c for c in codes if c != selected]

        return [
            discord.SelectOption(
                label=clip_modal((locales.get(code) or {}).get("language_name", code), 100) or code,
                value=code,
                default=(code == selected),
            )
            for code in codes[:25]
        ]

    options = [
        discord.SelectOption(
            label=clip_modal(server_default, 100) or "Server Default",
            value=SERVER_DEFAULT_VALUE,
            default=(current_lang is None),
        )
    ]

    if guild_base is not None:
        codes = [code for code in sorted(locales) if utils.lang_base(code) == guild_base]
    else:
        codes = sorted(locales)

    if current_lang and current_lang in codes[24:]:
        codes = [current_lang] + [c for c in codes if c != current_lang]

    for code in codes[:24]:
        data = locales.get(code) or {}
        options.append(
            discord.SelectOption(
                label=clip_modal(data.get("language_name", code), 100) or code,
                value=code,
                default=(code == current_lang),
            )
        )

    return options


def validate_draft(bot: commands.Bot, draft: EggDraft, create_edit_loc: dict) -> str | None:
    if draft.file is not None and draft.link is not None:
        return create_edit_loc["toomanyattach"]

    if draft.egg_id is None:
        if draft.text is None and draft.file is None and draft.link is None:
            return create_edit_loc["empty_create"]
    else:
        has_kept_existing = bool(
            draft.existing is not None
            and not draft.clear_attachment
            and (draft.existing.attach_path or draft.existing.attach_link)
        )
        has_media = draft.file is not None or draft.link is not None or has_kept_existing
        if draft.text is None and not has_media:
            return create_edit_loc["empty_create"]

    locales = getattr(bot, "locales", {}) or {}
    if draft.lang is not None and draft.lang not in locales:
        return create_edit_loc["bad_lang"]

    if draft.tags_raw is not None:
        _, tag_err = utils.parse_and_validate_tags(draft.tags_raw)
        if tag_err:
            return tag_err

    return None


def _rating_label(modal_loc: dict, rating: Rating) -> str:
    return {
        Rating.SAFE: modal_loc["rating_safe"],
        Rating.QUESTIONABLE: modal_loc["rating_questionable"],
        Rating.EXPLICIT: modal_loc["rating_explicit"],
    }[rating]


class EggStep1Modal(discord.ui.Modal):
    def __init__(self, bot: commands.Bot, lines: dict, draft: EggDraft, *, from_draft: bool = False):
        self.bot = bot
        self.lines = lines
        self.draft = draft
        self.from_draft = from_draft
        self.myloc = bot.get_lines("eggs/modal", lines)

        raw_title = (
            self.myloc["create_title"]
            if draft.egg_id is None
            else self.myloc["edit_title"].format(egg_id=draft.egg_id)
        )
        super().__init__(title=clip_modal(raw_title, 45) or "Egg")

        current_rating = draft.rating if (draft.egg_id is not None or from_draft) else None
        allowed_ratings, selected_rating = utils.modal_rating_options(
            draft.guild, draft.channel, current_rating=current_rating
        )

        is_edit = draft.egg_id is not None

        self.text_input = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder=clip_modal(self.myloc["text_placeholder"], 100),
            default=draft.text or None,
            required=False,
            max_length=4000,
        )
        self.file_input = discord.ui.FileUpload(
            required=False,
            min_values=0,
            max_values=1,
        )
        self.link_input = discord.ui.TextInput(
            style=discord.TextStyle.short,
            placeholder=clip_modal(self.myloc["link_placeholder"], 100),
            default=draft.link or None,
            required=False,
            max_length=2000,
        )
        self.rating_select = discord.ui.Select(
            placeholder=clip_modal(self.myloc["rating_placeholder"], 100),
            options=[
                discord.SelectOption(
                    label=clip_modal(_rating_label(self.myloc, r), 100) or r.value,
                    value=r.value,
                    default=(r == selected_rating),
                )
                for r in allowed_ratings
            ],
            min_values=1,
            max_values=1,
        )
        self.secret_checkbox = discord.ui.Checkbox(default=bool(draft.secret))

        self.add_item(
            discord.ui.Label(
                text=clip_modal(self.myloc["text"], 45) or "Text",
                description=clip_modal(self.myloc["text_desc"], 100),
                component=self.text_input,
            )
        )
        self.add_item(
            discord.ui.Label(
                text=clip_modal(self.myloc["file"], 45) or "File",
                description=clip_modal(
                    self.myloc["file_desc_edit" if is_edit else "file_desc"], 100
                ),
                component=self.file_input,
            )
        )
        self.add_item(
            discord.ui.Label(
                text=clip_modal(self.myloc["link"], 45) or "Link",
                description=clip_modal(
                    self.myloc["link_desc_edit" if is_edit else "link_desc"], 100
                ),
                component=self.link_input,
            )
        )
        self.add_item(
            discord.ui.Label(
                text=clip_modal(self.myloc["rating"], 45) or "Rating",
                description=clip_modal(self.myloc["rating_desc"], 100),
                component=self.rating_select,
            )
        )
        self.add_item(
            discord.ui.Label(
                text=clip_modal(self.myloc["secret"], 45) or "Secret",
                description=clip_modal(self.myloc["secret_desc"], 100),
                component=self.secret_checkbox,
            )
        )

    async def on_submit(self, ctx: discord.Interaction):
        if self.from_draft:
            await ctx.response.defer()
        else:
            await ctx.response.defer(ephemeral=True, thinking=True)

        create_edit_loc = self.bot.get_lines("eggs/create_edit", self.lines)
        text = (self.text_input.value or "").strip() or None
        raw_link = (self.link_input.value or "").strip() or None
        rating = Rating(self.rating_select.values[0])
        secret = bool(self.secret_checkbox.value)

        uploaded = self.file_input.values[0] if self.file_input.values else None
        file_error: str | None = None

        if uploaded is not None:
            content_type = utils.get_content_type(uploaded)
            if not uploaded.content_type or content_type not in {"image", "video", "audio"}:
                file_error = create_edit_loc["supported_only"]
            elif uploaded.size and uploaded.size > utils.UPLOAD_LIMIT:
                file_error = create_edit_loc["too_big"]
            else:
                try:
                    data = await uploaded.read()
                except discord.HTTPException:
                    file_error = create_edit_loc["could_not_scan"]
                else:
                    if len(data) > utils.UPLOAD_LIMIT:
                        file_error = create_edit_loc["too_big"]
                    else:
                        self.draft.file = UploadedFile(
                            filename=uploaded.filename or "upload.bin",
                            content_type=uploaded.content_type,
                            data=data,
                        )
                        self.draft.clear_attachment = False
                        if (
                            self.draft.existing is not None
                            and self.draft.existing.attach_link
                            and raw_link == self.draft.existing.attach_link
                        ):
                            raw_link = None

        if raw_link is None:
            self.draft.link = None
            if (
                uploaded is None
                and self.draft.file is None
                and self.draft.existing is not None
                and self.draft.existing.attach_link
            ):
                self.draft.clear_attachment = True
        else:
            self.draft.link = raw_link
            self.draft.clear_attachment = False

        self.draft.text = text
        self.draft.rating = rating
        self.draft.secret = secret

        err = file_error or validate_draft(self.bot, self.draft, create_edit_loc)
        view = EggDraftView(self.bot, self.lines, self.draft, error=err, can_submit=(err is None))
        await ctx.edit_original_response(view=view)


class EggStep2Modal(discord.ui.Modal):
    def __init__(self, bot: commands.Bot, lines: dict, draft: EggDraft):
        self.bot = bot
        self.lines = lines
        self.draft = draft
        self.myloc = bot.get_lines("eggs/modal", lines)

        super().__init__(title=clip_modal(self.myloc["step2_title"], 45) or "Credit & Language")

        is_edit = draft.egg_id is not None

        self.credit_input = discord.ui.TextInput(
            style=discord.TextStyle.short,
            placeholder=clip_modal(self.myloc["credit_placeholder"], 100),
            default=draft.credit or None,
            required=False,
            max_length=300,
        )
        self.lang_select = discord.ui.Select(
            placeholder=clip_modal(self.myloc["lang_placeholder"], 100),
            options=build_lang_options(
                bot,
                draft.guild,
                current_lang=draft.lang,
                server_default=draft.server_default_label,
                is_edit=is_edit,
            ),
            min_values=1,
            max_values=1,
        )
        default_tags = draft.tags_raw if draft.tags_raw is not None else (", ".join(draft.tags) or None)
        self.tags_input = discord.ui.TextInput(
            style=discord.TextStyle.short,
            placeholder=clip_modal(self.myloc["tags_placeholder"], 100),
            default=default_tags,
            required=False,
            max_length=120,
        )

        self.add_item(
            discord.ui.Label(
                text=clip_modal(self.myloc["credit"], 45) or "Media Credit",
                description=clip_modal(self.myloc["credit_desc"], 100),
                component=self.credit_input,
            )
        )
        self.add_item(
            discord.ui.Label(
                text=clip_modal(self.myloc["lang"], 45) or "Language",
                description=clip_modal(self.myloc["lang_desc"], 100),
                component=self.lang_select,
            )
        )
        self.add_item(
            discord.ui.Label(
                text=clip_modal(self.myloc["tags"], 45) or "Tags",
                description=clip_modal(self.myloc["tags_desc"], 100),
                component=self.tags_input,
            )
        )

        has_existing_media = bool(
            draft.existing is not None
            and (draft.existing.attach_path or draft.existing.attach_link)
        )
        replacing_media = bool(
            draft.file is not None
            or (
                draft.link is not None
                and (draft.existing is None or draft.link != draft.existing.attach_link)
            )
        )
        self.remove_checkbox: discord.ui.Checkbox | None = None
        if is_edit and has_existing_media and not replacing_media:
            self.remove_checkbox = discord.ui.Checkbox(default=bool(draft.clear_attachment))
            self.add_item(
                discord.ui.Label(
                    text=clip_modal(self.myloc["remove_attach"], 45) or "Remove Attachment",
                    description=clip_modal(self.myloc["remove_attach_desc"], 100),
                    component=self.remove_checkbox,
                )
            )

    async def on_submit(self, ctx: discord.Interaction):
        create_edit_loc = self.bot.get_lines("eggs/create_edit", self.lines)
        self.draft.credit = (self.credit_input.value or "").strip() or None

        lang_raw = (
            self.lang_select.values[0] if self.lang_select.values else SERVER_DEFAULT_VALUE
        )
        self.draft.lang = None if lang_raw in ("", SERVER_DEFAULT_VALUE) else lang_raw

        raw_tags = (self.tags_input.value or "").strip()
        parsed_tags, tag_err = utils.parse_and_validate_tags(raw_tags)
        if tag_err:
            self.draft.tags_raw = raw_tags
        else:
            self.draft.tags = parsed_tags
            self.draft.tags_raw = None

        if self.remove_checkbox is not None:
            if self.remove_checkbox.value:
                self.draft.clear_attachment = True
                self.draft.file = None
                self.draft.link = None
            else:
                self.draft.clear_attachment = False
                if (
                    self.draft.file is None
                    and self.draft.link is None
                    and self.draft.existing is not None
                    and self.draft.existing.attach_link
                ):
                    self.draft.link = self.draft.existing.attach_link

        err = validate_draft(self.bot, self.draft, create_edit_loc)
        if err:
            view = EggDraftView(self.bot, self.lines, self.draft, error=err, can_submit=False)
            await ctx.response.edit_message(view=view)
            return

        cog = self.bot.get_cog("Eggs")
        if cog is None:
            await ctx.response.edit_message(view=EggDraftView(self.bot, self.lines, self.draft))
            return

        await cog.submit_draft(ctx, self.lines, self.draft)


class EggDraftView(discord.ui.LayoutView):
    def __init__(
        self,
        bot: commands.Bot,
        lines: dict,
        draft: EggDraft,
        *,
        error: str | None = None,
        can_submit: bool = True,
    ):
        super().__init__(timeout=900)
        prev_view = draft._active_view
        if prev_view is not None and prev_view is not self:
            prev_view.stop()
        draft._active_view = self
        self.bot = bot
        self.lines = lines
        self.draft = draft
        self.myloc = bot.get_lines("eggs/modal", lines)

        is_edit = draft.egg_id is not None
        publish_label = self.myloc["save" if is_edit else "publish"]
        title_base = (
            self.myloc["draft_edit_title"].format(egg_id=draft.egg_id)
            if is_edit
            else self.myloc["draft_create_title"]
        )

        if draft.text:
            truncated_text = utils.truncate(draft.text, 400) or ""
            indented_text = "\n".join(f"  {line}" for line in truncated_text.splitlines())
            text_line = f"* **{self.myloc['draft_text']}**:\n{indented_text}"
        else:
            text_line = f"* **{self.myloc['draft_text']}**: {self.myloc['draft_none']}"

        if draft.file is not None:
            attach_val = f"📎 `{draft.file.filename}`"
        elif draft.link is not None:
            attach_val = f"🔗 {clip_modal(draft.link, 120)}"
        elif draft.clear_attachment:
            attach_val = self.myloc["draft_remove_attach"]
        elif draft.existing is not None and draft.existing.attach_path:
            attach_val = self.myloc["draft_keep_attach"]
        else:
            attach_val = self.myloc["draft_none"]

        locales = getattr(bot, "locales", {}) or {}
        if draft.lang is None:
            lang_val = draft.server_default_label
        else:
            lang_val = (locales.get(draft.lang) or {}).get("language_name", draft.lang)

        credit_val = clip_modal(draft.credit, 150) if draft.credit else self.myloc["draft_none"]
        secret_val = self.myloc["yes"] if draft.secret else self.myloc["no"]
        rating_val = _rating_label(self.myloc, draft.rating)
        if draft.tags:
            tags_val = " ".join(f"`#{t}`" for t in draft.tags)
        elif draft.tags_raw:
            tags_val = clip_modal(draft.tags_raw, 120) or self.myloc["draft_none"]
        else:
            tags_val = self.myloc["draft_none"]

        summary_lines = [
            text_line,
            f"* **{self.myloc['draft_attachment']}**: {attach_val}",
            f"* **{self.myloc['draft_rating']}**: {rating_val}",
            f"* **{self.myloc['draft_secret']}**: {secret_val}",
            f"* **{self.myloc['draft_credit']}**: {credit_val}",
            f"* **{self.myloc['draft_lang']}**: {lang_val}",
            f"* **{self.myloc['draft_tags']}**: {tags_val}",
        ]

        draft.eggboard = draft.existing.eggboard if draft.existing is not None else False
        draft.event = _match_draft_event(bot, draft)
        container = discord.ui.Container(accent_color=utils.get_egg_color(draft))
        container.add_item(discord.ui.TextDisplay(utils.brand_header(lines, utils.egg_title(draft, title_base))))
        if error:
            container.add_item(discord.ui.TextDisplay(f"⚠️ {error}"))
        container.add_item(discord.ui.TextDisplay("\n".join(summary_lines)))
        container.add_item(
            discord.ui.TextDisplay(
                f"-# {self.myloc['draft_hint'].format(publish=publish_label, extra=self.myloc['extra'])}"
            )
        )
        container.add_item(discord.ui.TextDisplay(utils.brand_footer(lines)))

        publish_btn = discord.ui.Button(
            label=publish_label,
            style=discord.ButtonStyle.primary,
            disabled=not can_submit,
        )
        publish_btn.callback = self.on_publish

        extra_btn = action_button(self.myloc["extra"], discord.ButtonStyle.secondary, self.on_extra)
        edit1_btn = action_button(self.myloc["edit_step1"], discord.ButtonStyle.secondary, self.on_edit_step1)
        cancel_btn = action_button(self.myloc["cancel"], discord.ButtonStyle.danger, self.on_cancel)

        row_buttons = [publish_btn, extra_btn, edit1_btn]
        if draft.file is not None:
            row_buttons.append(
                action_button(self.myloc["clear_file"], discord.ButtonStyle.secondary, self.on_clear_file)
            )
        row_buttons.append(cancel_btn)

        self.add_item(container)
        self.add_item(discord.ui.ActionRow(*row_buttons))

    async def on_publish(self, ctx: discord.Interaction):
        if self.draft.submitting:
            await ctx.response.defer()
            return
        cog = self.bot.get_cog("Eggs")
        if cog is None:
            return
        await cog.submit_draft(ctx, self.lines, self.draft)

    async def on_clear_file(self, ctx: discord.Interaction):
        self.draft.file = None
        if (
            self.draft.link is None
            and not self.draft.clear_attachment
            and self.draft.existing is not None
            and self.draft.existing.attach_link
        ):
            self.draft.link = self.draft.existing.attach_link
        create_edit_loc = self.bot.get_lines("eggs/create_edit", self.lines)
        err = validate_draft(self.bot, self.draft, create_edit_loc)
        view = EggDraftView(self.bot, self.lines, self.draft, error=err, can_submit=(err is None))
        await ctx.response.edit_message(view=view)

    async def on_extra(self, ctx: discord.Interaction):
        await ctx.response.send_modal(EggStep2Modal(self.bot, self.lines, self.draft))

    async def on_edit_step1(self, ctx: discord.Interaction):
        await ctx.response.send_modal(
            EggStep1Modal(self.bot, self.lines, self.draft, from_draft=True)
        )

    async def on_cancel(self, ctx: discord.Interaction):
        self.draft.file = None
        if self.draft._active_view is self:
            self.draft._active_view = None
        msg = self.myloc["cancelled_edit" if self.draft.egg_id is not None else "cancelled"]
        await ctx.response.edit_message(attachments=[], view=text_view(msg))
        self.stop()

    async def on_timeout(self):
        if self.draft._active_view is self:
            self.draft.file = None
            self.draft._active_view = None
