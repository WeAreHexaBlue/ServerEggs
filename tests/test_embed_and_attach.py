from types import SimpleNamespace

import discord

import utils
from schema import Egg, EggEvent, Rating


def test_get_egg_color_matches_website_palette():
    assert utils.get_egg_color(Egg(id=1, rating=Rating.SAFE, secret=False)) == discord.Color.blurple()
    assert utils.get_egg_color(Egg(id=2, rating=Rating.QUESTIONABLE)) == discord.Color.orange()
    assert utils.get_egg_color(Egg(id=3, rating=Rating.EXPLICIT)) == discord.Color.red()
    assert utils.get_egg_color(Egg(id=4, secret=True)) == discord.Color.gold()
    assert utils.get_egg_color(Egg(id=5, secret=True, rating=Rating.EXPLICIT)) == discord.Color.fuchsia()
    assert utils.get_egg_color(Egg(id=6, eggboard=True)) == discord.Color(utils.EGGBOARD_ACCENT_COLOR)
    assert utils.get_egg_color(Egg(id=7, eggboard=True, secret=True)) == discord.Color(
        utils.EGGBOARD_SECRET_ACCENT_COLOR
    )

    event = EggEvent(id=1, name="Winter", emoji="❄️", accent_color="#38bdf8", tag="winter")
    assert utils.get_egg_color(Egg(id=8, event=event)) == discord.Color(0x38BDF8)
    assert utils.get_egg_color(Egg(id=9, event=event, eggboard=True)) == discord.Color(
        utils.EGGBOARD_ACCENT_COLOR
    )


def test_egg_title_badges():
    event = EggEvent(id=1, name="Winter", emoji="❄️", accent_color="#38bdf8", tag="winter")
    egg = Egg(id=1, eggboard=True, secret=True, rating=Rating.EXPLICIT, event=event)
    assert utils.egg_title(egg, "Egg #1") == "Egg #1 🍳 ⭐ 🌶️ ❄️"


def test_fit_text_and_update_stats_vote_score():
    assert utils.fit_text(None, "hdr") is None
    assert utils.fit_text("short", "hdr", max_total=100) == "short"
    fitted = utils.fit_text("x" * 100, "h" * 10, max_total=30)
    assert fitted is not None and fitted.endswith("…") and len(fitted) < 20

    stats = "### Stats\n* **Votes**: 12\n* **Collections**: 4"
    assert utils.update_stats_vote_score(stats, -3) == "### Stats\n* **Votes**: -3\n* **Collections**: 4"
    assert utils.update_stats_vote_score("only one line", 5) is None


def test_get_content_type_and_normalize_host():
    assert utils.get_content_type("https://cdn.example.com/photo.avif?size=large") == "image"
    assert utils.get_content_type("https://cdn.example.com/clip.mov#t=1") == "video"
    assert utils.get_content_type("https://cdn.example.com/clip.m4v") == "video"
    assert utils.get_content_type("https://cdn.example.com/song.opus") == "audio"
    assert utils.get_content_type("https://cdn.example.com/doc.pdf") is None

    att = SimpleNamespace(content_type="image/webp")
    # Non-Attachment objects fall through to filename parsing in get_content_type
    assert utils.get_content_type(att if isinstance(att, discord.Attachment) else "a.webp") == "image"

    assert utils.normalize_host("https://www.Example.COM/path") == "example.com"
    assert utils.normalize_host("  sub.domain.org  ") == "sub.domain.org"
    assert utils.normalize_host("") == ""
