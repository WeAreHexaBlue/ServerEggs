import re

import discord
from discord.ext import commands

import utils

from .base import text_view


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

        allow = self.allow == 1
        _, myloc = await ctx.client.get_section(ctx, "premium/consent")

        await ctx.client.api.update_user(ctx.user.id, allow_explicit_dms=allow)

        await ctx.response.edit_message(view=text_view(myloc["allowed"] if allow else myloc["declined"]))


class ExplicitConsentView(discord.ui.LayoutView):
    def __init__(self, bot: commands.Bot, lines: dict):
        super().__init__(timeout=None)

        self.bot = bot
        self.myloc = bot.get_lines("premium/consent", lines)

        self.add_item(discord.ui.TextDisplay(self.myloc["prompt"]))

        allow = ExplicitConsentButton(1, self.myloc["allow"], style=discord.ButtonStyle.success)
        decline = ExplicitConsentButton(0, self.myloc["decline"], style=discord.ButtonStyle.secondary)

        self.add_item(discord.ui.ActionRow(allow, decline))
