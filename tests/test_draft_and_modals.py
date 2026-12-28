import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

import main
import utils
import views
from cogs.eggstras import MAX_TOTAL_EMBED_CHARS, _embed_char_count, _trim_embed_to_budget
from schema import Egg, Rating, UploadedFile


def _make_bot():
    bot = main.ServerEggs()
    bot.locales, _ = utils.load_locales(str(utils.BASE_DIR / "lang"))
    return bot


def test_validate_draft_rules():
    bot = _make_bot()
    ce_loc = bot.resolved_lines("en")["eggs"]["create_edit"]

    assert views.validate_draft(bot, views.EggDraft(), ce_loc) == ce_loc["empty_create"]
    assert (
        views.validate_draft(
            bot,
            views.EggDraft(
                file=UploadedFile("a.png", "image/png", b"1"),
                link="https://example.com/a.png",
            ),
            ce_loc,
        )
        == ce_loc["toomanyattach"]
    )
    assert views.validate_draft(bot, views.EggDraft(text="ok", lang="xx-ZZ"), ce_loc) == ce_loc["bad_lang"]
    assert views.validate_draft(bot, views.EggDraft(text="ok", tags_raw="!!!"), ce_loc) is not None
    assert views.validate_draft(bot, views.EggDraft(text="ok", tags_raw="a b c d"), ce_loc) is not None
    assert views.validate_draft(bot, views.EggDraft(text="ok", lang="en"), ce_loc) is None


def test_superseded_draft_view_timeout_does_not_clear_file():
    async def run():
        bot = _make_bot()
        lines = bot.resolved_lines("en")
        upload = UploadedFile("img.png", "image/png", b"abc")
        draft = views.EggDraft(text="hello", file=upload)

        v1 = views.EggDraftView(bot, lines, draft)
        v2 = views.EggDraftView(bot, lines, draft)

        assert v1.is_finished()
        assert draft._active_view is v2

        await v1.on_timeout()
        assert draft.file is upload
        assert draft._active_view is v2

        await v2.on_timeout()
        assert draft.file is None
        assert draft._active_view is None

    asyncio.run(run())


def test_egg_select_modal_rejects_guild_manager_when_origin_id_is_none(monkeypatch):
    async def run():
        bot = _make_bot()
        bot.api = SimpleNamespace(edit_egg=AsyncMock())
        rating_loc = bot.resolved_lines("en")["rating"]
        egg = Egg(id=99, rating=Rating.SAFE, origin_id=None)

        modal = views.RatingModal(bot, rating_loc, egg)
        # Stub the Select component's selected values
        modal.field.component._values = [Rating.QUESTIONABLE.value]

        monkeypatch.setattr(utils, "is_global_mod", AsyncMock(return_value=False))

        member = SimpleNamespace(
            __class__=discord.Member,
            id=12345,
            guild_permissions=SimpleNamespace(manage_guild=True),
        )
        # Use a lightweight mock so isinstance(ctx.user, discord.Member) is True
        member = discord.Object(id=12345)
        monkeypatch.setattr(views.base.discord, "Member", type(member))
        member.guild_permissions = SimpleNamespace(manage_guild=True)

        ctx = SimpleNamespace(
            guild=SimpleNamespace(id=777),
            user=member,
            response=SimpleNamespace(defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )

        await modal.on_submit(ctx)
        bot.api.edit_egg.assert_not_awaited()
        ctx.followup.send.assert_awaited_once()

    asyncio.run(run())


def test_event_embed_char_budget_helpers():
    e = discord.Embed(title="T" * 100, description="D" * 200)
    e.set_author(name="Auth")
    e.set_footer(text="Foot")
    e.add_field(name="F1", value="V" * 1000)
    e.add_field(name="F2", value="V" * 1000)

    assert _embed_char_count(e) == 100 + 200 + 4 + 4 + 2 + 1000 + 2 + 1000
    assert _embed_char_count(e) < MAX_TOTAL_EMBED_CHARS

    trimmed = _trim_embed_to_budget(e, 1400)
    assert trimmed is not None
    assert len(trimmed.fields) == 1
    assert _embed_char_count(trimmed) <= 1400

    assert _trim_embed_to_budget(e, 50) is None


def test_layout_view_stop_preserves_components():
    async def run():
        view = discord.ui.LayoutView(timeout=None)
        view.add_item(discord.ui.ActionRow(discord.ui.Button(label="Vote", custom_id="seggs:test:1")))
        before = view.to_components()
        assert not view.is_finished()
        view.stop()
        assert view.is_finished()
        assert view.to_components() == before

    asyncio.run(run())
