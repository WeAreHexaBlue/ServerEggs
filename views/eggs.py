import collections
import re

import discord
from discord.ext import commands

import utils
from schema import Rating
from utils.api import ApiError

from .base import ExtraAttachmentButton, LoopView, action_button, text_view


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


class CreateEgg(discord.ui.LayoutView):
    def __init__(self, myloc: dict, egg_id: int, container: discord.ui.Container, file=None, link=None):
        super().__init__(timeout=None)

        self.add_item(container)

        if file or link:
            self.add_item(discord.ui.ActionRow(
                ExtraAttachmentButton(egg_id, myloc["show_extra_attachment"], file=file, link=link)
            ))


class PreEggify(discord.ui.View):
    def __init__(self, bot: commands.Bot, lines: dict, text: str | None, file: discord.Attachment | None, link: str | None):
        super().__init__(timeout=None)

        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("eggs/eggify", lines)
        self.text = text
        self.file = file
        self.link = link

        self.confirm.label = self.myloc["confirm"]
        self.cancel.label = self.myloc["cancel"]

    @discord.ui.button(style=discord.ButtonStyle.primary)
    async def confirm(self, ctx: discord.Interaction, button: discord.ui.Button):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        default_name = utils.pick_locale(self.bot.locales, ctx.locale.value).get("lang_default", "Server Default")
        await ctx.response.send_modal(Eggify(self.bot, self.lines, self.text, self.file, self.link, server_default=default_name))

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def cancel(self, ctx: discord.Interaction, button: discord.ui.Button):
        await ctx.response.edit_message(content=self.myloc["cancelled"], embed=None, attachments=[], view=None)


class Eggify(discord.ui.Modal):
    SERVER_DEFAULT_VALUE = "server_default"

    def __init__(self, bot: commands.Bot, lines: dict, text: str | None, file: discord.Attachment | None, link: str | None, *, server_default: str = "Server Default"):
        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("eggs/eggify", lines)

        self.text = text
        self.file = file
        self.link = link

        super().__init__(title=self.myloc["title"])

        self.eggtext = discord.ui.TextInput(
            label=self.myloc["text"],
            placeholder=self.myloc["text_placeholder"],
            default=text,
            required=False,
            style=discord.TextStyle.paragraph,
        )

        self.credit = discord.ui.TextInput(
            label=self.myloc["credit"],
            placeholder=self.myloc["credit_placeholder"],
            required=False,
            max_length=300,
            style=discord.TextStyle.short,
        )

        self.secret = discord.ui.Label(
            text=self.myloc["secret"],
            description=self.myloc["secret_desc"],
            component=discord.ui.Checkbox(),
        )

        self.rating = discord.ui.Label(
            text=self.myloc["rating"],
            description=self.myloc["rating_desc"],
            component=discord.ui.Select(
                placeholder=self.myloc["rating_placeholder"],
                options=[
                    discord.SelectOption(label=self.myloc["rating_safe"], value=Rating.SAFE.value),
                    discord.SelectOption(label=self.myloc["rating_questionable"], value=Rating.QUESTIONABLE.value),
                    discord.SelectOption(label=self.myloc["rating_explicit"], value=Rating.EXPLICIT.value),
                ],
            ),
        )

        self.lang = discord.ui.Label(
            text=self.myloc["lang"],
            description=self.myloc["lang_desc"],
            component=discord.ui.Select(
                placeholder=self.myloc["lang_placeholder"],
                options=[
                    discord.SelectOption(label=server_default, value=self.SERVER_DEFAULT_VALUE, default=True),
                    *[
                        discord.SelectOption(label=data.get("language_name", code), value=code)
                        for code, data in sorted(bot.locales.items())
                    ][:24],
                ],
            ),
        )

        self.add_item(self.eggtext)
        self.add_item(self.credit)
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

        cog = self.bot.get_cog("Eggs")
        await cog.create_or_edit(
            ctx,
            None,
            self.eggtext.value,
            self.file,
            self.link,
            Rating(self.rating.component.values[0]),
            self.secret.component.value,
            lang=lang,
            credit=credit,
            skip_ratelimit=True,
        )


class GetEgg(discord.ui.LayoutView):
    def __init__(self, bot: commands.Bot, lines: dict, egg, guild, creator: discord.User | None, container: discord.ui.Container, file=None, link=None):
        super().__init__(timeout=None)

        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("eggs/send", lines)
        self.egg = egg

        buttons = []

        if file or link:
            buttons.append(ExtraAttachmentButton(
                egg.id,
                self.myloc["button"]["show_extra_attachment"],
                file=file,
                link=link,
            ))

        buttons.append(EggReportButton(egg.id, self.myloc["button"]["report"]))

        origin_invite = egg.origin_invite if egg.origin_id else None

        if origin_invite is not None and (guild.view_join_button if guild else True):
            buttons.append(discord.ui.Button(
                label=self.myloc["button"]["origin"],
                url=origin_invite,
            ))

        if creator is not None and egg.creator_id is not None and egg.creator_public:
            buttons.append(discord.ui.Button(
                label=self.myloc["button"]["creator"],
                url=f"https://discord.com/users/{creator.id}",
            ))

        self.add_item(container)
        self.add_item(discord.ui.ActionRow(*buttons))


class EggLoop(LoopView):
    def __init__(self, bot: commands.Bot, lines: dict, myloc: dict, user: discord.User, eggs: collections.deque):
        super().__init__(user, eggs, myloc["not_yours"])

        self.bot = bot
        self.lines = lines
        self.myloc = myloc
        self.sfile = None

    @classmethod
    async def create(cls, bot: commands.Bot, lines: dict, myloc: dict, user: discord.User, eggs: collections.deque):
        self = cls(bot, lines, myloc, user, eggs)
        await self.refresh()
        return self

    async def refresh(self) -> discord.File | None:
        egg = self.items[0]
        container, sfile, vfile, vlink = await utils.get_egg_layout(self.bot, self.lines, egg)

        self.sfile = sfile

        self.reset_children()

        prev, next_btn = self.pager_buttons()
        buttons = [prev]

        if vfile or vlink:
            buttons.append(ExtraAttachmentButton(
                egg.id,
                self.myloc["show_extra_attachment"],
                style=discord.ButtonStyle.secondary,
                file=vfile,
                link=vlink,
            ))

        buttons.append(next_btn)

        self.add_item(container)
        self.add_item(discord.ui.ActionRow(*buttons))

        return sfile

    async def respond(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer()

        sfile = await self.refresh()

        await ctx.edit_original_response(view=self, attachments=[sfile] if sfile else [])


class DeleteEgg(discord.ui.LayoutView):
    def __init__(self, bot: commands.Bot, lines: dict, egg, container: discord.ui.Container, file=None, link=None):
        super().__init__(timeout=60)

        self.bot = bot
        self.myloc = bot.get_lines("eggs/delete", lines)
        self.egg = egg

        buttons = [action_button(self.myloc["confirm"], discord.ButtonStyle.danger, self.confirm)]

        if file or link:
            buttons.append(ExtraAttachmentButton(
                egg.id,
                self.myloc["show_extra_attachment"],
                style=discord.ButtonStyle.secondary,
                file=file,
                link=link,
            ))

        buttons.append(action_button(self.myloc["cancel"], discord.ButtonStyle.secondary, self.cancel))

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
    def __init__(self, bot: commands.Bot, lines: dict, egg, container: discord.ui.Container, file=None, link=None):
        super().__init__(timeout=60)

        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("eggs/report", lines)
        self.egg = egg

        buttons = [action_button(self.myloc["confirm"], discord.ButtonStyle.danger, self.confirm)]

        if file or link:
            buttons.append(ExtraAttachmentButton(
                egg.id,
                self.myloc["show_extra_attachment"],
                style=discord.ButtonStyle.secondary,
                file=file,
                link=link,
            ))

        buttons.append(action_button(self.myloc["cancel"], discord.ButtonStyle.secondary, self.cancel))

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

        super().__init__(title=self.myloc["title"].format(egg_id=self.egg_id))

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
        if not await utils.ensure_not_ratelimited(ctx, "report"):
            return

        await ctx.response.defer(ephemeral=True)

        reason = self.reason.component.values[0]
        extra = (self.specify.value or "").strip()
        if reason == self.myloc["rules"]["other"]:
            reason = extra
        elif extra:
            reason = utils.truncate(f"{reason}: {extra}", 200)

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
