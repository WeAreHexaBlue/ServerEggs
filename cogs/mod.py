import os

import discord
from discord import app_commands as app
from discord.ext import commands

import utils
from utils.api import ApiError

_DEV_GUILD = utils.developer_guild()


def is_global_mod(ctx: discord.Interaction):
    dev_guild = utils.developer_guild()
    if dev_guild is None or not ctx.guild or ctx.guild.id != dev_guild.id:
        return False

    try:
        mod_role_id = int(os.getenv("MOD_ROLE_ID") or 0)
    except ValueError:
        return False

    if not mod_role_id:
        return False

    return ctx.guild.get_role(mod_role_id) in ctx.user.roles


class Mod(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app.command(name="filter", description="filter_description")
    @app.rename(id="filter_id")
    @app.describe(id="filter_id_description")
    @app.allowed_installs(guilds=True, users=False)
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @utils.ratelimit("read")
    @app.checks.has_permissions(manage_guild=True)
    async def filter_egg(self, ctx: discord.Interaction, id: int):
        await ctx.response.defer(ephemeral=True)

        _, myloc = await self.bot.get_section(ctx, "mod/filter")

        try:
            filtered = await self.bot.api.toggle_guild_filter(ctx.guild.id, id)
        except ApiError as err:
            if err.status == 404:
                await ctx.followup.send(myloc["not_found"].format(egg_id=id), ephemeral=True)
            else:
                await ctx.followup.send(err.message, ephemeral=True)
            return

        if filtered:
            await ctx.followup.send(myloc["filtered"].format(egg_id=id), ephemeral=True)
        else:
            await ctx.followup.send(myloc["unfiltered"].format(egg_id=id), ephemeral=True)

    globalmod = app.Group(
        name="mod",
        description="Global Egg Moderator commands.",
        guild_ids=[_DEV_GUILD.id] if _DEV_GUILD is not None else [0],
    )

    @globalmod.command(name="ban", description="Ban or unban a User from creating Eggs (toggle).")
    @app.describe(user="The User to toggle ban status for.")
    @app.check(is_global_mod)
    async def ban(self, ctx: discord.Interaction, user: discord.User):
        await ctx.response.defer()

        db_user = await self.bot.api.toggle_user_ban(user.id)

        if db_user is None:
            await ctx.followup.send(content="User not found.")
            return

        await ctx.followup.send(content=f"{'Banned' if db_user.banned else 'Unbanned'} user `{db_user.id}`.")

    @globalmod.command(name="new-reports", description="Link to the top of the report queue.")
    @app.check(is_global_mod)
    async def new_reports(self, ctx: discord.Interaction):
        await ctx.response.defer()

        oldest_report = await self.bot.api.get_oldest_report()

        if oldest_report is None:
            await ctx.followup.send(content="Queue clear!")
            return

        if oldest_report.jump_url:
            await ctx.followup.send(content=oldest_report.jump_url)
            return

        try:
            report_channel_id = int(os.getenv("REPORT_CHANNEL") or 0)
        except ValueError:
            report_channel_id = 0

        reportch = self.bot.get_channel(report_channel_id) if report_channel_id else None
        if reportch is not None and oldest_report.log_message_id is not None:
            message = reportch.get_partial_message(oldest_report.log_message_id)
            await ctx.followup.send(content=message.jump_url)
            return

        await ctx.followup.send(content=f"Oldest report: `{oldest_report.id}` (Egg `#{oldest_report.egg_id}`)")


if _DEV_GUILD is None:
    Mod.__cog_app_commands__ = [cmd for cmd in Mod.__cog_app_commands__ if cmd is not Mod.globalmod]


async def setup(bot: commands.Bot):
    await bot.add_cog(Mod(bot))
