import collections

import discord
from discord.ext import commands

import utils
from schema import Guild
from utils.api import ApiError

from .base import LoopView


ACHIEVEMENT_METRICS: tuple[tuple[str, str, str], ...] = (
    ("Created Eggs", "created", "Total non-pending Eggs created"),
    ("Secret Eggs Created", "created_secret", "Secret Eggs created"),
    ("Collected Eggs", "collected", "Total unique Eggs collected"),
    ("Collected %", "collected_pct", "Percentage of all Eggs collected (1-100)"),
    ("Secret Eggs Collected", "collected_secret", "Secret Eggs collected"),
    ("Languages Collected", "collected_langs", "Distinct languages collected"),
    ("Times Collected", "times_collected", "Total collections earned by created Eggs"),
    ("Total Vote Score", "total_vote_score", "Sum of vote scores across created Eggs"),
    ("Created Egg Wins", "egg_wins", "Battle wins by created Eggs"),
    ("Eggboard Secrets", "eggboard_secret_created", "Created Eggs promoted to Secret on Eggboard"),
    ("Battle Wins", "wins", "Challenge battle wins"),
    ("Battle Steals", "steals_count", "Eggs stolen in challenge battles"),
    ("Battle Votes Cast", "votes_cast", "Total battle votes cast"),
    ("Egg Votes Cast", "egg_votes_cast", "Total Egg votes cast"),
    ("Best Daily Streak", "daily_best_streak", "All-time best Daily Egg streak"),
    ("Current Daily Streak", "daily_streak", "Active Daily Egg streak"),
)


async def guild_container(bot: commands.Bot, guild: discord.Guild | None, dbguild: Guild | None, *, position: str | None = None) -> discord.ui.Container:
    gid = guild.id if guild else dbguild.id
    name = guild.name if guild else f"Unknown guild ({gid})"

    header = f"# {discord.utils.escape_markdown(name)}"
    if position:
        header += f"\n-# Guild {position}"

    body = [f"**ID:** `{gid}`"]

    if guild:
        body.append(f"**Members**: {guild.member_count}")

        owner = await utils.get_or_fetch_user(bot, guild.owner_id)

        body.append(f"**Owner**: {discord.utils.escape_markdown(owner.display_name)} (`{owner.id}`)" if owner else "**Owner:** Unknown")
        body.append(f"**Created At**: {discord.utils.format_dt(guild.created_at, 'R')}")
    elif dbguild is None:
        body.append("Not in cache and not in database.")

    if dbguild is not None:
        body.append(f"**Description**: {dbguild.description or 'None'}")
        body.append(f"**Invite**: {dbguild.invite or 'None'}")
        body.append(f"**Language**: `{dbguild.lang}`")
        body.append(f"**External Languages**: {'Allowed' if dbguild.allow_ext_lang else 'Not allowed'}")
        body.append(f"**Allows Joining Others**: {dbguild.view_join_button}")
        body.append(f"**Has log channel**: {f'Yes (`{dbguild.logch}`)' if dbguild.logch else 'None'}")
        body.append(f"**Battle time:** {dbguild.battle_time}")

        eggs = dbguild.egg_count if dbguild.egg_count is not None else "?"
        filtered = dbguild.filtered_count if dbguild.filtered_count is not None else "?"
        body.append(f"**Eggs:** {eggs} (filtered: {filtered})")
    else:
        body.append("Not in database.")

    container = discord.ui.Container(accent_color=discord.Color.blurple())
    container.add_item(discord.ui.TextDisplay(header + "\n" + "\n".join(body)))

    return container


class GuildLoop(LoopView):
    def __init__(self, bot: commands.Bot, user: discord.User, guilds: collections.deque):
        super().__init__(user, guilds, "This view is not yours.")

        self.bot = bot

    @classmethod
    async def create(cls, bot: commands.Bot, user: discord.User, guilds: collections.deque):
        self = cls(bot, user, guilds)
        await self.refresh()
        return self

    async def refresh(self):
        guild = self.items[0]
        dbguild = await self.bot.api.get_guild(guild.id, with_counts=True)

        self.reset_children()

        prev, next_btn = self.pager_buttons()
        buttons = [prev, next_btn]

        if dbguild and dbguild.invite:
            buttons.append(discord.ui.Button(label="Invite", url=dbguild.invite))

        position = self.position_label()
        self.add_item(await guild_container(self.bot, guild, dbguild, position=position))
        self.add_item(discord.ui.ActionRow(*buttons))

    async def respond(self, ctx: discord.Interaction):
        await ctx.response.defer()

        await self.refresh()
        await ctx.edit_original_response(view=self)


class CreatePresence(discord.ui.Modal):
    def __init__(self, bot: commands.Bot):
        super().__init__(title="Add a Presence")

        self.bot = bot

        self.text = discord.ui.Label(
            text="Text",
            description="Shown on its own, and as the fallback if the code fails.",
            component=discord.ui.TextInput(
                style=discord.TextStyle.paragraph,
                max_length=128,
            ),
        )
        self.code = discord.ui.Label(
            text="Code (optional)",
            description='Return the string to show, e.g. return f"{await _api.count_eggs()} Eggs!"',
            component=discord.ui.TextInput(
                style=discord.TextStyle.paragraph,
                required=False,
                max_length=4000,
            ),
        )
        self.info = discord.ui.Label(
            text="Info (optional)",
            description="A note for the presence info command.",
            component=discord.ui.TextInput(
                required=False,
                max_length=1000,
            ),
        )

        self.add_item(self.text)
        self.add_item(self.code)
        self.add_item(self.info)

    async def on_submit(self, ctx: discord.Interaction):
        await ctx.response.defer(thinking=True)

        text = self.text.component.value.strip()
        code = self.code.component.value.strip() or None
        info = self.info.component.value.strip() or None

        if code:
            try:
                utils.validate_presence(code)
            except SyntaxError as error:
                await ctx.followup.send(f"Code does not compile.\n```py\n{error}\n```")
                return

            try:
                preview = await utils.run_code(self.bot, code)
            except Exception as e:  # noqa: BLE001
                await ctx.followup.send(f"Code raised an exception:\n```py\n{type(e).__name__}: {e}\n```")
                return
        else:
            preview = text

        try:
            presence = await self.bot.api.create_presence(text=text, code=code, info=info)
        except Exception as e:  # noqa: BLE001
            await ctx.followup.send(f"Could not save the Presence: `{e}`")
            return

        await self.bot.refresh_presences()

        await ctx.followup.send(f"Added Presence `{presence.id}`\n**Preview:** {preview}")


class CreateAchievement(discord.ui.Modal):
    def __init__(self, bot: commands.Bot):
        super().__init__(title="Add an Achievement")

        self.bot = bot

        self.name_input = discord.ui.Label(
            text="Name",
            description="Display label shown on /stats and web profiles.",
            component=discord.ui.TextInput(
                max_length=100,
                placeholder="Century Creator",
            ),
        )
        self.emoji_input = discord.ui.Label(
            text="Emoji",
            description="Unicode or custom emoji shown before the badge name.",
            component=discord.ui.TextInput(
                max_length=32,
                placeholder="💯",
            ),
        )
        self.metric_select = discord.ui.Label(
            text="Metric",
            description="Which user stat this achievement tracks.",
            component=discord.ui.Select(
                options=[
                    discord.SelectOption(label=label, value=value, description=desc)
                    for label, value, desc in ACHIEVEMENT_METRICS
                ]
            ),
        )
        self.threshold_input = discord.ui.Label(
            text="Threshold",
            description="Positive integer required to unlock (1-100 for Collected %).",
            component=discord.ui.TextInput(
                max_length=10,
                placeholder="100",
            ),
        )
        self.description_input = discord.ui.Label(
            text="Description (optional)",
            description="Tooltip text shown on the website.",
            component=discord.ui.TextInput(
                required=False,
                max_length=200,
                placeholder="Create at least 100 Eggs.",
            ),
        )

        self.add_item(self.name_input)
        self.add_item(self.emoji_input)
        self.add_item(self.metric_select)
        self.add_item(self.threshold_input)
        self.add_item(self.description_input)

    async def on_submit(self, ctx: discord.Interaction):
        await ctx.response.defer(thinking=True)

        name = self.name_input.component.value.strip()
        emoji = self.emoji_input.component.value.strip()
        values = self.metric_select.component.values
        metric = values[0] if values else ""
        threshold_raw = self.threshold_input.component.value.strip()
        description = self.description_input.component.value.strip() or None

        if not name:
            await ctx.followup.send("Achievement name cannot be empty.")
            return
        if not emoji:
            await ctx.followup.send("Achievement emoji cannot be empty.")
            return
        if not metric:
            await ctx.followup.send("Please select a metric.")
            return

        try:
            threshold = int(threshold_raw)
        except ValueError:
            await ctx.followup.send("Threshold must be a positive integer.")
            return

        if threshold < 1 or threshold > 1_000_000_000:
            await ctx.followup.send("Threshold must be between 1 and 1,000,000,000.")
            return
        if metric == "collected_pct" and threshold > 100:
            await ctx.followup.send("Percentage threshold must be between 1 and 100.")
            return

        try:
            achievement = await self.bot.api.create_achievement(
                name=name,
                emoji=emoji,
                metric=metric,
                threshold=threshold,
                description=description,
            )
        except ApiError as err:
            await ctx.followup.send(f"Could not save the Achievement: {err.message}")
            return
        except Exception as e:  # noqa: BLE001
            await ctx.followup.send(f"Could not save the Achievement: `{e}`")
            return

        await self.bot.refresh_achievements()

        await ctx.followup.send(
            f"Added Achievement `{achievement.id}`: {achievement.emoji} **{achievement.name}** "
            f"(`{achievement.metric} >= {achievement.threshold}`, key `{achievement.key}`)"
        )
