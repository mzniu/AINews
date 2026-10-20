from services.premium_video.plan import validate_plan


def test_card_number_must_appear_in_loaded_text():
    errors = validate_plan(
        {"profile_id": "p1", "lines": [{
            "id": "l1",
            "text": "没有数字",
            "on_camera": False,
            "source_article_id": "a1",
            "visual": {"type": "card", "text": "订单约500亿美元", "value": "500亿"},
        }]},
        loaded_article_text={"a1": "正文里没有这笔订单"},
        image_ids=set(),
        passed_profile_ids={"p1"},
    )
    assert any("500" in err for err in errors)


def test_on_camera_requires_passed_profile():
    errors = validate_plan(
        {"profile_id": "", "lines": [{
            "id": "l1",
            "text": "开场",
            "on_camera": True,
            "source_article_id": "a1",
            "visual": {"type": "avatar"},
        }]},
        loaded_article_text={"a1": "开场"},
        image_ids=set(),
        passed_profile_ids=set(),
    )
    assert errors


def test_unknown_image_and_local_path_are_rejected():
    errors = validate_plan(
        {"profile_id": "p1", "lines": [{
            "id": "l1",
            "text": "看这张图",
            "on_camera": False,
            "source_article_id": "a1",
            "visual": {"type": "image", "image_id": "missing", "local_path": "D:/secret.png"},
        }]},
        loaded_article_text={"a1": "看这张图"},
        image_ids={"img-1"},
        passed_profile_ids={"p1"},
    )
    assert any("图片" in err for err in errors)
    assert any("路径" in err for err in errors)


def test_excluded_source_is_rejected():
    errors = validate_plan(
        {"lines": [{
            "id": "l1",
            "text": "相关数字500",
            "on_camera": False,
            "source_article_id": "related",
            "visual": {"type": "card", "text": "500", "value": "500"},
        }]},
        loaded_article_text={"a1": "500"},
        image_ids=set(),
        passed_profile_ids=set(),
    )
    assert any("来源稿" in err for err in errors)
