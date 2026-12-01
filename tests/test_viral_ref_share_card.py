from services.viral_ref.share_card import attach_share_card


def test_share_card_template_news_translate_over_60():
    card = attach_share_card({"duration_sec": 90, "segments": []})["share_card"]
    assert card["template"] == "news_translate"


def test_share_card_empty_cover_when_no_segments():
    card = attach_share_card({"duration_sec": 30, "segments": []})["share_card"]
    assert card["cover_text"] == ""
    assert card["template"] == "list3"