import asyncio
import re

import discord
from discord.ext import commands

import utils
from utils.api import ApiError

from .eggs import clip_modal, restore_media_gallery_attachments


class BattleVoteButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:battle:vote:(?P<battle_id>\d+):(?P<choice>[01])",
):
    def __init__(
        self,
        battle_id: int,
        choice: int,
        label: str,
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.primary,
    ):
        self.battle_id = battle_id
        self.choice = choice
        super().__init__(
            discord.ui.Button(
                label=label,
                style=style,
                custom_id=f"seggs:battle:vote:{battle_id}:{choice}",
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
            int(match["battle_id"]),
            int(match["choice"]),
            label=item.label or f"Vote {'A' if match['choice'] == '0' else 'B'}",
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        _, myloc = await ctx.client.get_section(ctx, "battles/battle")

        try:
            updated = await ctx.client.api.vote_battle(
                self.battle_id,
                voter_id=ctx.user.id,
                choice=self.choice,
            )
        except ApiError as err:
            if err.code in ("ended", "not_found"):
                await ctx.response.send_message(myloc["ended"], ephemeral=True)
            elif err.code == "banned":
                await ctx.response.send_message(myloc["banned"], ephemeral=True)
            else:
                await ctx.response.send_message(err.message, ephemeral=True)
            return

        locale = utils.pick_locale(ctx.client.locales, updated.guild_lang)
        guild_lines = utils.resolve_tokens(
            locale["lines"],
            utils.token_resolvers(ctx.client.locales, updated.guild_lang),
        )
        guild_myloc = ctx.client.get_lines("battles/battle", guild_lines)
        label_a = f"{guild_myloc['vote'].format(side='A')} ({updated.votes_a})"
        label_b = f"{guild_myloc['vote'].format(side='B')} ({updated.votes_b})"

        parent_view = getattr(self, "view", None)
        if isinstance(parent_view, BattleView):
            parent_view.vote_a_button.item.label = label_a
            parent_view.vote_b_button.item.label = label_b
            await ctx.response.edit_message(view=parent_view)
            return

        if ctx.message is not None:
            try:
                rebuilt = discord.ui.LayoutView.from_message(ctx.message, timeout=None)
                restore_media_gallery_attachments(rebuilt, ctx.message)
                id_a = f"seggs:battle:vote:{self.battle_id}:0"
                id_b = f"seggs:battle:vote:{self.battle_id}:1"
                updated_any = False

                for child in rebuilt.walk_children():
                    if isinstance(child, discord.ui.Button):
                        if child.custom_id == id_a:
                            child.label = label_a
                            updated_any = True
                        elif child.custom_id == id_b:
                            child.label = label_b
                            updated_any = True

                if updated_any:
                    await ctx.response.edit_message(view=rebuilt)
                    return
            except discord.DiscordException:
                pass

        await ctx.response.send_message(myloc["voted"], ephemeral=True)


class BattleStealButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:battle:steal:(?P<battle_id>\d+)",
):
    def __init__(
        self,
        battle_id: int,
        label: str = "Steal Egg",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.success,
    ):
        self.battle_id = battle_id
        super().__init__(
            discord.ui.Button(
                label=label,
                style=style,
                custom_id=f"seggs:battle:steal:{battle_id}",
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
            int(match["battle_id"]),
            label=item.label or "Steal Egg",
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer(ephemeral=True)
        _, myloc = await ctx.client.get_section(ctx, "battles/battle")

        try:
            updated_battle, stolen_egg_id, removed_from_loser = await ctx.client.api.steal_battle_egg(
                self.battle_id,
                actor_id=ctx.user.id,
            )
        except ApiError as err:
            if err.code == "not_winner":
                msg = myloc["steal_not_winner"]
            elif err.code == "already_stolen":
                msg = myloc["steal_already"]
            elif err.code == "already_collected":
                msg = myloc["steal_already_collected"].format(egg_id=err.data.get("egg_id", ""))
            elif err.code in ("egg_deleted", "not_found"):
                msg = myloc["steal_egg_deleted"]
            elif err.code in ("not_finished", "not_a_challenge", "no_winner"):
                msg = myloc["steal_unavailable"]
            else:
                msg = err.message
            await ctx.followup.send(msg, ephemeral=True)
            return

        locale = utils.pick_locale(ctx.client.locales, updated_battle.guild_lang)
        guild_lines = utils.resolve_tokens(
            locale["lines"],
            utils.token_resolvers(ctx.client.locales, updated_battle.guild_lang),
        )
        guild_myloc = ctx.client.get_lines("battles/battle", guild_lines)

        can_override, supporter_ids = await asyncio.gather(
            utils.can_override_user_privacy(ctx.client, ctx),
            utils.get_supporter_ids(ctx.client),
        )

        def _is_player_public(uid: int | None) -> bool:
            if uid == updated_battle.user_a_id:
                return bool(updated_battle.user_a_public)
            if uid == updated_battle.user_b_id:
                return bool(updated_battle.user_b_public)
            return False

        async def _player_label(uid: int | None) -> str:
            user = await utils.get_or_fetch_user(ctx.client, uid) if uid else None
            if user is not None:
                reveal = _is_player_public(uid) or can_override
                return utils.format_user_display(
                    user,
                    supporter=bool(reveal and uid in supporter_ids),
                )
            return guild_myloc["unknown_creator"].format(user_id=uid or "")

        winner_label, loser_label = await asyncio.gather(
            _player_label(updated_battle.winner_user_id),
            _player_label(updated_battle.loser_user_id),
        )

        steal_key = "steal_result_stolen" if removed_from_loser else "steal_result_claimed"
        steal_note = guild_myloc[steal_key].format(
            winner=winner_label,
            egg_id=stolen_egg_id,
            loser=loser_label,
        )

        confirm_key = "steal_success_stolen" if removed_from_loser else "steal_success_claimed"
        winner_confirm = myloc[confirm_key].format(egg_id=stolen_egg_id)

        result_view = utils.result_layout(
            guild_lines,
            guild_myloc,
            updated_battle,
            steal_note=steal_note,
        )

        if ctx.message is not None:
            try:
                await ctx.message.edit(view=result_view)
            except discord.DiscordException:
                pass

        await ctx.followup.send(winner_confirm, ephemeral=True)


class BattleRematchButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:battle:rematch:(?P<user_a>\d+):(?P<user_b>\d+)",
):
    def __init__(
        self,
        user_a_id: int,
        user_b_id: int,
        label: str = "Rematch",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.primary,
    ):
        self.user_a_id = user_a_id
        self.user_b_id = user_b_id
        super().__init__(
            discord.ui.Button(
                emoji="🔁",
                label=label,
                style=style,
                custom_id=f"seggs:battle:rematch:{user_a_id}:{user_b_id}",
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
            int(match["user_a"]),
            int(match["user_b"]),
            label=item.label or "Rematch",
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        lines, battle_loc = await ctx.client.get_section(ctx, "battles/battle")
        if ctx.guild is None:
            await ctx.response.send_message(battle_loc["guild_only"], ephemeral=True)
            return

        if ctx.user.id not in (self.user_a_id, self.user_b_id):
            await ctx.response.send_message(battle_loc["rematch_not_participant"], ephemeral=True)
            return

        if not await utils.ensure_not_ratelimited_peek(ctx, "battle"):
            return

        opponent_id = self.user_b_id if ctx.user.id == self.user_a_id else self.user_a_id
        opponent = await utils.get_or_fetch_user(ctx.client, opponent_id)
        if opponent is None:
            await ctx.response.send_message(battle_loc["rematch_opponent_missing"], ephemeral=True)
            return

        await ctx.response.send_modal(ChallengeStartModal(ctx.client, lines, opponent))


class BattleNewButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:battle:new",
):
    def __init__(
        self,
        label: str = "New Battle",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.primary,
    ):
        super().__init__(
            discord.ui.Button(
                emoji="🎲",
                label=label,
                style=style,
                custom_id="seggs:battle:new",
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
            label=item.label or "New Battle",
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        lines, myloc = await ctx.client.get_section(ctx, "battles/battle")
        if ctx.guild is None:
            await ctx.response.send_message(myloc["guild_only"], ephemeral=True)
            return

        if not await utils.ensure_not_ratelimited(ctx, "battle"):
            return

        await ctx.response.defer()

        battles_cog = ctx.client.get_cog("Battles")
        if battles_cog is None:
            return

        try:
            battle = await ctx.client.api.create_battle(
                guild_id=ctx.guild.id,
                is_nsfw=utils.channel_is_nsfw(ctx.channel),
                is_challenge=False,
            )
        except ApiError as err:
            await battles_cog._send_api_error(ctx, lines, myloc, err, ephemeral=True)
            return

        await battles_cog.start_battle(ctx, battle)


class BattleView(discord.ui.LayoutView):
    def __init__(self, bot: commands.Bot, lines: dict, battle, sides: list[dict], intro: str):
        super().__init__(timeout=None)

        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("battles/battle", lines)
        self.battle = battle
        self.sides = sides

        self.add_item(discord.ui.TextDisplay(intro))
        self.add_item(sides[0]["container"])
        self.add_item(sides[1]["container"])

        votes_a = int(getattr(battle, "votes_a", 0) or 0)
        votes_b = int(getattr(battle, "votes_b", 0) or 0)
        label_a = self.myloc["vote"].format(side="A")
        label_b = self.myloc["vote"].format(side="B")
        if votes_a > 0 or votes_b > 0:
            label_a = f"{label_a} ({votes_a})"
            label_b = f"{label_b} ({votes_b})"

        self.vote_a_button = BattleVoteButton(battle.id, 0, label_a)
        self.vote_b_button = BattleVoteButton(battle.id, 1, label_b)

        self.add_item(discord.ui.ActionRow(self.vote_a_button, self.vote_b_button))


class ChallengeView(discord.ui.View):
    def __init__(self, bot: commands.Bot, lines: dict, prompt: discord.Message | None, challenger: discord.User, challenged: discord.User, egg):
        super().__init__(timeout=3600)

        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("battles/challenge", lines)
        self.prompt = prompt
        self.challenger = challenger
        self.challenged = challenged
        self.egg = egg
        self.done = False
        self.accepting = False

        self.accept.label = self.myloc["accept"]
        self.decline.label = self.myloc["decline"]

    async def interaction_check(self, ctx: discord.Interaction):
        if ctx.user.id != self.challenged.id:
            await ctx.response.send_message(self.myloc["not_yours"], ephemeral=True)
            return False

        return True

    async def on_timeout(self):
        if self.done or self.accepting:
            return

        self.done = True
        if self.prompt is not None:
            try:
                await self.prompt.edit(content=self.myloc["expired"], view=None)
            except discord.HTTPException:
                pass

    @discord.ui.button(style=discord.ButtonStyle.primary)
    async def accept(self, ctx: discord.Interaction, button: discord.ui.Button):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        if self.done or self.accepting:
            await ctx.response.send_message(self.myloc["expired"], ephemeral=True)
            return

        await ctx.response.send_modal(
            ChallengeModal(self.bot, self.lines, self.prompt, self.challenger, self.challenged, self.egg, self)
        )

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def decline(self, ctx: discord.Interaction, button: discord.ui.Button):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        if self.done or self.accepting:
            await ctx.response.send_message(self.myloc["expired"], ephemeral=True)
            return

        self.done = True
        self.stop()

        await ctx.response.edit_message(content=self.myloc["declined"], view=None)


class ChallengeModal(discord.ui.Modal):
    def __init__(
        self,
        bot: commands.Bot,
        lines: dict,
        prompt: discord.Message | None,
        challenger: discord.User,
        challenged: discord.User,
        egg,
        challenge_view: ChallengeView,
    ):
        self.bot = bot
        self.myloc = bot.get_lines("battles/challenge", lines)
        self.prompt = prompt
        self.challenger = challenger
        self.challenged = challenged
        self.egg = egg
        self.challenge_view = challenge_view

        super().__init__(title=clip_modal(self.myloc["modal_title"], 45) or "Choose Egg")

        self.egg_id = discord.ui.TextInput(
            placeholder=clip_modal(self.myloc["modal_id_placeholder"], 100),
            required=False,
            max_length=10,
        )

        self.add_item(
            discord.ui.Label(
                text=clip_modal(self.myloc["modal_id"], 45) or "Egg ID",
                component=self.egg_id,
            )
        )

    async def on_submit(self, ctx: discord.Interaction):
        cog = self.bot.get_cog("Battles")
        if cog is None:
            return

        await cog.accept_challenge(
            ctx,
            self.prompt,
            self.challenger,
            self.challenged,
            self.egg,
            self.egg_id.value,
            self.challenge_view,
        )


class ChallengeStartModal(discord.ui.Modal):
    def __init__(self, bot: commands.Bot, lines: dict, target: discord.User):
        self.bot = bot
        self.myloc = bot.get_lines("battles/challenge", lines)
        self.target = target

        super().__init__(title=clip_modal(self.myloc["modal_title"], 45) or "Choose Egg")

        self.egg_id = discord.ui.TextInput(
            placeholder=clip_modal(self.myloc["modal_id_placeholder"], 100),
            required=False,
            max_length=10,
        )

        self.add_item(
            discord.ui.Label(
                text=clip_modal(self.myloc["modal_id"], 45) or "Egg ID",
                component=self.egg_id,
            )
        )

    async def on_submit(self, ctx: discord.Interaction):
        cog = self.bot.get_cog("Battles")
        if cog is None:
            return

        await cog.start_challenge_from_modal(ctx, self.target, self.egg_id.value)
