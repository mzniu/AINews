from services.premium_video.channels_kit import next_hook_from_comments
from services.viral_ref.share_card import attach_share_card


def test_next_hook_uses_the_first_comment_only():
    text = next_hook_from_comments(["我们组已经在用自动报销了，后面还有很多字" * 3, "第二条"])
    assert text.startswith("下一条可以用这条评论开场：")
    assert len(text) <= len("下一条可以用这条评论开场：") + 40


def test_next_hook_is_empty_without_comments():
    assert next_hook_from_comments([]) == ""


def test_share_card_reads_the_opening_text_and_does_not_clobber():
    card = attach_share_card({
        "duration_sec": 45,
        "segments": [{"on_screen_text": "饭碗要变"}],
    })["share_card"]
    assert card["cover_text"] == "饭碗要变"
    assert card["template"] == "list3"
    assert card["why"] == ""

    again = attach_share_card({"share_card": {"why": "已经写过"}, "duration_sec": 90, "segments": []})
    assert again["share_card"]["why"] == "已经写过"