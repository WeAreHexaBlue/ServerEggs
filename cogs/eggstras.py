import collections
import random

import discord
from discord import app_commands as app
from discord.ext import commands

import utils
import views
from schema import Rating
from utils.api import ApiError


class Eggstras(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @staticmethod
    def loop_command(name: str, prefix: str):
        def apply(fn):
            fn = app.allowed_contexts(guilds=True, dms=True, private_channels=True)(fn)
            fn = app.choices(rating=list(utils.RATING_CHOICES))(fn)
            fn = app.describe(**{key: f"{prefix}_{key}_description" for key in ("check", "rating", "secret")})(fn)
            fn = app.rename(**{key: f"{prefix}_{key}" for key in ("check", "rating", "secret")})(fn)
            return app.command(name=name, description=f"{prefix}_description")(fn)

        return apply

    async def egg_loop(self, ctx: discord.Interaction, mode: str, check: int | None, rating: Rating | None, secret: bool | None):
        if not await utils.ensure_not_ratelimited(ctx, "read"):
            return

        await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "eggstras/loop")

        guild_id = ctx.guild.id if ctx.guild else None
        is_nsfw = utils.channel_is_nsfw(ctx.channel)

        try:
            loop = await self.bot.api.list_eggs(
                mode=mode,
                user_id=ctx.user.id,
                guild_id=guild_id,
                is_nsfw=is_nsfw,
                check_id=check,
                rating=rating,
                secret=bool(secret),
            )
        except ApiError as err:
            if err.code in ("not_collected", "not_created", "rating_not_allowed", "lang_not_allowed") and err.code in myloc:
                await ctx.followup.send(myloc[err.code].format(egg_id=check))
            elif err.code == "rating_not_allowed_filter" and err.code in myloc:
                await ctx.followup.send(myloc["rating_not_allowed_filter"])
            else:
                await ctx.followup.send(err.message)
            return

        if not loop:
            await ctx.followup.send(myloc["empty"])
            return

        guild = await self.bot.api.get_guild(guild_id) if guild_id else None

        eggs = collections.deque(loop)
        eggs.rotate(random.randint(0, len(eggs)))

        view = await views.EggLoop.create(self.bot, lines, myloc, ctx.user, eggs, guild=guild)
        sfile = view.sfile or discord.utils.MISSING

        await ctx.followup.send(file=sfile, view=view)

    @loop_command("collected", "collected")
    async def collected(self, ctx: discord.Interaction, check: int | None, rating: Rating | None, secret: bool | None):
        await self.egg_loop(ctx, "collected", check, rating, secret)

    @loop_command("my-eggs", "my-eggs")
    async def my_eggs(self, ctx: discord.Interaction, check: int | None, rating: Rating | None, secret: bool | None):
        await self.egg_loop(ctx, "created", check, rating, secret)

    @app.command(name="search", description="search_description")
    @app.rename(text="search_text")
    @app.describe(text="search_text_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def search(self, ctx: discord.Interaction, text: str):
        if not await utils.ensure_not_ratelimited(ctx, "search"):
            return

        await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "eggstras/search")

        query = text.strip()
        if not query:
            await ctx.followup.send(myloc["empty"].format(query=text))
            return

        guild_id = ctx.guild.id if ctx.guild else None
        is_nsfw = utils.channel_is_nsfw(ctx.channel)

        eggs = await self.bot.api.search_eggs(query, guild_id=guild_id, is_nsfw=is_nsfw)

        if not eggs:
            await ctx.followup.send(myloc["empty"].format(query=query))
            return

        guild = await self.bot.api.get_guild(guild_id) if guild_id else None

        loop = collections.deque(eggs)

        view = await views.EggLoop.create(self.bot, lines, myloc, ctx.user, loop, guild=guild)

        await ctx.followup.send(
            file=view.sfile or discord.utils.MISSING,
            view=view,
        )

    leaderboard = app.Group(
        name="leaderboard",
        description="leaderboard_description",
        allowed_contexts=app.AppCommandContext(guild=True, dm_channel=True, private_channel=True),
    )

    async def send_leaderboard(self, ctx: discord.Interaction, category: str, title_key: str, name_resolver, self_id: int | None):
        if not await utils.ensure_not_ratelimited(ctx, "read"):
            return

        await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "eggstras/leaderboard")

        data = await self.bot.api.get_leaderboard(category, limit=15, self_id=self_id)
        entries = await utils.render_entries(self.bot, data, name_resolver, self_id=self_id, self_suffix=myloc["you"])

        e = discord.Embed(
            title=myloc[title_key],
            color=discord.Color.blurple(),
            description="\n".join(entries),
        )
        utils.brand_embed(e, lines)

        await ctx.followup.send(embed=e)

    async def resolve_user_name(self, bot, entry: dict) -> str:
        user_id = int(entry["id"])
        user = await utils.get_or_fetch_user(bot, user_id)

        if user is None:
            return f"User `{user_id}`"

        username = user.name if entry.get("public", True) else None
        return utils.format_user_display(user, username=username)

    @leaderboard.command(name="leaderboard_collections", description="leaderboard_collections_description")
    async def lb_collections(self, ctx: discord.Interaction):
        await self.send_leaderboard(ctx, "collections", "collections", self.resolve_user_name, ctx.user.id)

    @leaderboard.command(name="leaderboard_creations", description="leaderboard_creations_description")
    async def lb_creations(self, ctx: discord.Interaction):
        await self.send_leaderboard(ctx, "creations", "creations", self.resolve_user_name, ctx.user.id)

    async def resolve_egg_name(self, bot, entry: dict) -> str:
        egg_id = int(entry["id"])
        creator_id = int(entry["creator_id"]) if entry.get("creator_id") else None
        creator = await utils.get_or_fetch_user(bot, creator_id) if creator_id else None

        creator_name = f"**{creator.display_name}**" if creator is not None else f"`{creator_id}`"
        return f"**Egg #{egg_id}** by {creator_name}"

    @leaderboard.command(name="leaderboard_battles", description="leaderboard_battles_description")
    async def lb_battles(self, ctx: discord.Interaction):
        await self.send_leaderboard(ctx, "battles", "battles", self.resolve_egg_name, None)

    @leaderboard.command(name="leaderboard_battlers", description="leaderboard_battlers_description")
    async def lb_battlers(self, ctx: discord.Interaction):
        await self.send_leaderboard(ctx, "battlers", "battlers", self.resolve_user_name, ctx.user.id)

    @leaderboard.command(name="leaderboard_votes", description="leaderboard_votes_description")
    async def lb_votes(self, ctx: discord.Interaction):
        await self.send_leaderboard(ctx, "votes", "votes", self.resolve_egg_name, None)

    @app.command(name="stats", description="stats_description")
    @app.rename(user="stats_user")
    @app.describe(user="stats_user_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def stats(self, ctx: discord.Interaction, user: discord.User | None = None):
        if not await utils.ensure_not_ratelimited(ctx, "read"):
            return

        await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "eggstras/stats")

        target = user or ctx.user

        if target.bot:
            await ctx.followup.send(myloc["bot"])
            return

        res = await self.bot.api.get_user_stats(target.id)
        user_info = res.get("user")
        is_self = target.id == ctx.user.id
        display = utils.format_user_display(
            target,
            username=target.name if (is_self or (user_info and user_info.get("public"))) else None,
        )

        if not res.get("exists") or not res.get("stats"):
            await ctx.followup.send(myloc["no_data"].format(user=display))
            return

        data = res["stats"]

        def fmt_rank(rank: int | None) -> str:
            return f"#{utils.format_count(rank)}" if rank is not None else myloc["unranked"]

        percent = f"{(data['collected'] / data['total_eggs']) * 100:.1f}" if data["total_eggs"] > 0 else "0.0"
        total_battles = data["wins"] + data["losses"] + data["ties"]
        win_rate = f"{(data['wins'] / total_battles) * 100:.1f}%" if total_battles > 0 else "—"

        e = discord.Embed(
            title=myloc["title"],
            description=display,
            color=discord.Color.blurple(),
        )
        e.set_thumbnail(url=target.display_avatar.url)

        e.add_field(
            name=myloc["collection"],
            value=myloc["collection_value"].format(
                collected=utils.format_count(data["collected"]),
                total=utils.format_count(data["total_eggs"]),
                percent=percent,
                secret=utils.format_count(data["collected_secret"]),
                rank=fmt_rank(data["collected_rank"]),
            ),
            inline=True,
        )
        e.add_field(
            name=myloc["creations"],
            value=myloc["creations_value"].format(
                created=utils.format_count(data["created"]),
                secret=utils.format_count(data["created_secret"]),
                times_collected=utils.format_count(data["times_collected"]),
                egg_wins=utils.format_count(data["egg_wins"]),
                total_votes=utils.format_count(data.get("total_vote_score", 0)),
                rank=fmt_rank(data["created_rank"]),
            ),
            inline=True,
        )
        e.add_field(
            name=myloc["battles"],
            value=myloc["battles_value"].format(
                wins=utils.format_count(data["wins"]),
                losses=utils.format_count(data["losses"]),
                ties=utils.format_count(data["ties"]),
                win_rate=win_rate,
                votes=utils.format_count(data["votes_cast"]),
                rank=fmt_rank(data["battler_rank"]),
            ),
            inline=False,
        )

        highlights = []
        if data["top_collected"]:
            highlights.append(myloc["most_collected"].format(
                egg_id=data["top_collected"]["id"],
                count=utils.format_count(data["top_collected"]["count"]),
            ))
        if data["top_winner"]:
            highlights.append(myloc["most_wins"].format(
                egg_id=data["top_winner"]["id"],
                count=utils.format_count(data["top_winner"]["count"]),
            ))
        if data.get("top_voted"):
            highlights.append(myloc["highest_voted"].format(
                egg_id=data["top_voted"]["id"],
                score=utils.format_count(data["top_voted"]["score"]),
            ))

        if highlights:
            e.add_field(name=myloc["highlights"], value="\n".join(highlights), inline=False)

        utils.brand_embed(e, lines)

        await ctx.followup.send(embed=e)


    async def collect_user_stats(self, dbuser: User) -> dict:
        total_eggs = await Egg.filter(pending_scan=False).count()
        collected = await dbuser.collected.filter(pending_scan=False).count()
        collected_secret = await dbuser.collected.filter(pending_scan=False, secret=True).count()

        created_rows = await Egg.filter(creator=dbuser, pending_scan=False).annotate(c=Count("collectors")).order_by("-c", "id").values("id", "secret", "c")
        created = len(created_rows)
        created_secret = sum(1 for row in created_rows if row["secret"])
        times_collected = sum(row["c"] for row in created_rows)
        top_collected = created_rows[0] if created_rows and created_rows[0]["c"] > 0 else None

        win_rows = await Egg.filter(creator=dbuser, pending_scan=False).annotate(w=Count("battle_wins")).order_by("-w", "id").values("id", "w")
        egg_wins = sum(row["w"] for row in win_rows)
        top_winner = win_rows[0] if win_rows and win_rows[0]["w"] > 0 else None

        battles = await Battle.filter(status=BattleStatus.FINISHED).filter(
            Q(user_a_id=dbuser.id) | Q(user_b_id=dbuser.id)
        ).values("winner_user_id")
        wins = sum(1 for row in battles if row["winner_user_id"] == dbuser.id)
        ties = sum(1 for row in battles if row["winner_user_id"] is None)
        losses = len(battles) - wins - ties
        votes_cast = await BattleVote.filter(voter_id=dbuser.id).count()

        col_rank, col_count = await utils.Leaderboard(User, "collected").rank_of(dbuser.id)
        cre_rank, cre_count = await utils.Leaderboard(User, "eggs").rank_of(dbuser.id)
        bat_rank, bat_count = await utils.Leaderboard(User, "user_battle_wins").rank_of(dbuser.id)

        return {
            "total_eggs": total_eggs,
            "collected": collected,
            "collected_secret": collected_secret,
            "collected_rank": col_rank if col_count > 0 else None,
            "created": created,
            "created_secret": created_secret,
            "times_collected": times_collected,
            "egg_wins": egg_wins,
            "created_rank": cre_rank if cre_count > 0 else None,
            "top_collected": top_collected,
            "top_winner": top_winner,
            "wins": wins,
            "losses": losses,
            "ties": ties,
            "votes_cast": votes_cast,
            "battler_rank": bat_rank if bat_count > 0 else None,
        }

    @app.command(name="stats", description="stats_description")
    @app.rename(user="stats_user")
    @app.describe(user="stats_user_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def stats(self, ctx: discord.Interaction, user: discord.User | None = None):
        if not await utils.ensure_not_ratelimited(ctx, "read"):
            return

        await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "eggstras/stats")

        target = user or ctx.user

        if target.bot:
            await ctx.followup.send(myloc["bot"])
            return

        dbuser = await User.get_or_none(id=target.id)
        is_self = target.id == ctx.user.id
        display = utils.format_user_display(target, username=target.name if (is_self or (dbuser and dbuser.public)) else None)

        if dbuser is None:
            await ctx.followup.send(myloc["no_data"].format(user=display))
            return

        data = await self.collect_user_stats(dbuser)

        def fmt_rank(rank: int | None) -> str:
            return f"#{utils.format_count(rank)}" if rank is not None else myloc["unranked"]

        percent = f"{(data['collected'] / data['total_eggs']) * 100:.1f}" if data["total_eggs"] > 0 else "0.0"
        total_battles = data["wins"] + data["losses"] + data["ties"]
        win_rate = f"{(data['wins'] / total_battles) * 100:.1f}%" if total_battles > 0 else "—"

        e = discord.Embed(
            title=myloc["title"],
            description=display,
            color=discord.Color.blurple(),
        )
        e.set_thumbnail(url=target.display_avatar.url)

        e.add_field(
            name=myloc["collection"],
            value=myloc["collection_value"].format(
                collected=utils.format_count(data["collected"]),
                total=utils.format_count(data["total_eggs"]),
                percent=percent,
                secret=utils.format_count(data["collected_secret"]),
                rank=fmt_rank(data["collected_rank"]),
            ),
            inline=True,
        )
        e.add_field(
            name=myloc["creations"],
            value=myloc["creations_value"].format(
                created=utils.format_count(data["created"]),
                secret=utils.format_count(data["created_secret"]),
                times_collected=utils.format_count(data["times_collected"]),
                egg_wins=utils.format_count(data["egg_wins"]),
                rank=fmt_rank(data["created_rank"]),
            ),
            inline=True,
        )
        e.add_field(
            name=myloc["battles"],
            value=myloc["battles_value"].format(
                wins=utils.format_count(data["wins"]),
                losses=utils.format_count(data["losses"]),
                ties=utils.format_count(data["ties"]),
                win_rate=win_rate,
                votes=utils.format_count(data["votes_cast"]),
                rank=fmt_rank(data["battler_rank"]),
            ),
            inline=False,
        )

        highlights = []
        if data["top_collected"]:
            highlights.append(myloc["most_collected"].format(
                egg_id=data["top_collected"]["id"],
                count=utils.format_count(data["top_collected"]["c"]),
            ))
        if data["top_winner"]:
            highlights.append(myloc["most_wins"].format(
                egg_id=data["top_winner"]["id"],
                count=utils.format_count(data["top_winner"]["w"]),
            ))

        if highlights:
            e.add_field(name=myloc["highlights"], value="\n".join(highlights), inline=False)

        utils.brand_embed(e, lines)

        await ctx.followup.send(embed=e)

async def setup(bot: commands.Bot):
    await bot.add_cog(Eggstras(bot))
