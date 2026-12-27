import discord
from discord import app_commands as app
from discord.ext import commands, tasks

import utils
import views
from schema import Battle
from utils.api import ApiError


class Battles(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.finalize_battles.start()

    async def cog_unload(self):
        self.finalize_battles.cancel()

    async def _send_api_error(
        self,
        ctx: discord.Interaction,
        lines: dict,
        myloc: dict,
        err: ApiError,
        *,
        egg_id: int | None = None,
        ephemeral: bool = False,
    ):
        target_id = err.data.get("egg_id", egg_id)
        if err.code in ("same_egg", "no_egg", "empty_pool") and err.code in myloc:
            msg = myloc[err.code]
        elif err.code in ("not_found", "not_your_egg", "rating_not_allowed", "lang_not_allowed") and err.code in myloc:
            msg = myloc[err.code].format(egg_id=target_id)
        elif err.code == "filtered":
            msg = lines["eggs"]["send"]["filtered"].format(
                egg_id=target_id,
                guild=ctx.guild.name if ctx.guild else "",
            )
        elif err.code == "secret":
            msg = lines["eggs"]["send"]["secret"].format(egg_id=target_id)
        else:
            msg = err.message

        await ctx.followup.send(msg, ephemeral=ephemeral)

    async def start_battle(
        self,
        ctx: discord.Interaction,
        battle: Battle,
        *,
        user_a_id: int | None = None,
        user_b_id: int | None = None,
        channel_send: bool = False,
    ):
        lines, myloc = await self.bot.get_section(ctx, "battles/battle")
        can_override = await utils.can_override_user_privacy(self.bot, ctx)

        egg_a = battle.egg_a
        egg_b = battle.egg_b

        fighters = []
        supporter_ids: set[int] = set()
        if user_a_id and user_b_id:
            fighters.append(await utils.get_or_fetch_user(self.bot, user_a_id))
            fighters.append(await utils.get_or_fetch_user(self.bot, user_b_id))
            supporter_ids = await utils.get_supporter_ids(self.bot)

        def fighter_label(fighter, uid: int, is_public: bool) -> str:
            if fighter is None:
                return myloc["unknown_creator"].format(user_id=uid)

            reveal = is_public or can_override
            return utils.format_user_display(
                fighter,
                username=fighter.name if reveal else None,
                supporter=bool(reveal and uid in supporter_ids),
            )

        intro = (
            myloc["begin_random"].format(egg_a=egg_a.id, egg_b=egg_b.id)
            if not fighters
            else myloc["begin_challenge"].format(
                egg_a=egg_a.id,
                egg_b=egg_b.id,
                user_a=fighter_label(fighters[0], user_a_id, battle.user_a_public),
                user_b=fighter_label(fighters[1], user_b_id, battle.user_b_public),
            )
        )

        sides = await utils.build_battle_message(
            self.bot,
            lines,
            myloc,
            egg_a,
            egg_b,
            intro_len=len(intro),
            reveal_private=can_override,
        )
        files = [side["sfile"] for side in sides if side["sfile"]]

        battle_view = views.BattleView(self.bot, lines, battle, sides, intro)

        if channel_send and ctx.channel is not None:
            try:
                message = await ctx.channel.send(files=files, view=battle_view)
            except (discord.Forbidden, discord.HTTPException):
                try:
                    await self.bot.api.delete_battle(battle.id)
                except Exception:  # noqa: BLE001
                    pass
                return False
        else:
            try:
                message = await ctx.followup.send(files=files, view=battle_view)
            except (discord.Forbidden, discord.HTTPException):
                try:
                    await self.bot.api.delete_battle(battle.id)
                except Exception:  # noqa: BLE001
                    pass
                raise

        await self.bot.api.update_battle_message(
            battle.id,
            channel_id=ctx.channel.id,
            message_id=message.id,
        )
        return True

    @app.command(name="battle", description="battle_description")
    @app.rename(a="battle_a", b="battle_b", tag="battle_tag")
    @app.describe(a="battle_a_description", b="battle_b_description", tag="battle_tag_description")
    @app.allowed_installs(guilds=True, users=False)
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def battle(
        self,
        ctx: discord.Interaction,
        a: int | None = None,
        b: int | None = None,
        tag: str | None = None,
    ):
        if not await utils.ensure_not_ratelimited(ctx, "battle"):
            return

        await ctx.response.defer()

        lines, myloc = await self.bot.get_section(ctx, "battles/battle")

        try:
            battle = await self.bot.api.create_battle(
                guild_id=ctx.guild.id,
                is_nsfw=utils.channel_is_nsfw(ctx.channel),
                egg_a_id=a,
                egg_b_id=b,
                is_challenge=False,
                tag=tag,
            )
        except ApiError as err:
            await self._send_api_error(ctx, lines, myloc, err, egg_id=a if a is not None else b)
            return

        await self.start_battle(ctx, battle)

    @app.command(name="showdown", description="showdown_description")
    @app.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def showdown(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "read"):
            return

        await ctx.response.defer()
        lines, myloc = await self.bot.get_section(ctx, "battles/battle")

        battle = await self.bot.api.get_daily_showdown()
        if battle is None or battle.egg_a is None or battle.egg_b is None:
            await ctx.followup.send(myloc["no_egg"])
            return

        can_override = await utils.can_override_user_privacy(self.bot, ctx)
        intro = myloc["showdown_intro"].format(
            date=battle.showdown_date or "",
            egg_a=battle.egg_a.id,
            egg_b=battle.egg_b.id,
        )
        sides = await utils.build_battle_message(
            self.bot,
            lines,
            myloc,
            battle.egg_a,
            battle.egg_b,
            intro_len=len(intro),
            reveal_private=can_override,
        )
        files = [side["sfile"] for side in sides if side["sfile"]]
        battle_view = views.BattleView(self.bot, lines, battle, sides, intro)
        await ctx.followup.send(files=files, view=battle_view)

    async def send_challenge(self, ctx: discord.Interaction, against: discord.User, using: int | None = None):
        if not await utils.ensure_not_ratelimited(ctx, "battle"):
            return

        await ctx.response.defer(ephemeral=True, thinking=True)

        lines, myloc = await self.bot.get_section(ctx, "battles/challenge")

        if against.id == ctx.user.id:
            await ctx.followup.send(myloc["self"], ephemeral=True)
            return

        if against.bot:
            await ctx.followup.send(myloc["bot"], ephemeral=True)
            return

        if ctx.guild is not None and ctx.channel is not None:
            perms = ctx.channel.permissions_for(ctx.guild.me)
            if not (perms.view_channel and perms.send_messages and perms.embed_links and perms.attach_files):
                await ctx.followup.send(myloc["send_failed"], ephemeral=True)
                return

        try:
            egg_a = await self.bot.api.pick_fighter_egg(
                ctx.user.id,
                using,
                guild_id=ctx.guild.id,
                is_nsfw=utils.channel_is_nsfw(ctx.channel),
            )
        except ApiError as err:
            await self._send_api_error(ctx, lines, myloc, err, egg_id=using, ephemeral=True)
            return

        challenge_view = views.ChallengeView(self.bot, lines, None, ctx.user, against, egg_a)

        try:
            prompt = await ctx.channel.send(
                content=myloc["prompt"].format(challenged=against.mention, challenger=ctx.user.mention),
                view=challenge_view,
                allowed_mentions=discord.AllowedMentions(
                    everyone=False,
                    roles=False,
                    users=[against],
                    replied_user=False,
                ),
            )
        except (discord.Forbidden, discord.HTTPException):
            await ctx.followup.send(myloc["send_failed"], ephemeral=True)
            return

        challenge_view.prompt = prompt

        await ctx.followup.send(myloc["sent"], ephemeral=True)

    async def start_challenge_from_modal(
        self,
        ctx: discord.Interaction,
        against: discord.User,
        egg_id_text: str | None,
    ):
        raw = (egg_id_text or "").strip()
        chosen_id: int | None = None

        if raw:
            try:
                chosen_id = int(raw)
                if chosen_id <= 0:
                    raise ValueError
            except ValueError:
                _, myloc = await self.bot.get_section(ctx, "battles/challenge")
                await ctx.response.send_message(myloc["invalid_egg"].format(input=raw), ephemeral=True)
                return

        await self.send_challenge(ctx, against, chosen_id)

    @app.command(name="challenge", description="challenge_description")
    @app.rename(against="challenge_against", using="challenge_using")
    @app.describe(against="challenge_against_description", using="challenge_using_description")
    @app.allowed_installs(guilds=True, users=False)
    @app.allowed_contexts(guilds=True, dms=False, private_channels=False)
    async def challenge(self, ctx: discord.Interaction, against: discord.User, using: int | None = None):
        await self.send_challenge(ctx, against, using)

    async def accept_challenge(
        self,
        ctx: discord.Interaction,
        prompt: discord.Message | None,
        challenger: discord.User,
        challenged: discord.User,
        egg_a,
        egg_id_text: str | None,
        challenge_view: views.ChallengeView,
    ):
        if not await utils.ensure_not_ratelimited(ctx, "battle"):
            return

        await ctx.response.defer(ephemeral=True, thinking=True)

        lines, myloc = await self.bot.get_section(ctx, "battles/challenge")

        if challenge_view.done or challenge_view.accepting:
            await ctx.followup.send(myloc["expired"], ephemeral=True)
            return

        if ctx.guild is not None and ctx.channel is not None:
            perms = ctx.channel.permissions_for(ctx.guild.me)
            if not (perms.view_channel and perms.send_messages and perms.embed_links and perms.attach_files):
                await ctx.followup.send(myloc["send_failed"], ephemeral=True)
                return

        challenge_view.accepting = True
        try:
            raw = (egg_id_text or "").strip()
            chosen_id: int | None = None

            if raw:
                try:
                    chosen_id = int(raw)
                    if chosen_id <= 0:
                        raise ValueError
                except ValueError:
                    await ctx.followup.send(myloc["invalid_egg"].format(input=raw), ephemeral=True)
                    return

                if chosen_id == egg_a.id:
                    await ctx.followup.send(myloc["same_egg"], ephemeral=True)
                    return

            guild_id = ctx.guild.id if ctx.guild else None
            is_nsfw = utils.channel_is_nsfw(ctx.channel)

            try:
                egg_b = await self.bot.api.pick_fighter_egg(
                    challenged.id,
                    chosen_id,
                    guild_id=guild_id,
                    is_nsfw=is_nsfw,
                    exclude_ids=[egg_a.id],
                    target_vote_score=egg_a.vote_score if chosen_id is None else None,
                )
                battle = await self.bot.api.create_battle(
                    guild_id=guild_id,
                    is_nsfw=is_nsfw,
                    egg_a_id=egg_a.id,
                    egg_b_id=egg_b.id,
                    user_a_id=challenger.id,
                    user_b_id=challenged.id,
                    is_challenge=True,
                )
            except ApiError as err:
                await self._send_api_error(ctx, lines, myloc, err, egg_id=chosen_id, ephemeral=True)
                return

            sent = await self.start_battle(
                ctx,
                battle,
                user_a_id=challenger.id,
                user_b_id=challenged.id,
                channel_send=True,
            )
            if not sent:
                await ctx.followup.send(myloc["send_failed"], ephemeral=True)
                return

            challenge_view.done = True
            challenge_view.stop()

            accepted_text = myloc["accepted"].format(challenged.display_name)
            if prompt is not None:
                try:
                    await prompt.edit(content=accepted_text, view=None)
                except discord.HTTPException:
                    pass

            await ctx.followup.send(accepted_text, ephemeral=True)
        finally:
            if not challenge_view.done:
                challenge_view.accepting = False

    @tasks.loop(minutes=1)
    async def finalize_battles(self):
        try:
            await utils.finalize_due_battles(self.bot)
        except Exception as e:  # noqa: BLE001
            await utils.log_error(self.bot, f"Battle finalization failed: {e}")

    @finalize_battles.before_loop
    async def before_finalize_battles(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(Battles(bot))
