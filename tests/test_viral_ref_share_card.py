from services.viral_ref.share_card import attach_share_card

_ON_SCREEN_LONG = "饭碗要变天了啊"
_COVER_SIX = _ON_SCREEN_LONG[:6]


def test_share_card_cuts_cover_text_at_six_characters():
    card = attach_share_card({
        "duration_sec": 45,
        "segments": [{"on_screen_text": _ON_SCREEN_LONG}],
    })["share_card"]
    assert card["cover_text"] == _COVER_SIX
    assert card["cover_text"] != _ON_SCREEN_LONG
    assert card["template"] == "list3"
    assert card["why"] == ""


def test_share_card_template_news_translate_over_60():
    card = attach_share_card({"duration_sec": 90, "segments": []})["share_card"]
    assert card["template"] == "news_translate"


def test_share_card_empty_cover_when_no_segments():
    card = attach_share_card({"duration_sec": 30, "segments": []})["share_card"]
    assert card["cover_text"] == ""
    assert card["template"] == "list3"


def test_share_card_does_not_clobber_existing_why():
    again = attach_share_card({"share_card": {"why": "已经写过"}, "duration_sec": 90, "segments": []})
    assert again["share_card"]["why"] == "已经写过"