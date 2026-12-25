from services.premium_video.plan import validate_plan


def test_narration_with_static_url_segment_is_allowed():
    errors = validate_plan(
        {
            "profile_id": "",
            "lines": [
                {
                    "id": "l1",
                    "text": "接口在/static/api下",
                    "on_camera": False,
                    "source_article_id": "a1",
                    "visual": {"type": "image", "image_id": "img1", "reason": "配图说明"},
                }
            ],
        },
        loaded_article_text={"a1": "接口在/static/api下"},
        image_ids={"img1"},
        passed_profile_ids=set(),
    )
    assert not any("本机路径" in err for err in errors)


def test_template_id_with_drive_letter_is_rejected():
    errors = validate_plan(
        {
            "template_id": "D:\\videos\\x",
            "profile_id": "",
            "lines": [
                {
                    "id": "l1",
                    "text": "一句",
                    "on_camera": False,
                    "source_article_id": "a1",
                    "visual": {"type": "card", "text": "一句", "value": ""},
                }
            ],
        },
        loaded_article_text={"a1": "一句"},
        image_ids=set(),
        passed_profile_ids=set(),
    )
    assert any("本机路径" in err for err in errors)
