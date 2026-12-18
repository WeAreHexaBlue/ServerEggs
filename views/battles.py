import re

import discord
from discord.ext import commands

import utils
from utils.api import ApiError

from .base import ExtraAttachmentButton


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

        label_a = f"{myloc['vote'].format(side='A')} ({updated.votes_a})"
        label_b = f"{myloc['vote'].format(side='B')} ({updated.votes_b})"

        parent_view = getattr(self, "view", None)
        if isinstance(parent_view, BattleView):
            parent_view.vote_a_button.item.label = label_a
            parent_view.vote_b_button.item.label = label_b
            await ctx.response.edit_message(view=parent_view)
            return

        if ctx.message is not None:
            try:
                rebuilt = discord.ui.LayoutView.from_message(ctx.message, timeout=None)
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


class BattleView(discord.ui.LayoutView):
    def __init__(self, bot: commands.Bot, lines: dict, battle, sides: list[dict], intro: str):
        super().__init__(timeout=None)

        self.bot = bot
        self.lines = lines
        self.myloc = bot.get_lines("battles/battle", lines)
        self.battle = battle
        self.sides = sides

        extras = []
        side_eggs = (battle.egg_a_id, battle.egg_b_id)
        for side_index, side_name in ((0, "A"), (1, "B")):
            side = self.sides[side_index]
            egg_id = side_eggs[side_index]

            if egg_id is not None and (side["vfile"] or side["vlink"]):
                extras.append(ExtraAttachmentButton(
                    egg_id,
                    self.myloc["show"].format(side=side_name),
                    style=discord.ButtonStyle.secondary,
                    file=side["vfile"],
                    link=side["vlink"],
                ))

        self.add_item(discord.ui.TextDisplay(intro))
        self.add_item(sides[0]["container"])
        self.add_item(sides[1]["container"])

        self.vote_a_button = BattleVoteButton(battle.id, 0, self.myloc["vote"].format(side="A"))
        self.vote_b_button = BattleVoteButton(battle.id, 1, self.myloc["vote"].format(side="B"))

        self.add_item(discord.ui.ActionRow(self.vote_a_button, self.vote_b_button))

        if extras:
            self.add_item(discord.ui.ActionRow(*extras))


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
        if self.done:
            return

        if self.prompt is not None:
            try:
                await self.prompt.edit(content=self.myloc["expired"], view=None)
            except discord.HTTPException:
                pass

    @discord.ui.button(style=discord.ButtonStyle.primary)
    async def accept(self, ctx: discord.Interaction, button: discord.ui.Button):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        if self.done:
            await ctx.response.send_message(self.myloc["expired"], ephemeral=True)
            return

        await ctx.response.send_modal(
            ChallengeModal(self.bot, self.lines, self.prompt, self.challenger, self.challenged, self.egg, self)
        )

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def decline(self, ctx: discord.Interaction, button: discord.ui.Button):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        if self.done:
            await ctx.response.send_message(self.myloc["expired"], ephemeral=True)
            return

        self.done = True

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

        super().__init__(title=self.myloc["modal_title"])

        self.egg_id = discord.ui.TextInput(
            label=self.myloc["modal_id"],
            placeholder=self.myloc["modal_id_placeholder"],
            required=False,
            max_length=10,
        )

        self.add_item(self.egg_id)

    async def on_submit(self, ctx: discord.Interaction):
        cog = self.bot.get_cog("Battles")

        await cog.accept_challenge(
            ctx,
            self.prompt,
            self.challenger,
            self.challenged,
            self.egg,
            self.egg_id.value,
            self.challenge_view,
        )
