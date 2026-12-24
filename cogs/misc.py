import sys

import discord
from discord import app_commands as app
from discord.ext import commands

import utils


class Misc(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app.command(name="help", description="help_description")
    @app.rename(about="help_about")
    @app.describe(about="help_about_description")
    @app.choices(about=[
        app.Choice(name=app.locale_str("create"), value="create"),
        app.Choice(name=app.locale_str("lay"), value="create"),
        app.Choice(name=app.locale_str("get"), value="get"),
        app.Choice(name=app.locale_str("egg"), value="get"),
        app.Choice(name=app.locale_str("edit"), value="edit"),
        app.Choice(name=app.locale_str("report"), value="report"),
        app.Choice(name=app.locale_str("delete"), value="delete"),
        app.Choice(name=app.locale_str("eggify"), value="eggify"),
        app.Choice(name=app.locale_str("collected"), value="collected"),
        app.Choice(name=app.locale_str("daily"), value="daily"),
        app.Choice(name=app.locale_str("boost"), value="boost"),
        app.Choice(name=app.locale_str("favorites"), value="favorites"),
        app.Choice(name=app.locale_str("showcase"), value="showcase"),
        app.Choice(name=app.locale_str("leaderboard"), value="leaderboard"),
        app.Choice(name=app.locale_str("stats"), value="stats"),
        app.Choice(name=app.locale_str("eggboard"), value="eggboard"),
        app.Choice(name=app.locale_str("config"), value="config"),
        app.Choice(name=app.locale_str("filter"), value="filter")
    ])
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @utils.ratelimit("read")
    async def help(self, ctx: discord.Interaction, about: str | None):
        await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "misc/help")

        myloc = myloc["general"] if about is None else myloc[about]

        e = discord.Embed(title=myloc["title"], color=discord.Color.blurple(), description=myloc["desc"])

        if about is None:
            e.set_thumbnail(url=utils.icon_url("icon"))

            e.add_field(name=myloc["about"], value=myloc["about_desc"], inline=False)
            e.add_field(name=myloc["how"], value=myloc["how_desc"], inline=False)
            e.add_field(name=myloc["donate"], value=myloc["donate_desc"], inline=False)
            e.add_field(name=myloc["credits"], value=await utils.render_credits(self.bot, myloc["credits_roles"], self.bot.locales), inline=False)
            e.add_field(name=myloc["versions"], value=myloc["versions_desc"].format(ver_eggs=utils.VERSION, ver_dpy=discord.__version__, ver_py=".".join(map(str, sys.version_info[:3]))), inline=False)

        utils.brand_embed(e, lines)

        await ctx.followup.send(embed=e)

    @app.command(name="donate", description="donate_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @utils.ratelimit("read")
    async def donate(self, ctx: discord.Interaction):
        await ctx.response.defer()
        lines, myloc = await self.bot.get_section(ctx, "misc/donate")

        is_supporter = await utils.is_ctx_supporter(ctx)
        e = discord.Embed(
            title=myloc["title"],
            color=discord.Color(utils.SUPPORTER_COLOR) if is_supporter else discord.Color.blurple(),
            description=myloc["desc"],
        )
        if is_supporter:
            e.add_field(name=myloc["supporter_active"], value=myloc["supporter_active_desc"], inline=False)
        else:
            e.add_field(name=myloc["sku"], value=myloc["sku_desc"], inline=False)
        e.add_field(name=myloc["kofi"], value=myloc["kofi_desc"], inline=False)
        utils.brand_embed(e, lines)

        await ctx.followup.send(embed=e)

    @app.command(name="contribute", description="contribute_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @utils.ratelimit("read")
    async def contribute(self, ctx: discord.Interaction):
        await ctx.response.defer()
        lines, myloc = await self.bot.get_section(ctx, "misc/contribute")
    
        e = discord.Embed(title=myloc["title"], color=discord.Color.blurple(), description=myloc["desc"])
        e.add_field(name=myloc["code"], value=myloc["code_desc"], inline=False)
        e.add_field(name=myloc["trans"], value=myloc["trans_desc"], inline=False)
        utils.brand_embed(e, lines)

        await ctx.followup.send(embed=e)

async def setup(bot: commands.Bot):
    await bot.add_cog(Misc(bot))