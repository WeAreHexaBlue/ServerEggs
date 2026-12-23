import collections
from dataclasses import dataclass, field
import re

import discord
from discord.ext import commands

import utils
from schema import Egg, Guild, Rating, UploadedFile
from utils.api import ApiError

from .base import LoopView, action_button, text_view


SERVER_DEFAULT_VALUE = "server_default"
MAX_EGG_TAGS = 3
MAX_TAG_LENGTH = 24
_VALID_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")


def normalize_tag(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip().lstrip("#").lower()
    cleaned = re.sub(r"[\s_]+", "-", cleaned)
    cleaned = re.sub(r"[^a-z0-9-]", "", cleaned)
    cleaned = re.sub(r"-+", "-", cleaned).strip("-")
    if not cleaned or len(cleaned) > MAX_TAG_LENGTH:
        return None
    return cleaned if _VALID_TAG_RE.match(cleaned) else None


def parse_and_validate_tags(raw: str | None) -> tuple[list[str], str | None]:
    if raw is None or not raw.strip():
        return [], None
    tokens = [tok.strip() for tok in re.split(r"[\s,]+", raw) if tok.strip()]
    out: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        norm = normalize_tag(token)
        if norm is None:
            return (
                [],
                f'Invalid tag "{token}". Use lowercase letters, numbers, and hyphens (max {MAX_TAG_LENGTH} chars).',
            )
        if norm in seen:
            continue
        seen.add(norm)
        out.append(norm)
    if len(out) > MAX_EGG_TAGS:
        return [], f"An Egg can have at most {MAX_EGG_TAGS} tags."
    return out, None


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
    file: UploadedFile | None = None
    link: str | None = None
    rating: Rating = Rating.SAFE
    secret: bool = False
    credit: str | None = None
    lang: str | None = None
    tags: list[str] = field(default_factory=list)
    tags_raw: str | None = None
    clear_attachment: bool = False
    server_default_label: str = "Server Default"
    submitting: bool = False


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
        _, tag_err = parse_and_validate_tags(draft.tags_raw)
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
        parsed_tags, tag_err = parse_and_validate_tags(raw_tags)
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
        super().__init__(timeout=300)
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

        text_val = utils.truncate(draft.text, 400) if draft.text else self.myloc["draft_none"]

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
            f"* **{self.myloc['draft_text']}**: {text_val}",
            f"* **{self.myloc['draft_attachment']}**: {attach_val}",
            f"* **{self.myloc['draft_rating']}**: {rating_val}",
            f"* **{self.myloc['draft_secret']}**: {secret_val}",
            f"* **{self.myloc['draft_credit']}**: {credit_val}",
            f"* **{self.myloc['draft_lang']}**: {lang_val}",
            f"* **{self.myloc['draft_tags']}**: {tags_val}",
        ]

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
        msg = self.myloc["cancelled_edit" if self.draft.egg_id is not None else "cancelled"]
        await ctx.response.edit_message(attachments=[], view=text_view(msg))
        self.stop()

    async def on_timeout(self):
        self.draft.file = None


def restore_media_gallery_attachments(view: discord.ui.LayoutView, message: discord.Message) -> None:
    url_to_name: dict[str, str] = {}
    for att in getattr(message, "attachments", ()) or ():
        filename = getattr(att, "filename", None)
        if not filename:
            continue
        url = getattr(att, "url", None)
        proxy_url = getattr(att, "proxy_url", None)
        if url:
            url_to_name[url.split("?", 1)[0]] = filename
        if proxy_url:
            url_to_name[proxy_url.split("?", 1)[0]] = filename

    if not url_to_name:
        return

    for child in view.walk_children():
        if isinstance(child, discord.ui.MediaGallery):
            for item in child.items:
                media = getattr(item, "media", None)
                media_url = getattr(media, "url", None)
                if not media_url or media_url.startswith("attachment://"):
                    continue
                filename = url_to_name.get(media_url.split("?", 1)[0])
                if filename:
                    media.url = f"attachment://{filename}"


_restore_media_gallery_attachments = restore_media_gallery_attachments


def _sync_egg_stats(target: Egg, updated_egg: Egg, vote_score: int) -> None:
    target.vote_score = vote_score
    target.collections_count = updated_egg.collections_count
    target.battle_wins_count = updated_egg.battle_wins_count
    target.battle_losses_count = updated_egg.battle_losses_count
    target.battle_ties_count = updated_egg.battle_ties_count


class EggVoteButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:egg:vote:(?P<egg_id>\d+):(?P<dir>up|down)",
):
    def __init__(
        self,
        egg_id: int,
        direction: str,
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    ):
        self.egg_id = egg_id
        self.direction = direction
        emoji = "⬆️" if direction == "up" else "⬇️"
        super().__init__(
            discord.ui.Button(
                emoji=emoji,
                style=style,
                custom_id=f"seggs:egg:vote:{egg_id}:{direction}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(
            int(match["egg_id"]),
            match["dir"],
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        _, send_loc = await ctx.client.get_section(ctx, "eggs/send")

        value = 1 if self.direction == "up" else -1
        try:
            updated_egg, vote_score, _my_vote, action = await ctx.client.api.vote_egg(
                self.egg_id,
                voter_id=ctx.user.id,
                value=value,
            )
        except ApiError as err:
            msg = send_loc["not_found"].format(egg_id=self.egg_id) if err.code == "not_found" else err.message
            await ctx.response.send_message(msg, ephemeral=True)
            return

        confirm_key = {
            "upvoted": "vote_upvoted",
            "downvoted": "vote_downvoted",
            "removed": "vote_removed",
        }.get(action, "vote_upvoted")
        confirm_msg = send_loc[confirm_key].format(egg_id=self.egg_id, score=vote_score)

        parent_view = getattr(self, "view", None)
        if isinstance(parent_view, GetEgg) or (
            hasattr(parent_view, "egg")
            and hasattr(parent_view, "collected")
            and hasattr(parent_view, "send_loc")
        ):
            _sync_egg_stats(parent_view.egg, updated_egg, vote_score)
            stats_item = parent_view.find_item(utils.EGG_STATS_COMPONENT_ID)
            if isinstance(stats_item, discord.ui.TextDisplay):
                stats_loc = getattr(parent_view, "myloc", None) or parent_view.send_loc
                stats_item.content = utils.egg_stats_block(
                    stats_loc,
                    updated_egg,
                    collected=parent_view.collected,
                )
                edited = False
                try:
                    await ctx.response.edit_message(view=parent_view)
                    edited = True
                except discord.DiscordException:
                    pass
                if edited:
                    await ctx.followup.send(confirm_msg, ephemeral=True)
                    return

        if isinstance(parent_view, EggLoop):
            for item in parent_view.items:
                if item.id == self.egg_id:
                    _sync_egg_stats(item, updated_egg, vote_score)

            if parent_view.items and parent_view.items[0].id == self.egg_id:
                stats_item = parent_view.find_item(utils.EGG_STATS_COMPONENT_ID)
                if isinstance(stats_item, discord.ui.TextDisplay):
                    stats_item.content = utils.egg_stats_block(parent_view.send_loc, updated_egg)
                    edited = False
                    try:
                        await ctx.response.edit_message(view=parent_view)
                        edited = True
                    except discord.DiscordException:
                        pass
                    if edited:
                        await ctx.followup.send(confirm_msg, ephemeral=True)
                        return
            else:
                if not ctx.response.is_done():
                    await ctx.response.send_message(confirm_msg, ephemeral=True)
                else:
                    await ctx.followup.send(confirm_msg, ephemeral=True)
                return

        if ctx.message is not None and not ctx.response.is_done():
            edited = False
            try:
                rebuilt = discord.ui.LayoutView.from_message(ctx.message, timeout=None)
                _restore_media_gallery_attachments(rebuilt, ctx.message)
                stats_item = rebuilt.find_item(utils.EGG_STATS_COMPONENT_ID)
                if isinstance(stats_item, discord.ui.TextDisplay):
                    new_content = utils.update_stats_vote_score(stats_item.content, vote_score)
                    if new_content is not None:
                        stats_item.content = new_content
                        await ctx.response.edit_message(view=rebuilt)
                        edited = True
            except discord.DiscordException:
                pass
            if edited:
                await ctx.followup.send(confirm_msg, ephemeral=True)
                return

        if not ctx.response.is_done():
            await ctx.response.send_message(confirm_msg, ephemeral=True)
        else:
            await ctx.followup.send(confirm_msg, ephemeral=True)


class EggReportButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:egg:report:(?P<egg_id>\d+)",
):
    def __init__(
        self,
        egg_id: int,
        label: str = "Report",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.danger,
    ):
        self.egg_id = egg_id
        super().__init__(
            discord.ui.Button(
                label=label,
                style=style,
                custom_id=f"seggs:egg:report:{egg_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(
            int(match["egg_id"]),
            label=item.label or "Report",
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        lines, _ = await ctx.client.get_section(ctx, "eggs/report")
        await ctx.response.send_modal(ReportEgg(ctx.client, lines, self.egg_id, False))


class EggRollButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:egg:roll:(?P<rating>any|SAFE|QUESTIONABLE|EXPLICIT)",
):
    def __init__(
        self,
        rating: Rating | str | None = None,
        label: str = "Roll Another",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.primary,
    ):
        rating_key = rating.value if isinstance(rating, Rating) else (rating or "any")
        self.rating_key = rating_key
        super().__init__(
            discord.ui.Button(
                emoji="🎲",
                label=label,
                style=style,
                custom_id=f"seggs:egg:roll:{rating_key}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(
            match["rating"],
            label=item.label or "Roll Another",
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        eggs_cog = ctx.client.get_cog("Eggs")
        if eggs_cog is None:
            return

        rating = None if self.rating_key == "any" else Rating(self.rating_key)
        await eggs_cog.send(ctx, None, rating)


class EggBattleButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:egg:battle:(?P<egg_id>\d+)",
):
    def __init__(
        self,
        egg_id: int,
        label: str | None = None,
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    ):
        self.egg_id = egg_id
        super().__init__(
            discord.ui.Button(
                emoji="⚔️",
                label=label,
                style=style,
                custom_id=f"seggs:egg:battle:{egg_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(
            int(match["egg_id"]),
            label=item.label,
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        _, send_loc = await ctx.client.get_section(ctx, "eggs/send")
        if ctx.guild is None:
            await ctx.response.send_message(send_loc["button"]["battle_guild_only"], ephemeral=True)
            return

        if not await utils.ensure_not_ratelimited(ctx, "battle"):
            return

        await ctx.response.defer()

        battles_cog = ctx.client.get_cog("Battles")
        if battles_cog is None:
            return

        lines, myloc = await ctx.client.get_section(ctx, "battles/battle")
        try:
            battle = await ctx.client.api.create_battle(
                guild_id=ctx.guild.id,
                is_nsfw=utils.channel_is_nsfw(ctx.channel),
                egg_a_id=self.egg_id,
                is_challenge=False,
                allow_secret=True,
            )
        except ApiError as err:
            await battles_cog._send_api_error(
                ctx,
                lines,
                myloc,
                err,
                egg_id=self.egg_id,
                ephemeral=True,
            )
            return

        await battles_cog.start_battle(ctx, battle)


class AutoDropCollectButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:autodrop:claim:(?P<egg_id>\d+)",
):
    def __init__(
        self,
        egg_id: int,
        label: str = "Collect",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.success,
        disabled: bool = False,
    ):
        self.egg_id = egg_id
        super().__init__(
            discord.ui.Button(
                emoji="✅" if disabled else "🥚",
                label=label,
                style=style,
                disabled=disabled,
                custom_id=f"seggs:autodrop:claim:{egg_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(
            int(match["egg_id"]),
            label=item.label or "Collect",
            style=item.style,
            disabled=item.disabled,
        )

    async def callback(self, ctx: discord.Interaction):
        if ctx.guild is None or ctx.message is None:
            return

        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer(ephemeral=True)
        _, boost_loc = await ctx.client.get_section(ctx, "boost")

        try:
            res = await ctx.client.api.claim_auto_drop_egg(
                self.egg_id,
                user_id=ctx.user.id,
                message_id=ctx.message.id,
                guild_id=ctx.guild.id,
            )
        except ApiError as err:
            await ctx.followup.send(err.message, ephemeral=True)
            return

        if res.get("already_owned"):
            await ctx.followup.send(
                boost_loc["auto_drop_already_owned"].format(egg_id=self.egg_id),
                ephemeral=True,
            )
            return

        claimed = bool(res.get("claimed"))
        claimer_name: str | None = None
        if claimed:
            claimer_name = discord.utils.escape_markdown(ctx.user.display_name)
        else:
            raw_claimer_id = res.get("claimed_by_user_id")
            if raw_claimer_id:
                claimer = await utils.get_or_fetch_user(ctx.client, int(raw_claimer_id))
                if claimer is not None:
                    claimer_name = discord.utils.escape_markdown(claimer.display_name)

        try:
            guild_cfg = await ctx.client.api.get_guild(ctx.guild.id)
            guild_lang = guild_cfg.lang if guild_cfg else "en"
        except ApiError:
            guild_lang = "en"
        guild_locale = utils.pick_locale(ctx.client.locales, guild_lang)
        guild_lines = utils.resolve_tokens(
            guild_locale["lines"],
            utils.token_resolvers(ctx.client.locales, guild_lang),
        )
        guild_boost_loc = ctx.client.get_lines("boost", guild_lines)

        try:
            rebuilt = discord.ui.LayoutView.from_message(ctx.message, timeout=None)
            _restore_media_gallery_attachments(rebuilt, ctx.message)
            target_id = f"seggs:autodrop:claim:{self.egg_id}"
            already_disabled = False
            for child in rebuilt.walk_children():
                if isinstance(child, discord.ui.Button) and child.custom_id == target_id:
                    already_disabled = bool(child.disabled)
                    child.disabled = True
                    child.style = discord.ButtonStyle.secondary
                    child.emoji = "✅"
                    child.label = guild_boost_loc["auto_drop_claimed_btn"]
            header = rebuilt.find_item(utils.AUTO_DROP_HEADER_COMPONENT_ID)
            if (
                isinstance(header, discord.ui.TextDisplay)
                and claimer_name
                and not already_disabled
                and guild_boost_loc["auto_drop_claimed_marker"] not in header.content
            ):
                header.content = (
                    f"{header.content} · "
                    f"{guild_boost_loc['auto_drop_claimed_by'].format(user=claimer_name)}"
                )
            await ctx.message.edit(view=rebuilt)
        except discord.HTTPException:
            pass

        msg_key = "auto_drop_claimed_success" if claimed else "auto_drop_already_claimed"
        await ctx.followup.send(
            boost_loc[msg_key].format(egg_id=self.egg_id),
            ephemeral=True,
        )


class CreateEgg(discord.ui.LayoutView):
    def __init__(self, container: discord.ui.Container):
        super().__init__(timeout=None)

        self.add_item(container)


class PreEggify(discord.ui.View):
    def __init__(
        self,
        bot: commands.Bot,
        lines: dict,
        text: str | None,
        file: discord.Attachment | None,
        link: str | None,
        *,
        guild: Guild | None = None,
        channel=None,
    ):
        super().__init__(timeout=900)

        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("eggs/eggify", lines)
        self.text = text
        self.file = file
        self.link = link
        self.guild = guild
        self.channel = channel

        self.confirm.label = self.myloc["confirm"]
        self.cancel.label = self.myloc["cancel"]

    @discord.ui.button(style=discord.ButtonStyle.primary)
    async def confirm(self, ctx: discord.Interaction, button: discord.ui.Button):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        default_name = utils.pick_locale(self.bot.locales, ctx.locale.value).get("lang_default", "Server Default")
        await ctx.response.send_modal(
            Eggify(
                self.bot,
                self.lines,
                self.text,
                self.file,
                self.link,
                server_default=default_name,
                guild=self.guild,
                channel=self.channel,
            )
        )

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def cancel(self, ctx: discord.Interaction, button: discord.ui.Button):
        await ctx.response.edit_message(content=self.myloc["cancelled"], embed=None, attachments=[], view=None)


class Eggify(discord.ui.Modal):
    SERVER_DEFAULT_VALUE = SERVER_DEFAULT_VALUE

    def __init__(
        self,
        bot: commands.Bot,
        lines: dict,
        text: str | None,
        file: discord.Attachment | None,
        link: str | None,
        *,
        server_default: str = "Server Default",
        guild: Guild | None = None,
        channel=None,
    ):
        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("eggs/eggify", lines)

        self.text = text
        self.file = file
        self.link = link

        super().__init__(title=clip_modal(self.myloc["title"], 45) or "Create Egg")

        allowed_ratings, default_rating = utils.modal_rating_options(guild, channel)
        rating_names = {
            Rating.SAFE: self.myloc["rating_safe"],
            Rating.QUESTIONABLE: self.myloc["rating_questionable"],
            Rating.EXPLICIT: self.myloc["rating_explicit"],
        }

        is_text_only = self.file is None and self.link is None

        self.eggtext = discord.ui.TextInput(
            placeholder=clip_modal(self.myloc["text_placeholder"], 100),
            default=text or None,
            required=is_text_only,
            max_length=4000,
            style=discord.TextStyle.paragraph,
        )

        self.credit = discord.ui.TextInput(
            placeholder=clip_modal(self.myloc["credit_placeholder"], 100),
            required=False,
            max_length=300,
            style=discord.TextStyle.short,
        )

        self.secret = discord.ui.Label(
            text=clip_modal(self.myloc["secret"], 45) or "Secret",
            description=clip_modal(self.myloc["secret_desc"], 100),
            component=discord.ui.Checkbox(),
        )

        self.rating = discord.ui.Label(
            text=clip_modal(self.myloc["rating"], 45) or "Rating",
            description=clip_modal(self.myloc["rating_desc"], 100),
            component=discord.ui.Select(
                placeholder=clip_modal(self.myloc["rating_placeholder"], 100),
                options=[
                    discord.SelectOption(
                        label=clip_modal(rating_names[r], 100) or r.value,
                        value=r.value,
                        default=(r == default_rating),
                    )
                    for r in allowed_ratings
                ],
            ),
        )

        self.lang = discord.ui.Label(
            text=clip_modal(self.myloc["lang"], 45) or "Language",
            description=clip_modal(self.myloc["lang_desc"], 100),
            component=discord.ui.Select(
                placeholder=clip_modal(self.myloc["lang_placeholder"], 100),
                options=build_lang_options(
                    bot,
                    guild,
                    current_lang=None,
                    server_default=server_default,
                    is_edit=False,
                ),
            ),
        )

        text_label = self.myloc["text_required"] if is_text_only else self.myloc["text"]
        self.add_item(
            discord.ui.Label(
                text=clip_modal(text_label, 45) or "Egg Text",
                component=self.eggtext,
            )
        )
        self.add_item(
            discord.ui.Label(
                text=clip_modal(self.myloc["credit"], 45) or "Media Credit",
                component=self.credit,
            )
        )
        self.add_item(self.secret)
        self.add_item(self.rating)
        self.add_item(self.lang)

    async def on_submit(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "create"):
            return

        await ctx.response.edit_message(content=self.myloc["continued"], view=None)

        lang_raw = self.lang.component.values[0] if self.lang.component.values else self.SERVER_DEFAULT_VALUE
        lang = None if lang_raw in ("", self.SERVER_DEFAULT_VALUE) else lang_raw

        if lang is not None and lang not in self.bot.locales:
            bad_lang = self.bot.get_lines("eggs/create_edit", self.lines)["bad_lang"]
            await ctx.followup.send(bad_lang)
            return

        credit = (self.credit.value or "").strip() or None
        text = (self.eggtext.value or "").strip() or None

        cog = self.bot.get_cog("Eggs")
        if cog is None:
            return
        await cog.create_or_edit(
            ctx,
            None,
            text,
            self.file,
            self.link,
            Rating(self.rating.component.values[0]),
            self.secret.component.value,
            lang=lang,
            credit=credit,
            skip_ratelimit=True,
        )


class GetEgg(discord.ui.LayoutView):
    def __init__(
        self,
        bot: commands.Bot,
        lines: dict,
        egg,
        container: discord.ui.Container,
        *,
        collected: bool = False,
        allow_roll: bool = False,
        roll_rating: Rating | None = None,
        allow_battle: bool = False,
    ):
        super().__init__(timeout=None)

        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("eggs/send", lines)
        self.egg = egg
        self.collected = collected

        buttons: list[discord.ui.Item] = [
            EggVoteButton(egg.id, "up"),
            EggVoteButton(egg.id, "down"),
        ]
        if allow_roll:
            buttons.append(EggRollButton(roll_rating, label=self.myloc["button"]["roll"]))
        if allow_battle:
            buttons.append(EggBattleButton(egg.id, label=self.myloc["button"]["battle"]))
        buttons.append(EggReportButton(egg.id, self.myloc["button"]["report"]))

        self.add_item(container)
        self.add_item(discord.ui.ActionRow(*buttons))


class EggboardView(discord.ui.LayoutView):
    def __init__(
        self,
        bot: commands.Bot,
        lines: dict,
        egg: Egg,
        container: discord.ui.Container,
        *,
        source_channel_id: int,
        reaction_count: int,
        jump_url: str,
        emoji: str = "🥚",
    ):
        super().__init__(timeout=None)
        send_loc = bot.get_lines("eggs/send", lines)
        board_loc = bot.get_lines("eggboard", lines)

        self.add_item(
            discord.ui.TextDisplay(
                utils.eggboard_header_text(reaction_count, source_channel_id, emoji),
                id=utils.EGGBOARD_HEADER_COMPONENT_ID,
            )
        )
        self.add_item(container)
        self.add_item(
            discord.ui.ActionRow(
                EggVoteButton(egg.id, "up"),
                EggVoteButton(egg.id, "down"),
                EggBattleButton(egg.id),
                discord.ui.Button(label=board_loc["jump_button"], url=jump_url),
                EggReportButton(egg.id, send_loc["button"]["report"]),
            )
        )


class EggLoop(LoopView):
    def __init__(
        self,
        bot: commands.Bot,
        lines: dict,
        myloc: dict,
        user: discord.User,
        eggs: collections.deque,
        *,
        guild=None,
        reveal_private: bool = False,
    ):
        super().__init__(user, eggs, myloc["not_yours"])

        self.bot = bot
        self.lines = lines
        self.myloc = myloc
        self.send_loc = bot.get_lines("eggs/send", lines)
        self.guild = guild
        self.reveal_private = reveal_private
        self.sfile = None

    @classmethod
    async def create(
        cls,
        bot: commands.Bot,
        lines: dict,
        myloc: dict,
        user: discord.User,
        eggs: collections.deque,
        *,
        guild=None,
        reveal_private: bool = False,
    ):
        self = cls(bot, lines, myloc, user, eggs, guild=guild, reveal_private=reveal_private)
        await self.refresh()
        return self

    async def interaction_check(self, ctx: discord.Interaction) -> bool:
        custom_id = ctx.data.get("custom_id") if isinstance(ctx.data, dict) else None
        if isinstance(custom_id, str) and (
            custom_id.startswith("seggs:egg:vote:") or custom_id.startswith("seggs:egg:battle:")
        ):
            return True

        return await super().interaction_check(ctx)

    async def refresh(self) -> discord.File | None:
        egg = self.items[0]
        creator = await utils.get_or_fetch_user(self.bot, egg.creator_id)
        container, sfile = await utils.get_egg_layout(
            self.bot,
            self.lines,
            egg,
            creator,
            guild=self.guild,
            include_links=True,
            reveal_private=self.reveal_private,
        )

        self.sfile = sfile

        self.reset_children()

        prev, next_btn = self.pager_buttons()
        row_items: list[discord.ui.Item] = [
            prev,
            next_btn,
            EggVoteButton(egg.id, "up"),
            EggVoteButton(egg.id, "down"),
        ]
        if self.guild is not None:
            row_items.append(EggBattleButton(egg.id))

        self.add_item(container)
        self.add_item(discord.ui.ActionRow(*row_items))

        return sfile

    async def respond(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer()

        sfile = await self.refresh()

        await ctx.edit_original_response(view=self, attachments=[sfile] if sfile else [])


class DeleteEgg(discord.ui.LayoutView):
    def __init__(self, bot: commands.Bot, lines: dict, egg, container: discord.ui.Container):
        super().__init__(timeout=60)

        self.bot = bot
        self.myloc = bot.get_lines("eggs/delete", lines)
        self.egg = egg

        buttons = [
            action_button(self.myloc["confirm"], discord.ButtonStyle.danger, self.confirm),
            action_button(self.myloc["cancel"], discord.ButtonStyle.secondary, self.cancel),
        ]

        self.add_item(container)
        self.add_item(discord.ui.ActionRow(*buttons))

    async def confirm(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer()

        eggid = self.egg.id
        can_manage = (
            (ctx.user.id == self.egg.creator_id)
            or (bool(ctx.guild) and ctx.permissions.manage_guild and self.egg.origin_id == ctx.guild.id)
            or await utils.is_global_mod(self.bot, ctx.user.id)
        )

        try:
            deleted = await utils.egg_delete(self.bot, eggid, actor_id=ctx.user.id, can_manage=can_manage)
        except ApiError as err:
            msg = self.myloc["cannot"] if err.code == "cannot" else err.message
            await ctx.edit_original_response(attachments=[], view=text_view(msg))
            return

        if not deleted:
            await ctx.edit_original_response(attachments=[], view=text_view(self.myloc["not_found"].format(egg_id=eggid)))
            return

        await ctx.edit_original_response(attachments=[], view=text_view(self.myloc["success"].format(egg_id=eggid)))

    async def cancel(self, ctx: discord.Interaction):
        await ctx.response.edit_message(attachments=[], view=text_view(self.myloc["cancelled"]))


class PreReportEgg(discord.ui.LayoutView):
    def __init__(self, bot: commands.Bot, lines: dict, egg, container: discord.ui.Container):
        super().__init__(timeout=60)

        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("eggs/report", lines)
        self.egg = egg

        buttons = [
            action_button(self.myloc["confirm"], discord.ButtonStyle.danger, self.confirm),
            action_button(self.myloc["cancel"], discord.ButtonStyle.secondary, self.cancel),
        ]

        self.add_item(container)
        self.add_item(discord.ui.ActionRow(*buttons))

    async def confirm(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.send_modal(ReportEgg(self.bot, self.lines, self.egg))

    async def cancel(self, ctx: discord.Interaction):
        await ctx.response.edit_message(attachments=[], view=text_view(self.myloc["cancelled"]))


class ReportEgg(discord.ui.Modal):
    def __init__(self, bot: commands.Bot, lines: dict, egg, from_report_command=True):
        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("eggs/report", lines)
        self.egg_id = egg.id if hasattr(egg, "id") else int(egg)
        self.from_report_command = from_report_command

        super().__init__(title=clip_modal(self.myloc["title"].format(egg_id=self.egg_id), 45) or f"Report #{self.egg_id}")

        self.reason = discord.ui.Label(
            text=self.myloc["rule"],
            description=self.myloc["rule_desc"],
            component=discord.ui.Select(
                placeholder=self.myloc["rule_placeholder"],
                options=[
                    discord.SelectOption(label=self.myloc["rules"]["bad_rating"], description=self.myloc["rules"]["bad_rating_desc"]),
                    discord.SelectOption(label=self.myloc["rules"]["hateful"], description=self.myloc["rules"]["hateful_desc"]),
                    discord.SelectOption(label=self.myloc["rules"]["other"], description=self.myloc["rules"]["other_desc"]),
                ],
            ),
        )

        self.specify = discord.ui.TextInput(
            label=self.myloc["other"],
            required=False,
            max_length=200,
            placeholder=self.myloc["other_placeholder"],
        )

        self.add_item(self.reason)
        self.add_item(self.specify)

    async def finish(self, ctx: discord.Interaction, key: str):
        content = self.myloc[key].format(egg_id=self.egg_id)

        if self.from_report_command:
            await ctx.edit_original_response(attachments=[], view=text_view(content))
        else:
            await ctx.followup.send(content=content, ephemeral=True)

    async def on_submit(self, ctx: discord.Interaction):
        reason = self.reason.component.values[0]
        extra = (self.specify.value or "").strip()
        if reason == self.myloc["rules"]["other"]:
            if not extra:
                await ctx.response.send_message(self.myloc["empty_reason"], ephemeral=True)
                return
            reason = extra
        elif extra:
            reason = utils.truncate(f"{reason}: {extra}", 200)

        if not await utils.ensure_not_ratelimited(ctx, "report"):
            return

        await ctx.response.defer(ephemeral=True)

        try:
            await self.bot.api.create_report(
                egg_id=self.egg_id,
                reporter_id=ctx.user.id,
                reason=reason,
            )
        except ApiError as err:
            if err.code == "already":
                await self.finish(ctx, "already")
            elif err.code == "not_found":
                await self.finish(ctx, "not_found")
            elif self.from_report_command:
                await ctx.edit_original_response(attachments=[], view=text_view(err.message))
            else:
                await ctx.followup.send(content=err.message, ephemeral=True)
            return

        try:
            await ctx.user.send(self.myloc["receipt"].format(egg_id=self.egg_id, reason=reason))
        except discord.HTTPException:
            pass

        await self.finish(ctx, "success")
