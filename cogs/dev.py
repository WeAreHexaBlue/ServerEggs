import asyncio
import collections

import discord
from discord import app_commands as app
from discord.ext import commands

import utils
import views
from utils.api import ApiError


async def is_dev(ctx: discord.Interaction) -> bool:
    return await ctx.client.is_owner(ctx.user)


async def _achievement_id_autocomplete(
    ctx: discord.Interaction, current: str
) -> list[app.Choice[int]]:
    query = current.strip().lower()
    options: list[app.Choice[int]] = []
    for ach in getattr(ctx.client, "achievements", []):
        label = f"#{ach.id} {ach.emoji} {ach.name}"
        if (
            not query
            or query in str(ach.id)
            or query in ach.name.lower()
            or query in ach.key.lower()
        ):
            options.append(app.Choice(name=label[:100], value=ach.id))
    return options[:25]


async def _event_id_autocomplete(
    ctx: discord.Interaction, current: str
) -> list[app.Choice[int]]:
    query = current.strip().lower()
    options: list[app.Choice[int]] = []
    for ev in getattr(ctx.client, "events", []):
        label = f"#{ev.id} {ev.emoji} {ev.name} (#{ev.tag})"
        if (
            not query
            or query in str(ev.id)
            or query in ev.name.lower()
            or query in ev.key.lower()
            or query in ev.tag.lower()
        ):
            options.append(app.Choice(name=label[:100], value=ev.id))
    return options[:25]


async def _dev_lang_autocomplete(
    ctx: discord.Interaction, current: str
) -> list[app.Choice[str]]:
    query = current.strip().lower()
    options: list[app.Choice[str]] = []
    for code, data in sorted(getattr(ctx.client, "locales", {}).items()):
        name = data.get("language_name", code)
        if not query or query in code.lower() or query in name.lower():
            options.append(app.Choice(name=f"{name} ({code})"[:100], value=code))
    return options[:25]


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
                        if dbguild is not None:
                            guild = self.bot.get_guild(dbguild.id)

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

        self.bot.locales, warnings = await asyncio.to_thread(utils.load_locales, str(utils.BASE_DIR / "lang"))
        self.bot.clear_resolved_lines_cache()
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
            if a.localizations:
                loc_summary = " · ".join(
                    f"`{code}`: {entry.get('name') or entry.get('description') or ''}"
                    for code, entry in sorted(a.localizations.items())
                )
                line += f"\n  -# Locales: {loc_summary}"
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
    @app.autocomplete(id=_achievement_id_autocomplete)
    @app.check(is_dev)
    async def achievement_remove(self, ctx: discord.Interaction, id: int):
        await ctx.response.defer()

        deleted = await self.bot.api.delete_achievement(id)
        if not deleted:
            await ctx.followup.send(f"Achievement `{id}` does not exist.")
            return

        await self.bot.refresh_achievements()

        await ctx.followup.send("Achievement deleted.")

    @achievement.command(
        name="localize",
        description="Set or clear a localized name/description for an achievement.",
    )
    @app.describe(
        id="The Achievement ID.",
        lang="Locale code (e.g. it, es, de, nl, en-XS).",
        name="Localized badge name (omit both name and description to clear this locale).",
        description="Optional localized tooltip description for the website.",
    )
    @app.autocomplete(id=_achievement_id_autocomplete, lang=_dev_lang_autocomplete)
    @app.check(is_dev)
    async def achievement_localize(
        self,
        ctx: discord.Interaction,
        id: int,
        lang: str,
        name: str | None = None,
        description: str | None = None,
    ):
        await ctx.response.defer()

        clean_lang = lang.strip()
        if not clean_lang:
            await ctx.followup.send("Locale code cannot be empty.")
            return

        if name is None and description is None:
            loc_patch = {clean_lang: None}
            clearing = True
        else:
            entry: dict[str, str] = {}
            if name is not None:
                entry["name"] = name
            if description is not None:
                entry["description"] = description
            loc_patch = {clean_lang: entry}
            clearing = False

        try:
            updated = await self.bot.api.update_achievement(id, localizations=loc_patch)
        except ApiError as err:
            await ctx.followup.send(err.message)
            return

        await self.bot.refresh_achievements()

        if clearing:
            await ctx.followup.send(
                f"Cleared `{clean_lang}` localization for Achievement `{updated.id}` ({updated.emoji} **{updated.name}**)."
            )
            return

        saved_code = next(
            (k for k in updated.localizations if k.lower() == clean_lang.replace("_", "-").lower()),
            clean_lang,
        )
        saved = updated.localizations.get(saved_code) or {}
        parts = []
        if saved.get("name"):
            parts.append(f"name: **{saved['name']}**")
        if saved.get("description"):
            parts.append(f"description: *{saved['description']}*")
        detail = ", ".join(parts) if parts else "cleared"
        await ctx.followup.send(
            f"Updated `{saved_code}` localization for Achievement `{updated.id}` ({updated.emoji} **{updated.name}**): {detail}"
        )

    event = app.Group(
        name="event",
        description="Egg Hunt commands.",
    )

    @event.command(name="list", description="List all Egg Hunts.")
    @app.check(is_dev)
    async def event_list(self, ctx: discord.Interaction):
        await ctx.response.defer()

        events = await self.bot.refresh_events()
        if not events:
            await ctx.followup.send("No Egg Hunts configured.")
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
            if ev.localizations:
                loc_summary = " · ".join(
                    f"`{code}`: {entry.get('name') or entry.get('description') or ''}"
                    for code, entry in sorted(ev.localizations.items())
                )
                line += f"\n  -# Locales: {loc_summary}"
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

    @event.command(name="add", description="Add an Egg Hunt.")
    @app.check(is_dev)
    async def event_add(self, ctx: discord.Interaction):
        await ctx.response.send_modal(views.CreateEvent(self.bot))

    @event.command(name="remove", description="Remove an Egg Hunt.")
    @app.describe(id="The Egg Hunt ID.")
    @app.autocomplete(id=_event_id_autocomplete)
    @app.check(is_dev)
    async def event_remove(self, ctx: discord.Interaction, id: int):
        await ctx.response.defer()

        deleted = await self.bot.api.delete_event(id)
        if not deleted:
            await ctx.followup.send(f"Egg Hunt `{id}` does not exist.")
            return

        await self.bot.refresh_events()

        await ctx.followup.send("Egg Hunt deleted.")

    @event.command(
        name="localize",
        description="Set or clear a localized name/description for an Egg Hunt.",
    )
    @app.describe(
        id="The Egg Hunt ID.",
        lang="Locale code (e.g. it, es, de, nl, en-XS).",
        name="Localized Egg Hunt name (omit both name and description to clear this locale).",
        description="Optional localized Egg Hunt description.",
    )
    @app.autocomplete(id=_event_id_autocomplete, lang=_dev_lang_autocomplete)
    @app.check(is_dev)
    async def event_localize(
        self,
        ctx: discord.Interaction,
        id: int,
        lang: str,
        name: str | None = None,
        description: str | None = None,
    ):
        await ctx.response.defer()

        clean_lang = lang.strip()
        if not clean_lang:
            await ctx.followup.send("Locale code cannot be empty.")
            return

        if name is None and description is None:
            loc_patch = {clean_lang: None}
            clearing = True
        else:
            entry: dict[str, str] = {}
            if name is not None:
                entry["name"] = name
            if description is not None:
                entry["description"] = description
            loc_patch = {clean_lang: entry}
            clearing = False

        try:
            updated = await self.bot.api.update_event(id, localizations=loc_patch)
        except ApiError as err:
            await ctx.followup.send(err.message)
            return

        await self.bot.refresh_events()

        if clearing:
            await ctx.followup.send(
                f"Cleared `{clean_lang}` localization for Egg Hunt `{updated.id}` ({updated.emoji} **{updated.name}**)."
            )
            return

        saved_code = next(
            (k for k in updated.localizations if k.lower() == clean_lang.replace("_", "-").lower()),
            clean_lang,
        )
        saved = updated.localizations.get(saved_code) or {}
        parts = []
        if saved.get("name"):
            parts.append(f"name: **{saved['name']}**")
        if saved.get("description"):
            parts.append(f"description: *{saved['description']}*")
        detail = ", ".join(parts) if parts else "cleared"
        await ctx.followup.send(
            f"Updated `{saved_code}` localization for Egg Hunt `{updated.id}` ({updated.emoji} **{updated.name}**): {detail}"
        )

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
