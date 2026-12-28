import collections

import discord
from discord.ext import commands

import utils
from schema import Egg, Rating
from utils.api import ApiError

from .base import LoopView, action_button, text_view
from .egg_buttons import (
    AutoDropCollectButton,
    EggBattleButton,
    EggReportButton,
    EggRollButton,
    EggVoteButton,
)
from .egg_draft import clip_modal


class CreateEgg(discord.ui.LayoutView):
    def __init__(self, container: discord.ui.Container):
        super().__init__(timeout=None)

        self.add_item(container)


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
                AutoDropCollectButton(egg.id, label=boost_loc["auto_drop_collect_btn"]),
                EggVoteButton(egg.id, "up"),
                EggVoteButton(egg.id, "down"),
                EggBattleButton(egg.id),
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
