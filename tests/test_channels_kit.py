from services.premium_video.channels_kit import build_channels_kit, parse_series


def test_kit_uses_the_question_and_the_reason():
    plan = {
        "meta": {
            "platform": "wechat_channels",
            "comment_question": "你们公司开始用 AI 报销了吗？",
            "forward_reason": "转给那个天天对账的同事",
            "series": "周一清单",
        }
    }
    kit = build_channels_kit(plan)
    assert kit["first_comment"] == "你们公司开始用 AI 报销了吗？"
    assert len(kit["group_share_texts"]) == 3
    assert all("转给那个天天对账的同事" in item for item in kit["group_share_texts"])
    assert kit["series"]["name"] == "周一清单"


def test_other_platforms_get_an_empty_kit():
    kit = build_channels_kit({"meta": {"platform": "douyin"}})
    assert kit["group_share_texts"] == []


def test_bad_series_json_is_empty():
    assert parse_series("{") == {}
    assert parse_series('{"name":"周一清单"}')["name"] == "周一清单"


def test_set_account_series_keeps_only_the_four_keys():
    from services.premium_video.channels_kit import set_account_series

    class _Account:
        series_json = "{}"

    class _Session:
        def get(self, model, account_id):
            return _Account()

    saved = set_account_series(_Session(), "acc-1", {"name": "周一清单", "badge": "清单", "extra": "丢掉"})
    assert saved == {"name": "周一清单", "badge": "清单"}
    assert "opening" not in saved