import asyncio
import re
from contextlib import asynccontextmanager

import discord
from cachetools import TTLCache
from discord.ext import commands

import utils
import views
from schema import Egg, Guild, Rating, UploadedFile
from utils.api import ApiError

EGG_EMOJI = "🥚"
_CUSTOM_EMOJI_ID_RE = re.compile(r"^<a?:[A-Za-z0-9_]{2,32}:(\d+)>$")
EXPECTED_SKIP_CODES = frozenset(
    {
        "eggboard_disabled",
        "same_channel",
        "nsfw_to_sfw_board",
        "rating_not_allowed",
        "banned",
        "duplicate_secret",
        "empty_create",
    }
)


class Eggboard(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.guild_cache: TTLCache[int, Guild | None] = TTLCache(10000, ttl=30)
        self._locks: dict[tuple[int, int], tuple[asyncio.Lock, int]] = {}

    def invalidate_guild(self, guild_id: int) -> None:
        self.guild_cache.pop(guild_id, None)

    @asynccontextmanager
    async def _message_lock(self, guild_id: int, message_id: int):
        key = (guild_id, message_id)
        lock, waiters = self._locks.get(key, (asyncio.Lock(), 0))
        self._locks[key] = (lock, waiters + 1)
        try:
            async with lock:
                yield
        finally:
            cur_lock, cur_waiters = self._locks.get(key, (lock, 1))
            if cur_waiters <= 1 and not cur_lock.locked():
                self._locks.pop(key, None)
            else:
                self._locks[key] = (cur_lock, max(0, cur_waiters - 1))

    async def _get_guild_config(self, guild_id: int) -> Guild | None:
        if guild_id in self.guild_cache:
            return self.guild_cache[guild_id]

        cfg = await self.bot.api.get_guild(guild_id)
        self.guild_cache[guild_id] = cfg
        return cfg

    async def _resolve_channel(self, discord_guild: discord.Guild, channel_id: int):
        channel = discord_guild.get_channel_or_thread(channel_id)
        if channel is not None:
            return channel

        try:
            return await discord_guild.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None

    @staticmethod
    def _target_emoji(guild_cfg: Guild | None) -> str:
        if guild_cfg and guild_cfg.effective_eggboard_emoji:
            return guild_cfg.effective_eggboard_emoji
        return EGG_EMOJI

    @staticmethod
    def _emoji_matches(reaction_emoji, target_emoji: str) -> bool:
        custom_match = _CUSTOM_EMOJI_ID_RE.match(target_emoji)
        if custom_match:
            return getattr(reaction_emoji, "id", None) == int(custom_match.group(1))
        return str(reaction_emoji) == target_emoji

    async def _count_valid_egg_reactors(self, message: discord.Message, target_emoji: str = EGG_EMOJI) -> int | None:
        author_id = getattr(message.author, "id", None)
        count = 0

        for reaction in getattr(message, "reactions", ()) or ():
            if not self._emoji_matches(reaction.emoji, target_emoji):
                continue
            try:
                async for user in reaction.users(limit=None):
                    if not getattr(user, "bot", False) and user.id != author_id:
                        count += 1
            except discord.HTTPException:
                return None
            break

        return count

    def _guild_lines(self, lang_code: str) -> dict:
        locale = utils.pick_locale(self.bot.locales, lang_code)
        return utils.resolve_tokens(
            locale["lines"],
            utils.token_resolvers(self.bot.locales, lang_code),
        )

    async def _update_board_message_count(
        self,
        board_channel,
        board_message_id: int,
        source_channel_id: int,
        reaction_count: int,
        *,
        guild_cfg: Guild | None = None,
        promoted_egg: Egg | None = None,
    ) -> None:
        if board_channel is None:
            return

        try:
            board_msg = await board_channel.fetch_message(board_message_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return

        try:
            rebuilt = discord.ui.LayoutView.from_message(board_msg, timeout=None)
            views.restore_media_gallery_attachments(rebuilt, board_msg)
        except discord.DiscordException:
            return

        changed = False
        header_item = rebuilt.find_item(utils.EGGBOARD_HEADER_COMPONENT_ID)
        target_emoji = self._target_emoji(guild_cfg)
        if isinstance(header_item, discord.ui.TextDisplay):
            new_header = utils.eggboard_header_text(reaction_count, source_channel_id, target_emoji)
            if header_item.content != new_header:
                header_item.content = new_header
                changed = True

        if promoted_egg is not None:
            container = next(
                (c for c in rebuilt.children if isinstance(c, discord.ui.Container)),
                None,
            )
            if container is not None:
                target_color = utils.get_egg_color(promoted_egg)
                if container.accent_color != target_color:
                    container.accent_color = target_color
                    changed = True

                lines = self._guild_lines(guild_cfg.lang if guild_cfg else "en")
                send_loc = self.bot.get_lines("eggs/send", lines)
                base_title = send_loc["eggn"].format(egg_id=promoted_egg.id)
                for item in container.walk_children():
                    if isinstance(item, discord.ui.TextDisplay):
                        updated_title = utils.update_card_title_for_egg(
                            item.content,
                            promoted_egg,
                            base_title,
                        )
                        if updated_title is not None:
                            item.content = updated_title
                            changed = True
                            break

        if not changed:
            return

        try:
            await board_msg.edit(view=rebuilt)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass

    async def _post_board_card(
        self,
        guild_cfg: Guild,
        discord_guild: discord.Guild,
        board_channel,
        source_channel_id: int,
        source_message_id: int,
        author,
        egg,
        reaction_count: int,
    ) -> None:
        lines = self._guild_lines(guild_cfg.lang)
        target_emoji = self._target_emoji(guild_cfg)
        header_len = len(utils.eggboard_header_text(reaction_count, source_channel_id, target_emoji))

        container, sfile = await utils.get_egg_layout(
            self.bot,
            lines,
            egg,
            author,
            guild=guild_cfg,
            include_links=True,
            max_total=utils.CV2_TEXT_LIMIT - header_len - 30,
        )
        jump_url = f"https://discord.com/channels/{discord_guild.id}/{source_channel_id}/{source_message_id}"
        board_view = views.EggboardView(
            self.bot,
            lines,
            egg,
            container,
            source_channel_id=source_channel_id,
            reaction_count=reaction_count,
            jump_url=jump_url,
            emoji=target_emoji,
        )

        send_kwargs: dict = {"view": board_view}
        if sfile is not None:
            send_kwargs["file"] = sfile

        try:
            board_msg = await board_channel.send(**send_kwargs)
        except (discord.Forbidden, discord.HTTPException) as err:
            await utils.log_error(
                self.bot,
                f"Failed to send Eggboard message in guild {discord_guild.id}: {err}",
            )
            return

        try:
            await self.bot.api.update_eggboard_entry(
                discord_guild.id,
                source_message_id,
                board_message_id=board_msg.id,
            )
        except ApiError as err:
            await utils.log_error(
                self.bot,
                f"Failed to record Eggboard message ID in guild {discord_guild.id}: {err.code}: {err.message}",
            )

    async def _is_bot_reactor(self, payload: discord.RawReactionActionEvent) -> bool:
        if self.bot.user is not None and payload.user_id == self.bot.user.id:
            return True
        if payload.member is not None:
            return bool(payload.member.bot)
        cached_user = self.bot.get_user(payload.user_id)
        if cached_user is not None:
            return bool(cached_user.bot)
        return False

    async def _handle_reaction(self, payload: discord.RawReactionActionEvent, *, is_add: bool) -> None:
        if not payload.guild_id:
            return
        guild_cfg = await self._get_guild_config(payload.guild_id)
        if not guild_cfg or not guild_cfg.eggboard_channel_id:
            return
        target_emoji = self._target_emoji(guild_cfg)
        if not self._emoji_matches(payload.emoji, target_emoji):
            return
        if await self._is_bot_reactor(payload):
            return
        if payload.channel_id == guild_cfg.eggboard_channel_id:
            return

        async with self._message_lock(payload.guild_id, payload.message_id):
            guild_cfg = await self._get_guild_config(payload.guild_id)
            if not guild_cfg or not guild_cfg.eggboard_channel_id:
                return
            target_emoji = self._target_emoji(guild_cfg)
            if not self._emoji_matches(payload.emoji, target_emoji):
                return
            if payload.channel_id == guild_cfg.eggboard_channel_id:
                return

            discord_guild = self.bot.get_guild(payload.guild_id)
            if discord_guild is None:
                return

            source_channel = await self._resolve_channel(discord_guild, payload.channel_id)
            if source_channel is None:
                return

            src_perms = source_channel.permissions_for(discord_guild.me)
            if not (src_perms.view_channel and src_perms.read_message_history):
                return

            try:
                message = await source_channel.fetch_message(payload.message_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return

            if message.author.bot or message.webhook_id is not None:
                return
            if payload.user_id == message.author.id:
                return

            existing = await self.bot.api.get_eggboard_entry(payload.guild_id, payload.message_id)
            valid_count = await self._count_valid_egg_reactors(message, target_emoji)
            if valid_count is None:
                return

            if existing is not None:
                entry, existing_egg = existing
                board_egg = existing_egg
                needs_secret_promotion = bool(
                    is_add
                    and guild_cfg.eggboard_secret_enabled
                    and existing_egg is not None
                    and not existing_egg.secret
                    and existing_egg.eggboard
                    and valid_count >= guild_cfg.eggboard_threshold * 2
                )
                if valid_count != entry.reaction_count or needs_secret_promotion:
                    try:
                        entry, updated_egg, promoted_secret = await self.bot.api.update_eggboard_entry(
                            payload.guild_id,
                            payload.message_id,
                            reaction_count=valid_count,
                        )
                    except ApiError as err:
                        await utils.log_error(
                            self.bot,
                            f"Failed to update Eggboard entry in guild {payload.guild_id}: {err.code}: {err.message}",
                        )
                        return
                    if updated_egg is not None:
                        board_egg = updated_egg
                    if entry.board_message_id is not None and entry.board_message_id > 0:
                        live_board = await self._resolve_channel(discord_guild, entry.board_channel_id)
                        await self._update_board_message_count(
                            live_board,
                            entry.board_message_id,
                            payload.channel_id,
                            valid_count,
                            guild_cfg=guild_cfg,
                            promoted_egg=updated_egg if promoted_secret else None,
                        )

                if (
                    entry.board_message_id is None
                    and board_egg is not None
                    and not board_egg.pending_scan
                    and is_add
                    and valid_count >= guild_cfg.eggboard_threshold
                ):
                    live_board = await self._resolve_channel(discord_guild, entry.board_channel_id)
                    if live_board is not None:
                        board_is_nsfw = utils.channel_is_nsfw(live_board)
                        if (utils.channel_is_nsfw(source_channel) and not board_is_nsfw) or (
                            board_egg.rating == Rating.EXPLICIT and not board_is_nsfw
                        ):
                            return
                        board_perms = live_board.permissions_for(discord_guild.me)
                        if (
                            board_perms.view_channel
                            and board_perms.send_messages
                            and board_perms.embed_links
                            and board_perms.attach_files
                        ):
                            await self._post_board_card(
                                guild_cfg,
                                discord_guild,
                                live_board,
                                payload.channel_id,
                                payload.message_id,
                                message.author,
                                board_egg,
                                valid_count,
                            )
                return

            if not is_add or valid_count < guild_cfg.eggboard_threshold:
                return

            board_channel = await self._resolve_channel(discord_guild, guild_cfg.eggboard_channel_id)
            if board_channel is None:
                return

            board_perms = board_channel.permissions_for(discord_guild.me)
            if not (
                board_perms.view_channel
                and board_perms.send_messages
                and board_perms.embed_links
                and board_perms.attach_files
            ):
                return

            source_is_nsfw = utils.channel_is_nsfw(source_channel)
            board_is_nsfw = utils.channel_is_nsfw(board_channel)
            if source_is_nsfw and not board_is_nsfw:
                return

            raw_text, stripped_text, attachment, link = utils.extract_message_content(message)
            if raw_text is None and attachment is None and link is None:
                return

            file_upload: UploadedFile | None = None
            if attachment is not None:
                try:
                    raw_bytes = await attachment.read()
                except discord.HTTPException:
                    raw_bytes = None

                if raw_bytes is not None and len(raw_bytes) <= utils.UPLOAD_LIMIT:
                    file_upload = UploadedFile(
                        filename=attachment.filename or "upload.bin",
                        content_type=attachment.content_type,
                        data=raw_bytes,
                    )
                else:
                    if raw_text is None:
                        return
                    stripped_text = raw_text

            try:
                _created, entry, egg = await self.bot.api.record_eggboard_message(
                    payload.guild_id,
                    source_channel_id=payload.channel_id,
                    parent_channel_id=getattr(source_channel, "parent_id", None),
                    source_message_id=payload.message_id,
                    board_channel_id=board_channel.id,
                    source_is_nsfw=source_is_nsfw,
                    board_is_nsfw=board_is_nsfw,
                    creator_id=message.author.id,
                    reaction_count=valid_count,
                    raw_text=raw_text,
                    stripped_text=stripped_text,
                    file=file_upload,
                    link=link,
                )
            except ApiError as err:
                if err.code not in EXPECTED_SKIP_CODES:
                    await utils.log_error(
                        self.bot,
                        f"Eggboard failed for guild {payload.guild_id} msg {payload.message_id}: {err.code}: {err.message}",
                    )
                return

            if egg is None or egg.pending_scan:
                return

            if entry.board_message_id is not None and entry.board_message_id > 0:
                if entry.reaction_count != valid_count or egg.secret:
                    live_board = await self._resolve_channel(discord_guild, entry.board_channel_id)
                    await self._update_board_message_count(
                        live_board,
                        entry.board_message_id,
                        payload.channel_id,
                        valid_count,
                        guild_cfg=guild_cfg,
                        promoted_egg=egg if egg.secret else None,
                    )
                return

            await self._post_board_card(
                guild_cfg,
                discord_guild,
                board_channel,
                payload.channel_id,
                payload.message_id,
                message.author,
                egg,
                valid_count,
            )

    async def _handle_reaction_clear(self, guild_id: int | None, channel_id: int, message_id: int) -> None:
        if not guild_id:
            return

        guild_cfg = await self._get_guild_config(guild_id)
        if not guild_cfg or not guild_cfg.eggboard_channel_id:
            return
        if channel_id == guild_cfg.eggboard_channel_id:
            return

        async with self._message_lock(guild_id, message_id):
            existing = await self.bot.api.get_eggboard_entry(guild_id, message_id)
            if existing is None:
                return
            entry, _ = existing
            if entry.reaction_count == 0:
                return

            try:
                updated, _, _ = await self.bot.api.update_eggboard_entry(
                    guild_id,
                    message_id,
                    reaction_count=0,
                )
            except ApiError as err:
                await utils.log_error(
                    self.bot,
                    f"Failed to clear Eggboard reaction count in guild {guild_id}: {err.code}: {err.message}",
                )
                return
            if updated.board_message_id is not None and updated.board_message_id > 0:
                discord_guild = self.bot.get_guild(guild_id)
                if discord_guild is None:
                    return
                live_board = await self._resolve_channel(discord_guild, updated.board_channel_id)
                await self._update_board_message_count(
                    live_board,
                    updated.board_message_id,
                    channel_id,
                    0,
                    guild_cfg=guild_cfg,
                )

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        await self._handle_reaction(payload, is_add=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        await self._handle_reaction(payload, is_add=False)

    @commands.Cog.listener()
    async def on_raw_reaction_clear_emoji(self, payload: discord.RawReactionClearEmojiEvent) -> None:
        if not payload.guild_id:
            return
        guild_cfg = await self._get_guild_config(payload.guild_id)
        if not guild_cfg or not self._emoji_matches(payload.emoji, self._target_emoji(guild_cfg)):
            return
        await self._handle_reaction_clear(payload.guild_id, payload.channel_id, payload.message_id)

    @commands.Cog.listener()
    async def on_raw_reaction_clear(self, payload: discord.RawReactionClearEvent) -> None:
        await self._handle_reaction_clear(payload.guild_id, payload.channel_id, payload.message_id)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Eggboard(bot))
