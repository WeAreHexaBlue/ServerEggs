import main
import utils


def test_load_locales_en_has_no_unknown_token_warnings():
    locales, warnings = utils.load_locales(str(utils.BASE_DIR / "lang"))
    assert "en" in locales
    assert not any("Unknown " in w for w in warnings), warnings
    en = locales["en"]
    for key in (
        "auto_drop_interval_24h",
        "auto_drop_interval_12h",
        "auto_drop_interval_6h",
        "auto_drop_interval_3h",
        "create_file",
        "create_link",
        "edit_text",
    ):
        assert key in en
    assert "question" not in en["lines"]["eggs"]["delete"]["ready"]
    assert "question" not in en["lines"]["eggs"]["report"]["ready"]
    assert "continued" not in en["lines"]["eggs"]["eggify"]
    assert "text_required" not in en["lines"]["eggs"]["eggify"]
    assert "afterdel" not in en["lines"]["log"]


def test_plural_category_and_format_message():
    assert utils.plural_category("en", 1) == "one"
    assert utils.plural_category("en", 2) == "other"
    assert utils.plural_category("pl", 1) == "one"
    assert utils.plural_category("pl", 3) == "few"
    assert utils.plural_category("pl", 12) == "many"
    assert utils.plural_category("ru", 21) == "one"
    assert utils.plural_category("ru", 24) == "few"
    assert utils.plural_category("ru", 11) == "many"
    assert utils.plural_category("ja", 1) == "other"

    msg = [
        {
            "declarations": ["local c = count: plural"],
            "selectors": ["c"],
            "match": {"c=one": "{count} egg", "c=*": "{count} eggs"},
        }
    ]
    assert utils.format_message(msg, locale="en", count=1) == "1 egg"
    assert utils.format_message(msg, locale="en", count=5) == "5 eggs"


def test_resolve_localized_field():
    locs = {
        "it": {"name": "Caccia", "description": "Evento"},
        "en-GB": {"name": "British Hunt"},
    }
    assert utils.resolve_localized_field(locs, "it-IT", "name", "Fallback") == "Caccia"
    assert utils.resolve_localized_field(locs, "en_GB", "name", "Fallback") == "British Hunt"
    assert utils.resolve_localized_field(locs, "fr", "name", "Fallback") == "Fallback"


def test_resolved_lines_cache_and_invalidation():
    bot = main.ServerEggs()
    bot.locales, _ = utils.load_locales(str(utils.BASE_DIR / "lang"))

    first = bot.resolved_lines("en", "en-US")
    second = bot.resolved_lines("en", "en-US")
    assert first is second

    other_ui = bot.resolved_lines("en", "it")
    assert other_ui is not first

    bot.clear_resolved_lines_cache()
    after_clear = bot.resolved_lines("en", "en-US")
    assert after_clear is not first
