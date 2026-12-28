import utils


def test_normalize_tag_matches_website_contract():
    assert utils.normalize_tag(" #Meme_Lord ") == "meme-lord"
    assert utils.normalize_tag("Winter 2026!") == "winter-2026"
    assert utils.normalize_tag("---") is None
    assert utils.normalize_tag("") is None
    assert utils.normalize_tag(None) is None
    assert utils.normalize_tag("a" * 24) == "a" * 24
    assert utils.normalize_tag("a" * 25) is None


def test_parse_and_validate_tags():
    assert utils.parse_and_validate_tags(None) == ([], None)
    assert utils.parse_and_validate_tags("   ") == ([], None)
    assert utils.parse_and_validate_tags("#meme, Meme, art, wholesome") == (
        ["meme", "art", "wholesome"],
        None,
    )

    tags, err = utils.parse_and_validate_tags("a b c d")
    assert tags == []
    assert err is not None and str(utils.MAX_EGG_TAGS) in err

    tags, err = utils.parse_and_validate_tags("!!!")
    assert tags == []
    assert err is not None and "Invalid tag" in err
