import asyncio
from contextlib import asynccontextmanager

import discord
from cachetools import TTLCache
from discord.ext import commands

import utils
import views
from schema import Guild, UploadedFile
from utils.api import ApiError

EGG_EMOJI = "🥚"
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

    async def _count_valid_egg_reactors(self, message: discord.Message) -> int:
        author_id = getattr(message.author, "id", None)
        count = 0

        for reaction in getattr(message, "reactions", ()) or ():
            if str(reaction.emoji) != EGG_EMOJI:
                continue
            try:
                async for user in reaction.users(limit=None):
                    if not getattr(user, "bot", False) and user.id != author_id:
                        count += 1
            except discord.HTTPException:
                pass
            break

        return count

    async def _update_board_message_count(
        self,
        board_channel,
        board_message_id: int,
        source_channel_id: int,
        reaction_count: int,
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

        header_item = rebuilt.find_item(utils.EGGBOARD_HEADER_COMPONENT_ID)
        if not isinstance(header_item, discord.ui.TextDisplay):
            return

        new_header = utils.eggboard_header_text(reaction_count, source_channel_id)
        if header_item.content == new_header:
            return

        header_item.content = new_header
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
        locale = utils.pick_locale(self.bot.locales, guild_cfg.lang)
        lines = utils.resolve_tokens(
            locale["lines"],
            utils.token_resolvers(self.bot.locales, guild_cfg.lang),
        )

        container, sfile = await utils.get_egg_layout(
            self.bot,
            lines,
            egg,
            author,
            guild=guild_cfg,
            include_links=True,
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

        await self.bot.api.update_eggboard_entry(
            discord_guild.id,
            source_message_id,
            board_message_id=board_msg.id,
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
        if not payload.guild_id or str(payload.emoji) != EGG_EMOJI:
            return
        if await self._is_bot_reactor(payload):
            return

        guild_cfg = await self._get_guild_config(payload.guild_id)
        if not guild_cfg or not guild_cfg.eggboard_channel_id:
            return
        if payload.channel_id == guild_cfg.eggboard_channel_id:
            return

        async with self._message_lock(payload.guild_id, payload.message_id):
            guild_cfg = await self._get_guild_config(payload.guild_id)
            if not guild_cfg or not guild_cfg.eggboard_channel_id:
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
            valid_count = await self._count_valid_egg_reactors(message)

            if existing is not None:
                entry, existing_egg = existing
                if valid_count != entry.reaction_count:
                    entry = await self.bot.api.update_eggboard_entry(
                        payload.guild_id,
                        payload.message_id,
                        reaction_count=valid_count,
                    )
                    if entry.board_message_id is not None:
                        live_board = await self._resolve_channel(discord_guild, entry.board_channel_id)
                        await self._update_board_message_count(
                            live_board,
                            entry.board_message_id,
                            payload.channel_id,
                            valid_count,
                        )
                elif (
                    entry.board_message_id is None
                    and existing_egg is not None
                    and not existing_egg.pending_scan
                    and is_add
                    and valid_count >= guild_cfg.eggboard_threshold
                ):
                    live_board = await self._resolve_channel(discord_guild, entry.board_channel_id)
                    if live_board is not None:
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
                                existing_egg,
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

            if entry.board_message_id is not None:
                if entry.reaction_count != valid_count:
                    live_board = await self._resolve_channel(discord_guild, entry.board_channel_id)
                    await self._update_board_message_count(
                        live_board,
                        entry.board_message_id,
                        payload.channel_id,
                        valid_count,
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

            updated = await self.bot.api.update_eggboard_entry(
                guild_id,
                message_id,
                reaction_count=0,
            )
            if updated.board_message_id is not None:
                discord_guild = self.bot.get_guild(guild_id)
                if discord_guild is None:
                    return
                live_board = await self._resolve_channel(discord_guild, updated.board_channel_id)
                await self._update_board_message_count(
                    live_board,
                    updated.board_message_id,
                    channel_id,
                    0,
                )

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        await self._handle_reaction(payload, is_add=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        await self._handle_reaction(payload, is_add=False)

    @commands.Cog.listener()
    async def on_raw_reaction_clear_emoji(self, payload: discord.RawReactionClearEmojiEvent) -> None:
        if str(payload.emoji) != EGG_EMOJI:
            return
        await self._handle_reaction_clear(payload.guild_id, payload.channel_id, payload.message_id)

    @commands.Cog.listener()
    async def on_raw_reaction_clear(self, payload: discord.RawReactionClearEvent) -> None:
        await self._handle_reaction_clear(payload.guild_id, payload.channel_id, payload.message_id)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Eggboard(bot))
