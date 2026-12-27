import re

import discord

import utils
from utils.api import ApiError

from .base import LangModal, RatingModal


class ReportActionButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:report:(?P<action>ignore|rating|lang|delete|delete_ban):(?P<report_id>\d+)",
):
    def __init__(
        self,
        action: str,
        report_id: int,
        label: str = "Action",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    ):
        self.action = action
        self.report_id = report_id
        super().__init__(
            discord.ui.Button(
                label=label,
                style=style,
                custom_id=f"seggs:report:{action}:{report_id}",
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
            match["action"],
            int(match["report_id"]),
            label=item.label or match["action"],
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        if not await utils.is_global_mod(ctx.client, ctx.user.id):
            await ctx.response.send_message("Not allowed.", ephemeral=True)
            return

        if self.action in ("ignore", "delete", "delete_ban"):
            await ctx.response.defer(ephemeral=True)

            try:
                await ctx.client.api.resolve_reports(
                    actor_id=ctx.user.id,
                    report_id=self.report_id,
                    action=self.action,
                )
            except ApiError as err:
                if err.status == 404:
                    await ctx.followup.send("This report has already been resolved or the **Egg** was deleted.", ephemeral=True)
                else:
                    await ctx.followup.send(err.message, ephemeral=True)
                return

            await ctx.followup.send("Report resolved.", ephemeral=True)
            return

        try:
            res = await ctx.client.api.get_report(self.report_id)
        except ApiError as err:
            await ctx.response.send_message(err.message, ephemeral=True)
            return

        if res is None:
            await ctx.response.send_message("This report has already been resolved or the **Egg** was deleted.", ephemeral=True)
            return

        _, egg = res

        if self.action == "rating":
            _, myloc = await ctx.client.get_section(ctx, "rating")

            async def resolve_rating(modal_ctx: discord.Interaction, _egg, value):
                await ctx.client.api.resolve_reports(
                    actor_id=modal_ctx.user.id,
                    report_id=self.report_id,
                    action="rating",
                    rating=value,
                )

            await ctx.response.send_modal(RatingModal(ctx.client, myloc, egg, on_save=resolve_rating))
        elif self.action == "lang":
            _, myloc = await ctx.client.get_section(ctx, "lang")

            async def resolve_lang(modal_ctx: discord.Interaction, _egg, value):
                await ctx.client.api.resolve_reports(
                    actor_id=modal_ctx.user.id,
                    report_id=self.report_id,
                    action="lang",
                    lang=value,
                )

            await ctx.response.send_modal(LangModal(ctx.client, myloc, egg, on_save=resolve_lang))
