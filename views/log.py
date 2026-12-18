import re

import discord

import utils
from utils.api import ApiError

from .base import LangModal, RatingModal, text_view
from .eggs import ReportEgg


def _deleted_text(ctx: discord.Interaction, myloc: dict, egg_id: int) -> str:
    deleted_line = myloc["deleted"].format(egg_id=egg_id)
    if ctx.message and ctx.message.components:
        intro = getattr(ctx.message.components[0], "content", None)
        if intro:
            return f"~~{intro}~~\n{deleted_line}"
    return deleted_line


class ModLogActionButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:modlog:(?P<action>rating|lang|delete|report):(?P<egg_id>\d+)",
):
    def __init__(
        self,
        action: str,
        egg_id: int,
        label: str = "Action",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.primary,
    ):
        self.action = action
        self.egg_id = egg_id
        super().__init__(
            discord.ui.Button(
                label=label,
                style=style,
                custom_id=f"seggs:modlog:{action}:{egg_id}",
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
            int(match["egg_id"]),
            label=item.label or match["action"],
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        lines, myloc = await ctx.client.get_section(ctx, "log")

        if not ctx.permissions.manage_guild:
            await ctx.response.send_message(myloc["not_allowed"], ephemeral=True)
            return

        if self.action == "report":
            await ctx.response.send_modal(ReportEgg(ctx.client, lines, self.egg_id, False))
            return

        if self.action == "delete":
            await ctx.response.defer(ephemeral=True)

            try:
                deleted = await utils.egg_delete(
                    ctx.client,
                    self.egg_id,
                    actor_id=ctx.user.id,
                    can_manage=True,
                )
            except ApiError as err:
                await ctx.followup.send(err.message, ephemeral=True)
                return

            if ctx.message is not None:
                try:
                    await ctx.message.edit(attachments=[], view=text_view(_deleted_text(ctx, myloc, self.egg_id)))
                except discord.HTTPException:
                    pass

            if deleted:
                await ctx.followup.send(myloc["deleted"].format(egg_id=self.egg_id), ephemeral=True)
            else:
                not_found = ctx.client.get_lines("common/not_found", lines).format(egg_id=self.egg_id)
                await ctx.followup.send(not_found, ephemeral=True)
            return

        try:
            egg = await ctx.client.api.get_egg(self.egg_id)
        except ApiError as err:
            if err.status == 404:
                await ctx.response.edit_message(attachments=[], view=text_view(_deleted_text(ctx, myloc, self.egg_id)))
            else:
                await ctx.response.send_message(err.message, ephemeral=True)
            return

        if self.action == "rating":
            await ctx.response.send_modal(RatingModal(ctx.client, ctx.client.get_lines("rating", lines), egg))
        elif self.action == "lang":
            await ctx.response.send_modal(LangModal(ctx.client, ctx.client.get_lines("lang", lines), egg))
