import datetime
import re

import discord
from discord.ext import commands

import utils
from schema import Egg
from utils.api import ApiError

from .base import text_view
from .egg_buttons import EggBattleButton, EggReportButton, EggVoteButton


def daily_reset_unix(next_reset_at: str | None) -> int | None:
    if not next_reset_at:
        return None
    try:
        dt = datetime.datetime.fromisoformat(next_reset_at.replace("Z", "+00:00"))
        return int(dt.timestamp())
    except ValueError:
        return None


def build_daily_intro(
    myloc: dict,
    status: dict,
    *,
    is_dm: bool = False,
    freezes_consumed: int = 0,
    is_milestone: bool = False,
    rerolled_from: int | None = None,
    locale: str | None = None,
) -> str:
    date_label = status.get("today_utc") or datetime.datetime.now(tz=datetime.UTC).strftime("%Y-%m-%d")
    header_key = "text_dm" if is_dm else "text"
    parts = [myloc[header_key].format(date=date_label)]

    streak = int(status.get("streak") or 0)
    best = int(status.get("best_streak") or 0)
    streak_line = myloc["streak"].format(streak=streak)
    if best > streak:
        streak_line += myloc["best_suffix"].format(best=best)
    parts.append(streak_line)

    if is_milestone:
        parts.append(myloc["milestone"].format(streak=streak))
    if freezes_consumed > 0:
        parts.append(
            utils.format_message(
                myloc["freeze_used"],
                locale=locale,
                count=freezes_consumed,
                remaining=int(status.get("freezes_remaining") or 0),
                max=int(status.get("freezes_max") or 0),
            )
        )
    if rerolled_from is not None:
        parts.append(myloc["rerolled"].format(old_id=rerolled_from))

    reset_ts = daily_reset_unix(status.get("next_reset_at"))
    if reset_ts is not None:
        parts.append(myloc["next_reset"].format(ts=reset_ts))

    return "\n".join(parts)


class DailyRerollButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:daily:reroll:(?P<user_id>\d+):(?P<day>\d{4}-\d{2}-\d{2})",
):
    def __init__(
        self,
        user_id: int,
        day: str,
        *,
        label: str = "Reroll",
    ):
        self.user_id = int(user_id)
        self.day = day
        super().__init__(
            discord.ui.Button(
                label=label,
                emoji="🔁",
                style=discord.ButtonStyle.primary,
                custom_id=f"seggs:daily:reroll:{self.user_id}:{self.day}",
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
            int(match["user_id"]),
            match["day"],
            label=item.label or "Reroll",
        )

    async def callback(self, ctx: discord.Interaction):
        lines, myloc = await ctx.client.get_section(ctx, "premium/daily")

        if ctx.user.id != self.user_id:
            await ctx.response.send_message(myloc["not_yours"], ephemeral=True)
            return

        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer()

        is_supporter = await utils.is_ctx_supporter(ctx)
        guild_id = ctx.guild.id if ctx.guild else None
        is_nsfw = utils.channel_is_nsfw(ctx.channel)
        source = "dm" if ctx.guild is None else "command"

        try:
            payload = await ctx.client.api.reroll_daily_egg(
                ctx.user.id,
                is_supporter=is_supporter,
                expected_date=self.day,
                guild_id=guild_id,
                is_nsfw=is_nsfw,
                source=source,
            )
        except ApiError as err:
            err_key = f"err_{err.code}"
            msg = myloc.get(err_key) or err.message
            await ctx.followup.send(msg, ephemeral=True)
            return

        egg_data = payload.get("egg")
        if not egg_data:
            await ctx.followup.send(myloc["err_no_reroll_candidate"], ephemeral=True)
            return

        egg = Egg.from_api(egg_data)
        status = payload.get("status") or {}
        collected = bool(payload.get("collected", False))
        old_id = payload.get("swapped_out_egg_id")
        is_dm = ctx.guild is None
        guild = await ctx.client.api.get_guild(ctx.guild.id) if ctx.guild else None
        creator = await utils.get_or_fetch_user(ctx.client, egg.creator_id)
        intro = build_daily_intro(
            myloc,
            status,
            is_dm=is_dm,
            rerolled_from=old_id,
            locale=await ctx.client.get_lang(ctx),
        )
        reveal_private = await utils.can_override_user_privacy(ctx.client, ctx)

        container, sfile = await utils.get_egg_layout(
            ctx.client,
            lines,
            egg,
            creator,
            collected,
            guild=guild,
            include_links=True,
            title=utils.egg_title(egg, myloc["title"].format(egg_id=egg.id)),
            intro=intro,
            reveal_private=reveal_private,
        )

        new_view = DailyEggView(
            ctx.client,
            lines,
            egg,
            container,
            owner_id=ctx.user.id,
            day=status.get("today_utc") or self.day,
            collected=collected,
            can_reroll=False,
            allow_battle=ctx.guild is not None,
        )
        await ctx.edit_original_response(
            view=new_view,
            attachments=[sfile] if sfile else [],
        )


class DailyEggView(discord.ui.LayoutView):
    def __init__(
        self,
        bot: commands.Bot,
        lines: dict,
        egg: Egg,
        container: discord.ui.Container,
        *,
        owner_id: int,
        day: str,
        collected: bool = False,
        can_reroll: bool = False,
        allow_battle: bool = False,
    ):
        super().__init__(timeout=None)

        self.bot = bot
        self.lines = lines
        self.send_loc = bot.get_lines("eggs/send", lines)
        self.daily_loc = bot.get_lines("premium/daily", lines)
        self.egg = egg
        self.collected = collected

        buttons: list[discord.ui.Item] = [
            EggVoteButton(egg.id, "up"),
            EggVoteButton(egg.id, "down"),
        ]
        if can_reroll:
            buttons.append(
                DailyRerollButton(owner_id, day, label=self.daily_loc["reroll_button"])
            )
        if allow_battle:
            buttons.append(EggBattleButton(egg.id, label=self.send_loc["button"]["battle"]))
        buttons.append(EggReportButton(egg.id, self.send_loc["button"]["report"]))

        self.add_item(container)
        self.add_item(discord.ui.ActionRow(*buttons))


class DailyAlreadyClaimedView(discord.ui.LayoutView):
    def __init__(
        self,
        message: str,
        *,
        owner_id: int,
        day: str,
        reroll_label: str,
        can_reroll: bool = False,
    ):
        super().__init__(timeout=None)
        self.add_item(discord.ui.TextDisplay(message))
        if can_reroll:
            self.add_item(
                discord.ui.ActionRow(
                    DailyRerollButton(owner_id, day, label=reroll_label)
                )
            )


class ExplicitConsentButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:consent:(?P<allow>[01])",
):
    def __init__(
        self,
        allow: int,
        label: str = "Yes",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.success,
    ):
        self.allow = allow
        super().__init__(
            discord.ui.Button(
                label=label,
                style=style,
                custom_id=f"seggs:consent:{allow}",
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
            int(match["allow"]),
            label=item.label or ("Yes" if match["allow"] == "1" else "No"),
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer()

        allow = self.allow == 1
        _, myloc = await ctx.client.get_section(ctx, "premium/consent")

        await ctx.client.api.update_user(ctx.user.id, allow_explicit_dms=allow)

        await ctx.edit_original_response(view=text_view(myloc["allowed"] if allow else myloc["declined"]))


class ExplicitConsentView(discord.ui.LayoutView):
    def __init__(self, bot: commands.Bot, lines: dict):
        super().__init__(timeout=None)

        self.bot = bot
        self.myloc = bot.get_lines("premium/consent", lines)

        self.add_item(discord.ui.TextDisplay(self.myloc["prompt"]))

        allow = ExplicitConsentButton(1, self.myloc["allow"], style=discord.ButtonStyle.success)
        decline = ExplicitConsentButton(0, self.myloc["decline"], style=discord.ButtonStyle.secondary)

        self.add_item(discord.ui.ActionRow(allow, decline))
