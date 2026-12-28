import collections

import discord

import utils
from schema import Rating
from utils.api import ApiError


class LoopView(discord.ui.LayoutView):
    def __init__(self, user: discord.User, items: collections.deque, not_yours: str):
        super().__init__(timeout=900)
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

        def _clip(text: str | None, limit: int) -> str | None:
            if text is None or len(text) <= limit:
                return text
            return f"{text[: limit - 1]}…"

        super().__init__(title=_clip(myloc["title"], 45))

        self.field = discord.ui.Label(
            text=_clip(myloc[self.LABEL_KEY], 45),
            description=_clip(myloc[self.DESC_KEY], 100),
            component=discord.ui.Select(
                placeholder=_clip(myloc[self.PLACEHOLDER_KEY], 100),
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
                is_mod = await utils.is_global_mod(self.bot, ctx.user.id)
                is_guild_mgr = bool(
                    ctx.guild is not None
                    and isinstance(ctx.user, discord.Member)
                    and ctx.user.guild_permissions.manage_guild
                    and (self.egg.origin_id is not None and ctx.guild.id == self.egg.origin_id)
                )
                if not (is_mod or is_guild_mgr):
                    await ctx.followup.send(
                        self.myloc.get("cannot", "You don't have permission to manage this **Egg**."),
                        ephemeral=True,
                    )
                    return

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
        codes = sorted(self.bot.locales)
        selected_code = next(
            (c for c in codes if c == current),
            next((c for c in codes if utils.lang_base(c) == current), None),
        )
        if selected_code and selected_code in codes[25:]:
            codes = [selected_code] + [c for c in codes if c != selected_code]
        return [
            discord.SelectOption(
                label=self.bot.locales[code].get("language_name", code),
                value=code,
                default=(code == selected_code),
            )
            for code in codes[:25]
        ]

    def parse(self, raw: str):
        if raw not in self.bot.locales:
            raise ValueError(f"Unknown language: {raw}")
        return utils.lang_base(raw), self.bot.locales[raw].get("language_name", raw)
