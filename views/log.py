import re

import discord

import utils
from utils.api import ApiError

from .base import LangModal, RatingModal, text_view
from .egg_views import ReportEgg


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
        is_delete = self.action == "delete"
        if is_delete:
            await ctx.response.defer(ephemeral=True)

        lines, myloc = await ctx.client.get_section(ctx, "log")

        is_mod = await utils.is_global_mod(ctx.client, ctx.user.id)
        if not (ctx.permissions.manage_guild or is_mod):
            if is_delete:
                await ctx.followup.send(myloc["not_allowed"], ephemeral=True)
            else:
                await ctx.response.send_message(myloc["not_allowed"], ephemeral=True)
            return

        if self.action == "report":
            await ctx.response.send_modal(ReportEgg(ctx.client, lines, self.egg_id, False))
            return

        try:
            egg = await ctx.client.api.get_egg(self.egg_id, skip_preview=True)
        except ApiError as err:
            if err.status == 404:
                if is_delete:
                    if ctx.message is not None:
                        try:
                            await ctx.message.edit(attachments=[], view=text_view(_deleted_text(ctx, myloc, self.egg_id)))
                        except discord.HTTPException:
                            pass
                    not_found = ctx.client.get_lines("common/not_found", lines).format(egg_id=self.egg_id)
                    await ctx.followup.send(not_found, ephemeral=True)
                else:
                    await ctx.response.edit_message(attachments=[], view=text_view(_deleted_text(ctx, myloc, self.egg_id)))
            elif is_delete:
                await ctx.followup.send(err.message, ephemeral=True)
            else:
                await ctx.response.send_message(err.message, ephemeral=True)
            return

        is_origin_manager = bool(ctx.guild is not None and egg.origin_id == ctx.guild.id and ctx.permissions.manage_guild)
        if not (is_origin_manager or is_mod):
            if is_delete:
                await ctx.followup.send(myloc["not_allowed"], ephemeral=True)
            else:
                await ctx.response.send_message(myloc["not_allowed"], ephemeral=True)
            return

        if is_delete:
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

        if self.action == "rating":
            await ctx.response.send_modal(RatingModal(ctx.client, ctx.client.get_lines("rating", lines), egg))
        elif self.action == "lang":
            await ctx.response.send_modal(LangModal(ctx.client, ctx.client.get_lines("lang", lines), egg))
