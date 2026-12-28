from types import SimpleNamespace

import utils
import views
from cogs.eggs import build_edit_payload_diff
from schema import Egg, Rating, UploadedFile


def test_truncate():
    assert utils.truncate(None, 10) is None
    assert utils.truncate("hello", 10) == "hello"
    assert utils.truncate("hello world", 6) == "hello…"
    assert utils.truncate("hello", 1) == "…"
    assert utils.truncate("hello", 0) == ""


def test_extract_message_content_with_trailing_url():
    msg = SimpleNamespace(content="Check this out https://example.com/cat.png", attachments=[])
    raw_text, stripped_text, attachment, link = utils.extract_message_content(msg)
    assert raw_text == "Check this out https://example.com/cat.png"
    assert stripped_text == "Check this out"
    assert attachment is None
    assert link == "https://example.com/cat.png"


def test_format_eggify_quote_and_extract_content(monkeypatch):
    quoted = utils.format_eggify_quote("line one\nline two", "Alice *Dev*")
    assert quoted == "> line one\n> line two\n— Alice \\*Dev\\*"

    msg = SimpleNamespace(
        content="funny quote",
        attachments=[],
        author=SimpleNamespace(display_name="Bob", name="bob"),
    )
    text, file, link, err = utils.extract_eggify_content(msg)
    assert err is None and file is None and link is None
    assert text == "> funny quote\n— Bob"

    empty_msg = SimpleNamespace(content="   ", attachments=[], author=None)
    assert utils.extract_eggify_content(empty_msg) == (None, None, None, "no_content")

    monkeypatch.setattr(utils.attach.discord, "Attachment", SimpleNamespace)

    bad_att = SimpleNamespace(filename="a.txt", content_type="text/plain", size=10)
    bad_msg = SimpleNamespace(content="hi", attachments=[bad_att], author=None)
    assert utils.extract_eggify_content(bad_msg) == (None, None, None, "supported_only")

    big_att = SimpleNamespace(filename="big.png", content_type="image/png", size=utils.UPLOAD_LIMIT + 1)
    big_msg = SimpleNamespace(content="hi", attachments=[big_att], author=None)
    assert utils.extract_eggify_content(big_msg) == (None, None, None, "too_big")


def test_build_edit_payload_diff():
    existing = Egg(
        id=42,
        text="hello",
        attach_path="eggs/42.png",
        media_credit="artist",
        rating=Rating.SAFE,
        secret=False,
        lang="en",
        tags=["cat"],
    )
    unchanged = views.EggDraft(
        egg_id=42,
        existing=existing,
        text="hello",
        credit="artist",
        rating=Rating.SAFE,
        secret=False,
        lang="en",
        tags=["cat"],
    )
    assert build_edit_payload_diff(unchanged) is None

    changed = views.EggDraft(
        egg_id=42,
        existing=existing,
        text="updated",
        file=UploadedFile(filename="new.png", content_type="image/png", data=b"123"),
        credit=None,
        rating=Rating.QUESTIONABLE,
        secret=True,
        lang="it",
        tags=["dog", "cute"],
    )
    diff = build_edit_payload_diff(changed)
    assert diff is not None
    assert diff["text"] == "updated" and diff["has_text"] is True
    assert diff["media_credit"] is None and diff["has_media_credit"] is True
    assert diff["rating"] == Rating.QUESTIONABLE
    assert diff["secret"] is True
    assert diff["lang"] == "it"
    assert diff["tags"] == ["dog", "cute"] and diff["has_tags"] is True
    assert diff["file"].filename == "new.png"
