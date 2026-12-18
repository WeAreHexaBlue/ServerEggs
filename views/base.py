import collections
import re

import discord

import utils
from schema import Rating
from utils.api import ApiError


class LoopView(discord.ui.LayoutView):
    def __init__(self, user: discord.User, items: collections.deque, not_yours: str):
        super().__init__(timeout=None)
        self.user = user
        self.items = items
        self.total = len(items)
        self.index = 0
        self.not_yours = not_yours

    def reset_children(self) -> None:
        for child in list(self.children):
            self.remove_item(child)

    def pager_buttons(self) -> tuple[discord.ui.Button, discord.ui.Button]:
        disabled = len(self.items) <= 1

        prev = discord.ui.Button(label="◀️", style=discord.ButtonStyle.primary, disabled=disabled)
        prev.callback = self.prev_page

        next_btn = discord.ui.Button(label="▶️", style=discord.ButtonStyle.primary, disabled=disabled)
        next_btn.callback = self.next_page

        return prev, next_btn

    def position_label(self) -> str | None:
        return f"{self.index + 1} / {self.total}" if self.total > 1 else None

    async def interaction_check(self, ctx: discord.Interaction) -> bool:
        if ctx.user.id != self.user.id:
            await ctx.response.send_message(self.not_yours, ephemeral=True)
            return False

        return True

    async def turn(self, ctx: discord.Interaction, delta: int):
        self.items.rotate(delta)
        self.index = (self.index - delta) % self.total if self.total else 0
        await self.respond(ctx)

    async def prev_page(self, ctx: discord.Interaction):
        await self.turn(ctx, 1)

    async def next_page(self, ctx: discord.Interaction):
        await self.turn(ctx, -1)

    async def respond(self, ctx: discord.Interaction):
        raise NotImplementedError


class ExtraAttachmentButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"seggs:egg:extra:(?P<egg_id>\d+)",
):
    def __init__(
        self,
        egg_id: int,
        label: str = "Show Extra Attachment",
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.primary,
        file: str | None = None,
        link: str | None = None,
    ):
        self.egg_id = egg_id
        self.extrafile = file
        self.extralink = link
        super().__init__(
            discord.ui.Button(
                label=label,
                style=style,
                custom_id=f"seggs:egg:extra:{egg_id}",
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
            label=item.label or "Show Extra Attachment",
            style=item.style,
        )

    async def callback(self, ctx: discord.Interaction):
        if not await utils.ensure_not_ratelimited(ctx, "interact"):
            return

        await ctx.response.defer(ephemeral=True)

        media_filename = self.extrafile
        link = self.extralink

        if not media_filename and not link:
            try:
                egg = await ctx.client.api.get_egg(self.egg_id)
            except ApiError as err:
                await ctx.followup.send(err.message, ephemeral=True)
                return

            if egg.media_filename and utils.get_content_type(egg.media_filename) not in ("image", "video"):
                media_filename = egg.media_filename
            if egg.attach_link and utils.get_content_type(egg.attach_link) not in ("image", "video"):
                link = egg.attach_link

        if not media_filename and not link:
            await ctx.followup.send("No extra attachment found.", ephemeral=True)
            return

        await utils.send_extra(ctx, ctx.client, media_filename, link)


def action_button(label: str, style, callback) -> discord.ui.Button:
    button = discord.ui.Button(label=label, style=style)
    button.callback = callback
    return button


def text_view(content: str) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.TextDisplay(content))

    return view


class EggSelectModal(discord.ui.Modal):
    FIELD = ""
    LABEL_KEY = ""
    DESC_KEY = ""
    PLACEHOLDER_KEY = ""

    def __init__(self, bot, myloc: dict, egg, *, on_save=None, after_set=None):
        self.bot = bot
        self.myloc = myloc
        self.egg = egg
        self.on_save = on_save
        self.after_set = after_set

        super().__init__(title=myloc["title"])

        self.field = discord.ui.Label(
            text=myloc[self.LABEL_KEY],
            description=myloc[self.DESC_KEY],
            component=discord.ui.Select(
                placeholder=myloc[self.PLACEHOLDER_KEY],
                options=self.build_options(),
            ),
        )

        self.add_item(self.field)

    def build_options(self) -> list[discord.SelectOption]:
        raise NotImplementedError

    def parse(self, raw: str):
        raise NotImplementedError

    async def on_submit(self, ctx: discord.Interaction):
        await ctx.response.defer(ephemeral=True)

        try:
            value, display = self.parse(self.field.component.values[0])
        except (ValueError, KeyError, IndexError):
            await ctx.followup.send(self.myloc["invalid"], ephemeral=True)
            return

        try:
            if self.on_save is not None:
                await self.on_save(ctx, self.egg, value)
            else:
                updated = await self.bot.api.edit_egg(
                    self.egg.id,
                    actor_id=ctx.user.id,
                    can_manage=True,
                    bypass_channel_rating=True,
                    notify_log=False,
                    guild_id=ctx.guild.id if ctx.guild else None,
                    **{self.FIELD: value},
                )
                self.egg = updated
        except ApiError as err:
            await ctx.followup.send(err.message, ephemeral=True)
            return

        setattr(self.egg, self.FIELD, value)

        await ctx.followup.send(
            self.myloc["success"].format(egg_id=self.egg.id, value=display),
            ephemeral=True,
        )

        if self.after_set:
            await self.after_set(ctx, self.egg, value)


class RatingModal(EggSelectModal):
    FIELD = "rating"
    LABEL_KEY = "rating"
    DESC_KEY = "rating_desc"
    PLACEHOLDER_KEY = "rating_placeholder"

    def __init__(self, bot, myloc: dict, egg, *, on_save=None, after_set=None):
        self.names = {
            Rating.SAFE: myloc["safe"],
            Rating.QUESTIONABLE: myloc["questionable"],
            Rating.EXPLICIT: myloc["explicit"],
        }
        super().__init__(bot, myloc, egg, on_save=on_save, after_set=after_set)

    def build_options(self):
        current = utils.coerce_rating(self.egg.rating).value
        return [
            discord.SelectOption(label=self.names[rating], value=rating.value, default=(current == rating.value))
            for rating in (Rating.SAFE, Rating.QUESTIONABLE, Rating.EXPLICIT)
        ]

    def parse(self, raw: str):
        rating = Rating(raw)
        return rating, self.names[rating]


class LangModal(EggSelectModal):
    FIELD = "lang"
    LABEL_KEY = "lang"
    DESC_KEY = "lang_desc"
    PLACEHOLDER_KEY = "lang_placeholder"

    def __init__(self, bot, myloc: dict, egg, *, on_save=None, after_set=None):
        super().__init__(bot, myloc, egg, on_save=on_save, after_set=after_set)

    def build_options(self):
        current = self.egg.lang
        return [
            discord.SelectOption(
                label=data.get("language_name", code),
                value=code,
                default=(code == current),
            )
            for code, data in sorted(self.bot.locales.items())
        ][:25]

    def parse(self, raw: str):
        if raw not in self.bot.locales:
            raise ValueError(f"Unknown language: {raw}")
        return utils.lang_base(raw), self.bot.locales[raw].get("language_name", raw)
