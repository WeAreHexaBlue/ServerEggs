import re

import discord

import utils
from schema import Egg, Rating
from utils.api import ApiError


def restore_media_gallery_attachments(view: discord.ui.LayoutView, message: discord.Message) -> None:
    url_to_name: dict[str, str] = {}
    for att in getattr(message, "attachments", ()) or ():
        filename = getattr(att, "filename", None)
        if not filename:
            continue
        url = getattr(att, "url", None)
        proxy_url = getattr(att, "proxy_url", None)
        if url:
            url_to_name[url.split("?", 1)[0]] = filename
        if proxy_url:
            url_to_name[proxy_url.split("?", 1)[0]] = filename

    if not url_to_name:
        return

    for child in view.walk_children():
        if isinstance(child, discord.ui.MediaGallery):
            for item in child.items:
                media = getattr(item, "media", None)
                media_url = getattr(media, "url", None)
                if not media_url or media_url.startswith("attachment://"):
                    continue
                filename = url_to_name.get(media_url.split("?", 1)[0])
                if filename:
                    media.url = f"attachment://{filename}"


def _sync_egg_stats(target: Egg, updated_egg: Egg, vote_score: int) -> None:
    target.vote_score = vote_score
    target.collections_count = updated_egg.collections_count
    target.battle_wins_count = updated_egg.battle_wins_count
    target.battle_losses_count = updated_egg.battle_losses_count
    target.battle_ties_count = updated_egg.battle_ties_count


class EggVoteButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:egg:vote:(?P<egg_id>\d+):(?P<dir>up|down)",
):
    def __init__(
        self,
        egg_id: int,
        direction: str,
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    ):
        self.egg_id = egg_id
        self.direction = direction
        emoji = "⬆️" if direction == "up" else "⬇️"
        super().__init__(
            discord.ui.Button(
                emoji=emoji,
                style=style,
                custom_id=f"seggs:egg:vote:{egg_id}:{direction}",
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
            int(match["egg_id"]),
            match["dir"],
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer()

        _, send_loc = await ctx.client.get_section(ctx, "eggs/send")

        value = 1 if self.direction == "up" else -1
        try:
            updated_egg, vote_score, _my_vote, action = await ctx.client.api.vote_egg(
                self.egg_id,
                voter_id=ctx.user.id,
                value=value,
            )
        except ApiError as err:
            msg = send_loc["not_found"].format(egg_id=self.egg_id) if err.code == "not_found" else err.message
            await ctx.followup.send(msg, ephemeral=True)
            return

        confirm_key = {
            "upvoted": "vote_upvoted",
            "downvoted": "vote_downvoted",
            "removed": "vote_removed",
        }.get(action, "vote_upvoted")
        confirm_msg = send_loc[confirm_key].format(egg_id=self.egg_id, score=vote_score)

        from .egg_views import EggLoop, GetEgg

        parent_view = getattr(self, "view", None)
        if isinstance(parent_view, GetEgg) or (
            hasattr(parent_view, "egg")
            and hasattr(parent_view, "collected")
            and hasattr(parent_view, "send_loc")
        ):
            _sync_egg_stats(parent_view.egg, updated_egg, vote_score)
            stats_item = parent_view.find_item(utils.EGG_STATS_COMPONENT_ID)
            if isinstance(stats_item, discord.ui.TextDisplay):
                stats_loc = getattr(parent_view, "myloc", None) or parent_view.send_loc
                stats_item.content = utils.egg_stats_block(
                    stats_loc,
                    updated_egg,
                    collected=parent_view.collected,
                )
                try:
                    await ctx.edit_original_response(view=parent_view)
                except discord.DiscordException:
                    pass
                await ctx.followup.send(confirm_msg, ephemeral=True)
                return

        if isinstance(parent_view, EggLoop):
            for item in parent_view.items:
                if item.id == self.egg_id:
                    _sync_egg_stats(item, updated_egg, vote_score)

            if parent_view.items and parent_view.items[0].id == self.egg_id:
                stats_item = parent_view.find_item(utils.EGG_STATS_COMPONENT_ID)
                if isinstance(stats_item, discord.ui.TextDisplay):
                    stats_item.content = utils.egg_stats_block(parent_view.send_loc, updated_egg)
                    try:
                        await ctx.edit_original_response(view=parent_view)
                    except discord.DiscordException:
                        pass
                    await ctx.followup.send(confirm_msg, ephemeral=True)
                    return
            await ctx.followup.send(confirm_msg, ephemeral=True)
            return

        if ctx.message is not None:
            try:
                rebuilt = discord.ui.LayoutView.from_message(ctx.message, timeout=None)
                restore_media_gallery_attachments(rebuilt, ctx.message)
                stats_item = rebuilt.find_item(utils.EGG_STATS_COMPONENT_ID)
                if isinstance(stats_item, discord.ui.TextDisplay):
                    new_content = utils.update_stats_vote_score(stats_item.content, vote_score)
                    if new_content is not None:
                        stats_item.content = new_content
                        rebuilt.stop()
                        await ctx.edit_original_response(view=rebuilt)
            except discord.DiscordException:
                pass

        await ctx.followup.send(confirm_msg, ephemeral=True)


class EggReportButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:egg:report:(?P<egg_id>\d+)",
):
    def __init__(
        self,
        egg_id: int,
        label: str = "Report",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.danger,
    ):
        self.egg_id = egg_id
        super().__init__(
            discord.ui.Button(
                label=label,
                style=style,
                custom_id=f"seggs:egg:report:{egg_id}",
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
            int(match["egg_id"]),
            label=item.label or "Report",
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        from .egg_views import ReportEgg

        lines, _ = await ctx.client.get_section(ctx, "eggs/report")
        await ctx.response.send_modal(ReportEgg(ctx.client, lines, self.egg_id, False))


class EggRollButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:egg:roll:(?P<rating>any|SAFE|QUESTIONABLE|EXPLICIT)",
):
    def __init__(
        self,
        rating: Rating | str | None = None,
        label: str = "Roll Another",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.primary,
    ):
        rating_key = rating.value if isinstance(rating, Rating) else (rating or "any")
        self.rating_key = rating_key
        super().__init__(
            discord.ui.Button(
                emoji="🎲",
                label=label,
                style=style,
                custom_id=f"seggs:egg:roll:{rating_key}",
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
            match["rating"],
            label=item.label or "Roll Another",
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        eggs_cog = ctx.client.get_cog("Eggs")
        if eggs_cog is None:
            return

        rating = None if self.rating_key == "any" else Rating(self.rating_key)
        await eggs_cog.send(ctx, None, rating)


class EggBattleButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:egg:battle:(?P<egg_id>\d+)",
):
    def __init__(
        self,
        egg_id: int,
        label: str | None = None,
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    ):
        self.egg_id = egg_id
        super().__init__(
            discord.ui.Button(
                emoji="⚔️",
                label=label,
                style=style,
                custom_id=f"seggs:egg:battle:{egg_id}",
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
            int(match["egg_id"]),
            label=item.label,
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        _, send_loc = await ctx.client.get_section(ctx, "eggs/send")
        if ctx.guild is None:
            await ctx.response.send_message(send_loc["button"]["battle_guild_only"], ephemeral=True)
            return

        if not await utils.ensure_not_ratelimited(ctx, "battle"):
            return

        await ctx.response.defer()

        battles_cog = ctx.client.get_cog("Battles")
        if battles_cog is None:
            return

        lines, myloc = await ctx.client.get_section(ctx, "battles/battle")
        try:
            battle = await ctx.client.api.create_battle(
                guild_id=ctx.guild.id,
                is_nsfw=utils.channel_is_nsfw(ctx.channel),
                egg_a_id=self.egg_id,
                is_challenge=False,
                allow_secret=True,
            )
        except ApiError as err:
            await battles_cog._send_api_error(
                ctx,
                lines,
                myloc,
                err,
                egg_id=self.egg_id,
                ephemeral=True,
            )
            return

        await battles_cog.start_battle(ctx, battle)


class AutoDropCollectButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:autodrop:claim:(?P<egg_id>\d+)",
):
    def __init__(
        self,
        egg_id: int,
        label: str = "Collect",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.success,
        disabled: bool = False,
    ):
        self.egg_id = egg_id
        super().__init__(
            discord.ui.Button(
                emoji="✅" if disabled else "🥚",
                label=label,
                style=style,
                disabled=disabled,
                custom_id=f"seggs:autodrop:claim:{egg_id}",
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
            int(match["egg_id"]),
            label=item.label or "Collect",
            style=item.style,
            disabled=item.disabled,
        )

    async def callback(self, ctx: discord.Interaction):
        if ctx.guild is None or ctx.message is None:
            return

        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer(ephemeral=True)
        _, boost_loc = await ctx.client.get_section(ctx, "boost")

        try:
            res = await ctx.client.api.claim_auto_drop_egg(
                self.egg_id,
                user_id=ctx.user.id,
                message_id=ctx.message.id,
                guild_id=ctx.guild.id,
            )
        except ApiError as err:
            await ctx.followup.send(err.message, ephemeral=True)
            return

        if res.get("already_owned"):
            await ctx.followup.send(
                boost_loc["auto_drop_already_owned"].format(egg_id=self.egg_id),
                ephemeral=True,
            )
            return

        claimed = bool(res.get("claimed"))
        claimer_name: str | None = None
        if claimed:
            claimer_name = discord.utils.escape_markdown(ctx.user.display_name)
        else:
            raw_claimer_id = res.get("claimed_by_user_id")
            if raw_claimer_id:
                claimer = await utils.get_or_fetch_user(ctx.client, int(raw_claimer_id))
                if claimer is not None:
                    claimer_name = discord.utils.escape_markdown(claimer.display_name)

        try:
            guild_cfg = await ctx.client.api.get_guild(ctx.guild.id)
            guild_lang = guild_cfg.lang if guild_cfg else "en"
        except ApiError:
            guild_lang = "en"
        guild_lines = ctx.client.resolved_lines(guild_lang)
        guild_boost_loc = ctx.client.get_lines("boost", guild_lines)

        try:
            rebuilt = discord.ui.LayoutView.from_message(ctx.message, timeout=None)
            restore_media_gallery_attachments(rebuilt, ctx.message)
            target_id = f"seggs:autodrop:claim:{self.egg_id}"
            already_disabled = False
            for child in rebuilt.walk_children():
                if isinstance(child, discord.ui.Button) and child.custom_id == target_id:
                    already_disabled = bool(child.disabled)
                    child.disabled = True
                    child.style = discord.ButtonStyle.secondary
                    child.emoji = "✅"
                    child.label = guild_boost_loc["auto_drop_claimed_btn"]
            header = rebuilt.find_item(utils.AUTO_DROP_HEADER_COMPONENT_ID)
            if (
                isinstance(header, discord.ui.TextDisplay)
                and claimer_name
                and not already_disabled
                and guild_boost_loc["auto_drop_claimed_marker"] not in header.content
            ):
                header.content = (
                    f"{header.content} · "
                    f"{guild_boost_loc['auto_drop_claimed_by'].format(user=claimer_name)}"
                )
            rebuilt.stop()
            await ctx.message.edit(view=rebuilt, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            pass

        msg_key = "auto_drop_claimed_success" if claimed else "auto_drop_already_claimed"
        await ctx.followup.send(
            boost_loc[msg_key].format(egg_id=self.egg_id),
            ephemeral=True,
        )
