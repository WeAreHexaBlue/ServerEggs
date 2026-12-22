import asyncio
import collections
import os

import discord
from discord import app_commands as app
from discord.ext import commands

import utils
import views
from utils.api import ApiError


def is_dev(ctx: discord.Interaction):
    dev_guild = utils.developer_guild()
    if dev_guild is None or not ctx.guild or ctx.guild.id != dev_guild.id:
        return False

    try:
        dev_role_id = int(os.getenv("DEVELOPER_ROLE_ID") or 0)
    except ValueError:
        return False

    if not dev_role_id:
        return False

    return ctx.guild.get_role(dev_role_id) in ctx.user.roles


class Dev(commands.GroupCog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app.command(name="guilds", description="Check the Guilds that the bot is in.")
    @app.describe(search="Search for a name or ID.")
    @app.check(is_dev)
    async def guilds(self, ctx: discord.Interaction, search: str | None = None):
        await ctx.response.defer()

        if search and (query := search.strip()):
            guild = None
            dbguild = None

            if query.isdigit():
                gid = int(query)
                guild = self.bot.get_guild(gid)
                dbguild = await self.bot.api.get_guild(gid, with_counts=True)
            else:
                lowered = query.lower()
                exact = [g for g in self.bot.guilds if g.name.lower() == lowered]
                matches = exact or [g for g in self.bot.guilds if lowered in g.name.lower()]

                if matches:
                    guild = min(matches, key=lambda g: g.name.lower())
                    dbguild = await self.bot.api.get_guild(guild.id, with_counts=True)
                else:
                    found = await self.bot.api.search_guilds(query)
                    if found:
                        dbguild = await self.bot.api.get_guild(found[0].id, with_counts=True)

            if guild is None and dbguild is None:
                await ctx.followup.send(content=f"No guild found for `{query}`.")
                return

            if dbguild is None and guild is not None:
                dbguild = await self.bot.api.get_guild(guild.id, with_counts=True)

            view = discord.ui.LayoutView(timeout=None)
            view.add_item(await views.guild_container(self.bot, guild, dbguild))

            if dbguild and dbguild.invite:
                view.add_item(discord.ui.ActionRow(discord.ui.Button(label="Invite", url=dbguild.invite)))

            await ctx.followup.send(view=view)
            return

        guilds = sorted(self.bot.guilds, key=lambda g: g.name.lower())

        if not guilds:
            await ctx.followup.send(content="Bot is in no guilds.")
            return

        view = await views.GuildLoop.create(self.bot, ctx.user, collections.deque(guilds))
        await ctx.followup.send(view=view)

    @app.command(name="reload-cog", description="Reload a Cog.")
    @app.check(is_dev)
    async def reload_cog(self, ctx: discord.Interaction, cog: str):
        await ctx.response.defer()

        await self.bot.reload_extension(f"cogs.{cog}")

        await ctx.followup.send(f"Reloaded `{cog}` module successfully.")

    @app.command(name="reload-locales", description="Reload the language files.")
    @app.check(is_dev)
    async def reload_locales(self, ctx: discord.Interaction):
        await ctx.response.defer()

        self.bot.locales, warnings = await asyncio.to_thread(utils.load_locales, "./lang")
        for warning in warnings:
            await utils.log_long(self.bot, warning)

        display_locales = [f"`{locale}`" for locale in self.bot.locales]
        await ctx.followup.send(f"Reloaded locales {', '.join(display_locales)} successfully.")

    presence = app.Group(
        name="presence",
        description="Presence-related commands.",
    )

    @presence.command(name="add", description="Add a presence.")
    @app.check(is_dev)
    async def presence_add(self, ctx: discord.Interaction):
        await ctx.response.send_modal(views.CreatePresence(self.bot))

    @presence.command(name="remove", description="Remove a presence.")
    @app.describe(id="The Presence ID.")
    @app.check(is_dev)
    async def presence_remove(self, ctx: discord.Interaction, id: int):
        await ctx.response.defer()

        deleted = await self.bot.api.delete_presence(id)
        if not deleted:
            await ctx.followup.send(f"Presence `{id}` does not exist.")
            return

        await self.bot.refresh_presences()

        await ctx.followup.send("Presence deleted.")

    embedhost = app.Group(
        name="embedhost",
        description="Embeddable host-related commands.",
    )

    @embedhost.command(name="add", description="Add an embeddable host.")
    @app.describe(host="The host URL or domain.")
    @app.check(is_dev)
    async def embedhost_add(self, ctx: discord.Interaction, host: str):
        await ctx.response.defer()

        clean_host = utils.normalize_host(host)
        if not clean_host:
            await ctx.followup.send("That is not a valid host.")
            return

        try:
            embedhost = await self.bot.api.add_embed_host(clean_host)
        except ApiError as err:
            if err.code in ("already", "already_exists"):
                host_display = err.data.get("host", clean_host)
                await ctx.followup.send(f"`{host_display}` is already an embeddable host.")
            elif err.code == "invalid_host":
                await ctx.followup.send("That is not a valid host.")
            else:
                await ctx.followup.send(err.message)
            return

        await self.bot.refresh_embed_hosts()

        await ctx.followup.send(f"Added embeddable host `{embedhost.host}`.")

    @embedhost.command(name="remove", description="Remove an embeddable host.")
    @app.describe(host="The host URL or domain.")
    @app.check(is_dev)
    async def embedhost_remove(self, ctx: discord.Interaction, host: str):
        await ctx.response.defer()

        clean_host = utils.normalize_host(host)
        if not clean_host:
            await ctx.followup.send(f"`{host}` is not an embeddable host.")
            return

        try:
            removed_host = await self.bot.api.remove_embed_host(clean_host)
        except ApiError as err:
            if err.status == 404:
                await ctx.followup.send(f"`{host}` is not an embeddable host.")
            else:
                await ctx.followup.send(err.message)
            return

        await self.bot.refresh_embed_hosts()

        await ctx.followup.send(f"Removed embeddable host `{removed_host}`.")

    achievement = app.Group(
        name="achievement",
        description="Achievement-related commands.",
    )

    @achievement.command(name="list", description="List all achievements.")
    @app.check(is_dev)
    async def achievement_list(self, ctx: discord.Interaction):
        await ctx.response.defer()

        achievements = await self.bot.refresh_achievements()
        if not achievements:
            await ctx.followup.send("No achievements configured.")
            return

        lines = []
        for a in achievements:
            line = f"- `{a.id}` {a.emoji} **{a.name}** — `{a.metric} >= {a.threshold}` (key: `{a.key}`)"
            if a.description:
                line += f"\n  -# {a.description}"
            lines.append(line)

        chunks: list[str] = []
        current = ""
        for line in lines:
            candidate = f"{current}\n{line}" if current else line
            if current and len(candidate) > 1900:
                chunks.append(current)
                current = line
            else:
                current = candidate
        if current:
            chunks.append(current)

        for chunk in chunks:
            await ctx.followup.send(chunk)

    @achievement.command(name="add", description="Add an achievement.")
    @app.check(is_dev)
    async def achievement_add(self, ctx: discord.Interaction):
        await ctx.response.send_modal(views.CreateAchievement(self.bot))

    @achievement.command(name="remove", description="Remove an achievement.")
    @app.describe(id="The Achievement ID.")
    @app.check(is_dev)
    async def achievement_remove(self, ctx: discord.Interaction, id: int):
        await ctx.response.defer()

        deleted = await self.bot.api.delete_achievement(id)
        if not deleted:
            await ctx.followup.send(f"Achievement `{id}` does not exist.")
            return

        await self.bot.refresh_achievements()

        await ctx.followup.send("Achievement deleted.")

    event = app.Group(
        name="event",
        description="Seasonal event commands.",
    )

    @event.command(name="list", description="List all seasonal events.")
    @app.check(is_dev)
    async def event_list(self, ctx: discord.Interaction):
        await ctx.response.defer()

        events = await self.bot.refresh_events()
        if not events:
            await ctx.followup.send("No seasonal events configured.")
            return

        lines = []
        for ev in events:
            start_fmt = discord.utils.format_dt(ev.starts_at, "d") if ev.starts_at else "?"
            end_fmt = discord.utils.format_dt(ev.ends_at, "d") if ev.ends_at else "?"
            line = (
                f"- `{ev.id}` [`{ev.status}`] {ev.emoji} **{ev.name}** — "
                f"`#{ev.tag}` · `{ev.accent_color}` · {start_fmt} – {end_fmt}"
            )
            if ev.description:
                line += f"\n  -# {ev.description}"
            lines.append(line)

        chunks: list[str] = []
        current = ""
        for line in lines:
            candidate = f"{current}\n{line}" if current else line
            if current and len(candidate) > 1900:
                chunks.append(current)
                current = line
            else:
                current = candidate
        if current:
            chunks.append(current)

        for chunk in chunks:
            await ctx.followup.send(chunk)

    @event.command(name="add", description="Add a seasonal event.")
    @app.check(is_dev)
    async def event_add(self, ctx: discord.Interaction):
        await ctx.response.send_modal(views.CreateEvent(self.bot))

    @event.command(name="remove", description="Remove a seasonal event.")
    @app.describe(id="The Event ID.")
    @app.check(is_dev)
    async def event_remove(self, ctx: discord.Interaction, id: int):
        await ctx.response.defer()

        deleted = await self.bot.api.delete_event(id)
        if not deleted:
            await ctx.followup.send(f"Event `{id}` does not exist.")
            return

        await self.bot.refresh_events()

        await ctx.followup.send("Event deleted.")

    @app.command(name="sync", description="Sync the Command Tree.")
    @app.describe(devguildonly="Only sync for the DEVELOPER_GUILD.")
    @app.check(is_dev)
    async def sync(self, ctx: discord.Interaction, devguildonly: bool = False):
        await ctx.response.defer()

        dev_guild = utils.developer_guild()
        if dev_guild is None:
            await ctx.followup.send("Developer guild not configured.")
            return

        if devguildonly:
            synced = await self.bot.tree.sync(guild=dev_guild)
            await ctx.followup.send(f"Synced {len(synced)} guild command(s).")
        else:
            synced_global = await self.bot.tree.sync()
            synced_guild = await self.bot.tree.sync(guild=dev_guild)
            await ctx.followup.send(f"Synced {len(synced_global)} global and {len(synced_guild)} guild command(s).")


async def setup(bot: commands.Bot):
    dev_guild = utils.developer_guild()
    if dev_guild is not None:
        await bot.add_cog(Dev(bot), guild=dev_guild)
