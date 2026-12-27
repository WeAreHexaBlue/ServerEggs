import collections
import random

import discord
from discord import app_commands as app
from discord.ext import commands

import utils
import views
from schema import Egg, Rating
from utils.api import ApiError

MAX_TOTAL_EMBED_CHARS = 6000


def _embed_char_count(embed: discord.Embed) -> int:
    total = len(embed.title or "") + len(embed.description or "")
    if embed.author and embed.author.name:
        total += len(embed.author.name)
    if embed.footer and embed.footer.text:
        total += len(embed.footer.text)
    for field in embed.fields:
        total += len(field.name or "") + len(field.value or "")
    return total


def _trim_embed_to_budget(embed: discord.Embed, budget: int) -> discord.Embed | None:
    if _embed_char_count(embed) <= budget:
        return embed
    while len(embed.fields) > 0 and _embed_char_count(embed) > budget:
        embed.remove_field(len(embed.fields) - 1)
    if _embed_char_count(embed) <= budget:
        return embed
    return None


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

    async def egg_loop(
        self,
        ctx: discord.Interaction,
        mode: str,
        check: int | None,
        rating: Rating | None,
        secret: bool | None,
        *,
        ephemeral: bool = False,
    ):
        if not await utils.ensure_not_ratelimited(ctx, "read"):
            return

        await ctx.response.defer(ephemeral=ephemeral)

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
            if (
                err.code
                in (
                    "not_collected",
                    "not_created",
                    "not_favorited",
                    "rating_not_allowed",
                    "lang_not_allowed",
                )
                and err.code in myloc
            ):
                await ctx.followup.send(myloc[err.code].format(egg_id=check), ephemeral=ephemeral)
            elif err.code == "rating_not_allowed_filter" and err.code in myloc:
                await ctx.followup.send(myloc["rating_not_allowed_filter"], ephemeral=ephemeral)
            else:
                await ctx.followup.send(err.message, ephemeral=ephemeral)
            return

        if not loop:
            await ctx.followup.send(myloc["empty"], ephemeral=ephemeral)
            return

        guild = await self.bot.api.get_guild(guild_id) if guild_id else None
        reveal_private = await utils.can_override_user_privacy(self.bot, ctx)

        eggs = collections.deque(loop)
        eggs.rotate(random.randint(0, len(eggs)))

        view = await views.EggLoop.create(self.bot, lines, myloc, ctx.user, eggs, guild=guild, reveal_private=reveal_private)
        sfile = view.sfile or discord.utils.MISSING

        await ctx.followup.send(file=sfile, view=view, ephemeral=ephemeral)

    @loop_command("collected", "collected")
    async def collected(self, ctx: discord.Interaction, check: int | None, rating: Rating | None, secret: bool | None):
        await self.egg_loop(ctx, "collected", check, rating, secret)

    @loop_command("my-eggs", "my-eggs")
    async def my_eggs(self, ctx: discord.Interaction, check: int | None, rating: Rating | None, secret: bool | None):
        await self.egg_loop(ctx, "created", check, rating, secret)

    @app.command(name="search", description="search_description")
    @app.rename(text="search_text", tags="search_tags")
    @app.describe(text="search_text_description", tags="search_tags_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def search(self, ctx: discord.Interaction, text: str | None = None, tags: str | None = None):
        if not await utils.ensure_not_ratelimited(ctx, "search"):
            return

        query = (text or "").strip()
        tag_query = (tags or "").strip()
        lines, myloc = await self.bot.get_section(ctx, "eggstras/search")

        if not query and not tag_query:
            await ctx.response.send_message(myloc["no_query"], ephemeral=True)
            return

        await ctx.response.defer()

        guild_id = ctx.guild.id if ctx.guild else None
        is_nsfw = utils.channel_is_nsfw(ctx.channel)

        eggs = await self.bot.api.search_eggs(
            query,
            tag=tag_query or None,
            guild_id=guild_id,
            is_nsfw=is_nsfw,
        )

        if not eggs:
            raw_display = " · ".join(
                part for part in (query, f"tags: {tag_query}" if tag_query else "") if part
            )
            display_query = discord.utils.escape_markdown(raw_display)
            await ctx.followup.send(myloc["empty"].format(query=display_query))
            return

        guild = await self.bot.api.get_guild(guild_id) if guild_id else None
        reveal_private = await utils.can_override_user_privacy(self.bot, ctx)

        loop = collections.deque(eggs)

        view = await views.EggLoop.create(self.bot, lines, myloc, ctx.user, loop, guild=guild, reveal_private=reveal_private)

        await ctx.followup.send(
            file=view.sfile or discord.utils.MISSING,
            view=view,
        )

    favorites = app.Group(
        name="favorites",
        description="favorites_description",
        allowed_contexts=app.AppCommandContext(guild=True, dm_channel=True, private_channel=True),
    )

    @favorites.command(name="favorites_list", description="favorites_list_description")
    @app.choices(rating=list(utils.RATING_CHOICES))
    @app.rename(check="favorites_check", rating="favorites_rating", secret="favorites_secret")
    @app.describe(
        check="favorites_check_description",
        rating="favorites_rating_description",
        secret="favorites_secret_description",
    )
    async def favorites_list(
        self,
        ctx: discord.Interaction,
        check: int | None = None,
        rating: Rating | None = None,
        secret: bool | None = None,
    ):
        await self.egg_loop(ctx, "favorites", check, rating, secret, ephemeral=True)

    @favorites.command(name="favorites_add", description="favorites_add_description")
    @app.rename(egg_id="favorites_egg_id")
    @app.describe(egg_id="favorites_egg_id_description")
    async def favorites_add(self, ctx: discord.Interaction, egg_id: int):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer(ephemeral=True)
        _, myloc = await self.bot.get_section(ctx, "eggstras/favorites")
        try:
            await self.bot.api.favorite_egg(ctx.user.id, egg_id)
        except ApiError as err:
            if err.code == "not_found":
                await ctx.followup.send(myloc["not_found"].format(egg_id=egg_id), ephemeral=True)
            else:
                await ctx.followup.send(err.message, ephemeral=True)
            return

        await ctx.followup.send(myloc["added"].format(egg_id=egg_id), ephemeral=True)

    @favorites.command(name="favorites_remove", description="favorites_remove_description")
    @app.rename(egg_id="favorites_egg_id")
    @app.describe(egg_id="favorites_egg_id_description")
    async def favorites_remove(self, ctx: discord.Interaction, egg_id: int):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer(ephemeral=True)
        _, myloc = await self.bot.get_section(ctx, "eggstras/favorites")
        res = await self.bot.api.unfavorite_egg(ctx.user.id, egg_id)
        key = "removed" if res.get("removed", True) else "not_saved"
        await ctx.followup.send(myloc[key].format(egg_id=egg_id), ephemeral=True)

    showcase = app.Group(
        name="showcase",
        description="showcase_description",
        allowed_contexts=app.AppCommandContext(guild=True, dm_channel=True, private_channel=True),
    )

    @showcase.command(name="showcase_view", description="showcase_view_description")
    @app.rename(user="showcase_user")
    @app.describe(user="showcase_user_description")
    async def showcase_view(self, ctx: discord.Interaction, user: discord.User | None = None):
        if not await utils.ensure_not_ratelimited(ctx, "read"):
            return

        await ctx.response.defer()
        lines, myloc = await self.bot.get_section(ctx, "eggstras/showcase")
        target = user or ctx.user

        if target.bot:
            await ctx.followup.send(myloc["bot"])
            return

        can_override = await utils.can_override_user_privacy(self.bot, ctx)
        owner_is_supporter = await utils.is_user_supporter(self.bot, target.id)
        try:
            res = await self.bot.api.get_user_showcase(
                target.id,
                viewer_id=ctx.user.id,
                can_override_privacy=can_override,
                owner_is_supporter=owner_is_supporter,
                is_nsfw=utils.channel_is_nsfw(ctx.channel),
                guild_id=ctx.guild.id if ctx.guild else None,
            )
        except ApiError as err:
            if err.status == 403:
                display = utils.format_user_display(target, supporter=False)
                await ctx.followup.send(myloc["private"].format(user=display))
            elif err.status == 404:
                display = utils.format_user_display(target, supporter=False)
                await ctx.followup.send(myloc["empty_user"].format(user=display))
            else:
                await ctx.followup.send(err.message)
            return

        eggs_data = res.get("eggs") or []
        if not eggs_data:
            display = utils.format_user_display(
                target,
                username=target.name if (target.id == ctx.user.id or can_override) else None,
                supporter=bool((target.id == ctx.user.id or can_override) and owner_is_supporter),
            )
            await ctx.followup.send(myloc["empty_user"].format(user=display))
            return

        guild_id = ctx.guild.id if ctx.guild else None
        guild = await self.bot.api.get_guild(guild_id) if guild_id else None
        eggs = collections.deque(Egg.from_api(item) for item in eggs_data)
        loop_loc = self.bot.get_lines("eggstras/loop", lines)
        view = await views.EggLoop.create(
            self.bot,
            lines,
            loop_loc,
            ctx.user,
            eggs,
            guild=guild,
            reveal_private=can_override,
        )
        await ctx.followup.send(file=view.sfile or discord.utils.MISSING, view=view)

    @showcase.command(name="showcase_pin", description="showcase_pin_description")
    @app.rename(egg_id="showcase_egg_id")
    @app.describe(egg_id="showcase_egg_id_description")
    async def showcase_pin(self, ctx: discord.Interaction, egg_id: int):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer(ephemeral=True)
        _, myloc = await self.bot.get_section(ctx, "eggstras/showcase")
        is_supporter = await utils.is_ctx_supporter(ctx)
        try:
            res = await self.bot.api.pin_showcase_egg(
                ctx.user.id,
                egg_id,
                is_supporter=is_supporter,
            )
        except ApiError as err:
            if err.code == "not_found":
                await ctx.followup.send(myloc["not_found"].format(egg_id=egg_id), ephemeral=True)
            elif err.code == "not_owned":
                await ctx.followup.send(myloc["not_owned"], ephemeral=True)
            elif err.code == "showcase_full":
                await ctx.followup.send(
                    myloc["full"].format(
                        count=err.data.get("count", 0),
                        limit=err.data.get("limit", 3),
                    ),
                    ephemeral=True,
                )
            else:
                await ctx.followup.send(err.message, ephemeral=True)
            return

        await ctx.followup.send(
            myloc["pinned"].format(
                egg_id=egg_id,
                count=res.get("showcase_count", 1),
                limit=res.get("showcase_limit", 3),
            ),
            ephemeral=True,
        )

    @showcase.command(name="showcase_unpin", description="showcase_unpin_description")
    @app.rename(egg_id="showcase_egg_id")
    @app.describe(egg_id="showcase_egg_id_description")
    async def showcase_unpin(self, ctx: discord.Interaction, egg_id: int):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer(ephemeral=True)
        _, myloc = await self.bot.get_section(ctx, "eggstras/showcase")
        is_supporter = await utils.is_ctx_supporter(ctx)
        res = await self.bot.api.unpin_showcase_egg(
            ctx.user.id,
            egg_id,
            is_supporter=is_supporter,
        )
        key = "unpinned" if res.get("removed", True) else "not_pinned"
        await ctx.followup.send(myloc[key].format(egg_id=egg_id), ephemeral=True)

    leaderboard = app.Group(
        name="leaderboard",
        description="leaderboard_description",
        allowed_contexts=app.AppCommandContext(guild=True, dm_channel=True, private_channel=True),
    )

    async def send_leaderboard(
        self,
        ctx: discord.Interaction,
        category: str,
        title_key: str,
        name_resolver,
        self_id: int | None,
        *,
        self_suffix_key: str = "you",
    ):
        if not await utils.ensure_not_ratelimited(ctx, "read"):
            return

        await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "eggstras/leaderboard")

        data = await self.bot.api.get_leaderboard(category, limit=15, self_id=self_id)
        reveal_private = await utils.can_override_user_privacy(self.bot, ctx)
        supporter_ids = await utils.get_supporter_ids(self.bot)

        async def _resolve(bot, entry: dict) -> str:
            return await name_resolver(
                bot,
                entry,
                reveal_private=reveal_private,
                supporter_ids=supporter_ids,
                self_id=ctx.user.id,
            )

        entries = await utils.render_entries(
            self.bot,
            data,
            _resolve,
            self_id=self_id,
            self_suffix=myloc[self_suffix_key],
        )

        e = discord.Embed(
            title=myloc[title_key],
            color=discord.Color.blurple(),
            description="\n".join(entries),
        )
        utils.brand_embed(e, lines)

        await ctx.followup.send(embed=e)

    async def resolve_user_name(
        self,
        bot,
        entry: dict,
        *,
        reveal_private: bool = False,
        supporter_ids: set[int] | None = None,
        self_id: int | None = None,
    ) -> str:
        user_id = int(entry["id"])
        is_public = bool(entry.get("public", True))
        can_reveal = is_public or reveal_private or (self_id is not None and user_id == self_id)
        is_supporter = bool(can_reveal and supporter_ids and user_id in supporter_ids)
        user = await utils.get_or_fetch_user(bot, user_id)

        if user is None:
            if not can_reveal:
                return "Private User"
            badge = f" {utils.SUPPORTER_BADGE}" if is_supporter else ""
            return f"User `{user_id}`{badge}"

        username = user.name if can_reveal else None
        return utils.format_user_display(user, username=username, supporter=is_supporter)

    @leaderboard.command(name="leaderboard_collections", description="leaderboard_collections_description")
    async def lb_collections(self, ctx: discord.Interaction):
        await self.send_leaderboard(ctx, "collections", "collections", self.resolve_user_name, ctx.user.id)

    @leaderboard.command(name="leaderboard_creations", description="leaderboard_creations_description")
    async def lb_creations(self, ctx: discord.Interaction):
        await self.send_leaderboard(ctx, "creations", "creations", self.resolve_user_name, ctx.user.id)

    async def resolve_egg_name(
        self,
        bot,
        entry: dict,
        *,
        reveal_private: bool = False,
        supporter_ids: set[int] | None = None,
        self_id: int | None = None,
    ) -> str:
        egg_id = int(entry["id"])
        creator_id = int(entry["creator_id"]) if entry.get("creator_id") else None
        creator = await utils.get_or_fetch_user(bot, creator_id) if creator_id else None
        is_creator_public = bool(entry.get("creator_public", False))
        can_reveal = is_creator_public or reveal_private or (self_id is not None and creator_id == self_id)
        badge = (
            f" {utils.SUPPORTER_BADGE}"
            if (creator_id and can_reveal and supporter_ids and creator_id in supporter_ids)
            else ""
        )

        if creator is not None:
            creator_name = f"**{discord.utils.escape_markdown(creator.display_name)}**"
        elif creator_id is None:
            creator_name = "Anonymous"
        elif not can_reveal:
            creator_name = "Unknown User"
        else:
            creator_name = f"`{creator_id}`"
        return f"**Egg #{egg_id}** by {creator_name}{badge}"

    @leaderboard.command(name="leaderboard_battles", description="leaderboard_battles_description")
    async def lb_battles(self, ctx: discord.Interaction):
        await self.send_leaderboard(ctx, "battles", "battles", self.resolve_egg_name, None)

    @leaderboard.command(name="leaderboard_battlers", description="leaderboard_battlers_description")
    async def lb_battlers(self, ctx: discord.Interaction):
        await self.send_leaderboard(ctx, "battlers", "battlers", self.resolve_user_name, ctx.user.id)

    @leaderboard.command(name="leaderboard_votes", description="leaderboard_votes_description")
    async def lb_votes(self, ctx: discord.Interaction):
        await self.send_leaderboard(ctx, "votes", "votes", self.resolve_egg_name, None)

    async def resolve_guild_name(
        self,
        bot,
        entry: dict,
        *,
        reveal_private: bool = False,
        supporter_ids: set[int] | None = None,
        self_id: int | None = None,
    ) -> str:
        guild_id = int(entry["id"])
        guild = bot.get_guild(guild_id) if bot is not None else None
        raw_name = guild.name if guild is not None else f"Server #{str(guild_id)[-4:]}"
        safe_name = discord.utils.escape_markdown(raw_name).replace("[", r"\[").replace("]", r"\]")
        boost_count = int(entry.get("boost_count") or 0)
        badge = ""
        if boost_count >= 2:
            badge = f" {utils.SUPPORTER_BADGE} ×{boost_count}"
        elif boost_count >= 1:
            badge = f" {utils.SUPPORTER_BADGE}"
        return f"[**{safe_name}**]({utils.LINKS['website']}/servers/{guild_id}){badge}"

    @leaderboard.command(name="leaderboard_server_creations", description="leaderboard_server_creations_description")
    async def lb_server_creations(self, ctx: discord.Interaction):
        await self.send_leaderboard(
            ctx,
            "server_creations",
            "server_creations",
            self.resolve_guild_name,
            ctx.guild.id if ctx.guild else None,
            self_suffix_key="this_server",
        )

    @leaderboard.command(name="leaderboard_server_collections", description="leaderboard_server_collections_description")
    async def lb_server_collections(self, ctx: discord.Interaction):
        await self.send_leaderboard(
            ctx,
            "server_collections",
            "server_collections",
            self.resolve_guild_name,
            ctx.guild.id if ctx.guild else None,
            self_suffix_key="this_server",
        )

    @leaderboard.command(name="leaderboard_servers", description="leaderboard_servers_description")
    async def lb_servers(self, ctx: discord.Interaction):
        await self.send_leaderboard(
            ctx,
            "servers",
            "servers",
            self.resolve_guild_name,
            ctx.guild.id if ctx.guild else None,
            self_suffix_key="this_server",
        )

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

        can_override = await utils.can_override_user_privacy(self.bot, ctx)
        res = await self.bot.api.get_user_stats(
            target.id,
            viewer_id=ctx.user.id,
            can_override_privacy=can_override,
        )
        user_info = res.get("user")
        is_self = target.id == ctx.user.id
        is_public = bool(user_info.get("public", True)) if user_info else True
        can_reveal = is_self or can_override or is_public
        is_supporter = bool(can_reveal and await utils.is_user_supporter(self.bot, target.id))
        display = utils.format_user_display(
            target,
            username=target.name if can_reveal else None,
            supporter=is_supporter,
        )

        if not can_reveal and user_info:
            await ctx.followup.send(myloc["private"].format(user=display))
            return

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
            description=f"{display}\n{myloc['supporter_badge']}" if is_supporter else display,
            color=discord.Color(utils.SUPPORTER_COLOR) if is_supporter else discord.Color.blurple(),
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
                daily_streak=utils.format_count(data.get("daily_streak", 0)),
                daily_best_streak=utils.format_count(data.get("daily_best_streak", 0)),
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

        try:
            showcase_res = await self.bot.api.get_user_showcase(
                target.id,
                viewer_id=ctx.user.id,
                can_override_privacy=can_override,
                owner_is_supporter=is_supporter,
                is_nsfw=utils.channel_is_nsfw(ctx.channel),
                guild_id=ctx.guild.id if ctx.guild else None,
            )
        except ApiError:
            showcase_res = {}
        showcase_eggs = showcase_res.get("eggs") or []
        if showcase_eggs:
            labels = [
                f"**Egg #{item['id']}**" + (" ⭐" if item.get("secret") else "")
                for item in showcase_eggs
            ]
            e.add_field(name=myloc["showcase"], value=" · ".join(labels), inline=False)

        achievements = data.get("achievements") or []
        unlocked_achievements = [a for a in achievements if a.get("unlocked")]
        if unlocked_achievements:
            lang = await self.bot.get_lang(ctx)
            parts: list[str] = []
            used_len = 0
            total_unlocked = len(unlocked_achievements)
            for idx, ach in enumerate(unlocked_achievements):
                label = (
                    utils.resolve_localized_field(
                        ach.get("localizations"), lang, "name", ach.get("name")
                    )
                    or ach.get("key")
                    or "Badge"
                )
                piece = f"{ach.get('emoji', '🏆')} {label}"
                sep = " · " if parts else ""
                remaining = total_unlocked - idx - 1
                suffix = f" · (+{remaining})" if remaining > 0 else ""
                if parts and used_len + len(sep) + len(piece) + len(suffix) > 1024:
                    parts.append(f"(+{total_unlocked - idx})")
                    break
                parts.append(piece)
                used_len += len(sep) + len(piece)
            value = " · ".join(parts)
            if len(value) > 1024:
                value = value[:1021] + "..."
            e.add_field(
                name=myloc["achievements"].format(
                    unlocked=total_unlocked,
                    total=len(achievements),
                ),
                value=value,
                inline=False,
            )

        utils.brand_embed(e, lines)

        await ctx.followup.send(embed=e)

    @app.command(name="event", description="event_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def event(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "read"):
            return

        await ctx.response.defer()
        lines, myloc = await self.bot.get_section(ctx, "eggstras/event")

        events = await self.bot.api.list_events()
        active = [ev for ev in events if ev.status == "active"]
        upcoming = sorted(
            [ev for ev in events if ev.status == "upcoming"],
            key=lambda ev: ev.starts_at.timestamp() if ev.starts_at else 0,
        )

        link_view = discord.ui.View()
        link_view.add_item(
            discord.ui.Button(
                emoji="🌐",
                label=myloc["view_web"],
                url=f"{utils.LINKS['website']}/events",
            )
        )

        lang = await self.bot.get_lang(ctx)

        if active:
            lb_loc = lines["eggstras"]["leaderboard"]
            can_override = await utils.can_override_user_privacy(self.bot, ctx)
            supporter_ids = await utils.get_supporter_ids(self.bot)

            async def _resolve_hunt_user(raw_uid, is_public: bool) -> str:
                if raw_uid is None:
                    return "Private User"
                return await self.resolve_user_name(
                    self.bot,
                    {"id": raw_uid, "public": is_public},
                    reveal_private=can_override,
                    supporter_ids=supporter_ids,
                    self_id=ctx.user.id,
                )

            def _clamp_field(field_lines: list[str], limit: int = 1024) -> str:
                out: list[str] = []
                total = 0
                for line in field_lines:
                    extra = len(line) + (1 if out else 0)
                    if out and total + extra > limit:
                        break
                    if not out and len(line) > limit:
                        return f"{line[: limit - 1]}…"
                    out.append(line)
                    total += extra
                return "\n".join(out)

            embeds: list[discord.Embed] = []
            total_embed_chars = 0
            for ev in active[:3]:
                try:
                    color = discord.Color(int(ev.accent_color.lstrip("#"), 16))
                except ValueError:
                    color = discord.Color.gold()

                ev_name = utils.resolve_localized_field(ev.localizations, lang, "name", ev.name) or ev.name
                ev_desc = utils.resolve_localized_field(ev.localizations, lang, "description", ev.description)

                desc_parts: list[str] = []
                if ev_desc:
                    desc_parts.append(ev_desc)
                desc_parts.append(myloc["how_to_join"].format(tag=ev.tag))
                if ev.ends_at:
                    desc_parts.append(myloc["ends_label"].format(ts=int(ev.ends_at.timestamp())))

                e = discord.Embed(
                    title=f"{ev.emoji} {ev_name}",
                    description="\n\n".join(desc_parts),
                    color=color,
                )

                lb = await self.bot.api.get_event_leaderboard(ev.id, limit=5)
                if lb:
                    e.add_field(
                        name=myloc["stats_label"],
                        value=f"🥚 **{utils.format_count(lb.get('total_eggs', 0))}** · 👥 **{utils.format_count(lb.get('participant_count', 0))}**",
                        inline=False,
                    )

                    creators = lb.get("top_creators") or []
                    if creators:
                        creator_lines: list[str] = []
                        for idx, entry in enumerate(creators, start=1):
                            raw_uid = entry.get("user_id")
                            uid = int(raw_uid) if raw_uid is not None else None
                            label = await _resolve_hunt_user(
                                raw_uid,
                                bool(entry.get("public", True)),
                            )
                            score_text = utils.format_message(
                                myloc["creator_score"],
                                locale=lang,
                                eggs=int(entry.get("egg_count", 0)),
                                votes=int(entry.get("total_votes", 0)),
                            )
                            creator_lines.append(
                                utils.format_leaderboard_row(
                                    int(entry.get("rank") or idx),
                                    label,
                                    score_text,
                                    self_row=uid is not None and uid == ctx.user.id,
                                    self_suffix=lb_loc["you"],
                                )
                            )
                        e.add_field(
                            name=myloc["top_creators"],
                            value=_clamp_field(creator_lines),
                            inline=False,
                        )
                    else:
                        e.add_field(
                            name=myloc["top_creators"],
                            value=myloc["no_entries"].format(tag=ev.tag),
                            inline=False,
                        )

                    collectors = lb.get("top_collectors") or []
                    if collectors:
                        collector_lines: list[str] = []
                        for idx, entry in enumerate(collectors, start=1):
                            raw_uid = entry.get("user_id")
                            uid = int(raw_uid) if raw_uid is not None else None
                            label = await _resolve_hunt_user(
                                raw_uid,
                                bool(entry.get("public", True)),
                            )
                            score_text = utils.format_message(
                                myloc["collector_score"],
                                locale=lang,
                                count=int(entry.get("collected_count", 0)),
                            )
                            collector_lines.append(
                                utils.format_leaderboard_row(
                                    int(entry.get("rank") or idx),
                                    label,
                                    score_text,
                                    self_row=uid is not None and uid == ctx.user.id,
                                    self_suffix=lb_loc["you"],
                                )
                            )
                        e.add_field(
                            name=myloc["top_collectors"],
                            value=_clamp_field(collector_lines),
                            inline=False,
                        )
                    else:
                        e.add_field(
                            name=myloc["top_collectors"],
                            value=myloc["no_collections"],
                            inline=False,
                        )

                    servers_collected_in = lb.get("top_servers_collected_in") or []
                    if servers_collected_in:
                        srv_in_lines: list[str] = []
                        for idx, entry in enumerate(servers_collected_in, start=1):
                            guild_id = int(entry["guild_id"])
                            label = await self.resolve_guild_name(
                                self.bot,
                                {
                                    "id": guild_id,
                                    "boost_count": entry.get("boost_count", 0),
                                },
                            )
                            score_text = utils.format_message(
                                myloc["server_collected_in_score"],
                                locale=lang,
                                count=int(entry.get("collections_count", 0)),
                            )
                            srv_in_lines.append(
                                utils.format_leaderboard_row(
                                    int(entry.get("rank") or idx),
                                    label,
                                    score_text,
                                    self_row=ctx.guild is not None and guild_id == ctx.guild.id,
                                    self_suffix=lb_loc["this_server"],
                                )
                            )
                        e.add_field(
                            name=myloc["top_servers_collected_in"],
                            value=_clamp_field(srv_in_lines),
                            inline=False,
                        )
                    else:
                        e.add_field(
                            name=myloc["top_servers_collected_in"],
                            value=myloc["no_servers"],
                            inline=False,
                        )

                    servers_origin = lb.get("top_servers_origin_collected") or []
                    if servers_origin:
                        srv_origin_lines: list[str] = []
                        for idx, entry in enumerate(servers_origin, start=1):
                            guild_id = int(entry["guild_id"])
                            label = await self.resolve_guild_name(
                                self.bot,
                                {
                                    "id": guild_id,
                                    "boost_count": entry.get("boost_count", 0),
                                },
                            )
                            score_text = utils.format_message(
                                myloc["server_origin_score"],
                                locale=lang,
                                collections=int(entry.get("collections_count", 0)),
                                eggs=int(entry.get("egg_count", 0)),
                            )
                            srv_origin_lines.append(
                                utils.format_leaderboard_row(
                                    int(entry.get("rank") or idx),
                                    label,
                                    score_text,
                                    self_row=ctx.guild is not None and guild_id == ctx.guild.id,
                                    self_suffix=lb_loc["this_server"],
                                )
                            )
                        e.add_field(
                            name=myloc["top_servers_origin_collected"],
                            value=_clamp_field(srv_origin_lines),
                            inline=False,
                        )
                    else:
                        e.add_field(
                            name=myloc["top_servers_origin_collected"],
                            value=myloc["no_servers"],
                            inline=False,
                        )

                utils.brand_embed(e, lines)
                remaining_budget = MAX_TOTAL_EMBED_CHARS - total_embed_chars
                if not embeds:
                    trimmed = _trim_embed_to_budget(e, remaining_budget)
                    if trimmed is not None:
                        embeds.append(trimmed)
                        total_embed_chars += _embed_char_count(trimmed)
                elif _embed_char_count(e) <= remaining_budget:
                    embeds.append(e)
                    total_embed_chars += _embed_char_count(e)
                else:
                    break

            await ctx.followup.send(embeds=embeds, view=link_view)
            return

        if upcoming:
            e = discord.Embed(
                title=myloc["upcoming_title"],
                color=discord.Color.blurple(),
            )
            for ev in upcoming[:5]:
                ev_name = utils.resolve_localized_field(ev.localizations, lang, "name", ev.name) or ev.name
                ev_desc = utils.resolve_localized_field(ev.localizations, lang, "description", ev.description)
                start_part = (
                    myloc["starts_label"].format(ts=int(ev.starts_at.timestamp()))
                    if ev.starts_at
                    else ""
                )
                val_parts = [f"Tag: `#{ev.tag}`"]
                if start_part:
                    val_parts.append(start_part)
                if ev_desc:
                    val_parts.append(ev_desc)
                e.add_field(
                    name=f"{ev.emoji} {ev_name}",
                    value="\n".join(val_parts),
                    inline=False,
                )
            utils.brand_embed(e, lines)
            await ctx.followup.send(embed=e, view=link_view)
            return

        await ctx.followup.send(myloc["none"], view=link_view)


async def setup(bot: commands.Bot):
    await bot.add_cog(Eggstras(bot))
