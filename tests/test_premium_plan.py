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


def test_voice_only_profile_can_narrate_off_camera():
    errors = validate_plan(
        {"profile_id": "voice", "lines": [{
            "id": "l1",
            "text": "开场白",
            "on_camera": False,
            "source_article_id": "a1",
            "visual": {"type": "card", "text": "开场白", "value": ""},
        }]},
        loaded_article_text={"a1": "开场白"},
        image_ids=set(),
        passed_profile_ids=set(),
        voice_only_profile_ids={"voice"},
    )
    assert errors == []


def test_voice_only_profile_cannot_go_on_camera():
    errors = validate_plan(
        {"profile_id": "voice", "lines": [{
            "id": "l1",
            "text": "开场",
            "on_camera": True,
            "source_article_id": "a1",
            "visual": {"type": "avatar"},
        }]},
        loaded_article_text={"a1": "开场"},
        image_ids=set(),
        passed_profile_ids=set(),
        voice_only_profile_ids={"voice"},
    )
    assert any("只有配音" in err for err in errors)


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


def test_digital_human_bgm_asset_must_be_a_bundled_or_data_music_id():
    plan = {
        "production_mode": "digital_human_news",
        "bgm": {"asset": "C:/Users/aindy/private.mp3"},
        "lines": [{
            "id": "l1",
            "text": "开场",
            "on_camera": False,
            "source_article_id": "a1",
            "chapter": "opening",
            "kind": "fact",
            "visual": {"type": "card", "text": "新方案"},
        }],
    }
    errors = validate_plan(
        plan,
        loaded_article_text={"a1": "开场"},
        image_ids=set(),
        passed_profile_ids=set(),
    )
    assert any("配乐" in err and "资源" in err for err in errors)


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


def test_digital_human_mode_requires_script_provenance_and_known_evidence():
    errors = validate_plan(
        {
            "production_mode": "digital_human_news",
            "lines": [{
                "id": "l1",
                "text": "这家公司公布了新方案",
                "on_camera": False,
                "source_article_id": "a1",
                "chapter": "evidence",
                "kind": "fact",
                "source_quote": "新方案将在明年推出",
                "evidence_asset_id": "missing-image",
                "visual": {"type": "card", "text": "新方案将在明年推出", "value": ""},
            }],
        },
        loaded_article_text={"a1": "公司公布了新方案"},
        image_ids={"image-1"},
        passed_profile_ids=set(),
    )
    assert any("来源原文" in err for err in errors)
    assert any("证据素材" in err for err in errors)


def test_legacy_plan_without_production_mode_remains_valid():
    errors = validate_plan(
        {"lines": [{
            "id": "l1",
            "text": "开场白",
            "on_camera": False,
            "source_article_id": "a1",
            "visual": {"type": "card", "text": "开场白", "value": ""},
        }]},
        loaded_article_text={"a1": "开场白"},
        image_ids=set(),
        passed_profile_ids=set(),
    )
    assert errors == []


def test_digital_human_evidence_crop_must_stay_inside_the_frame():
    errors = validate_plan(
        {
            "production_mode": "digital_human_news",
            "lines": [{
                "id": "l1",
                "text": "开场",
                "on_camera": False,
                "source_article_id": "a1",
                "chapter": "opening",
                "kind": "fact",
                "visual": {"type": "image", "image_id": "img1", "crop": {"x": 0.8, "y": 0, "width": 0.4, "height": 1}},
            }],
        },
        loaded_article_text={"a1": "开场"},
        image_ids={"img1"},
        passed_profile_ids=set(),
    )
    assert any("裁切" in err for err in errors)


def _valid_digital_news_plan():
    chapters = (
        ("opening", "fact", {"type": "card", "text": "新方案发布"}),
        ("fact", "fact", {"type": "card", "text": "公司公布方案"}),
        ("evidence", "fact", {"type": "image", "image_id": "img1"}),
        ("evidence", "fact", {"type": "image", "image_id": "img2"}),
        ("interpretation", "interpretation", {"type": "card", "text": "影响仍待观察"}),
        ("impact", "interpretation", {"type": "card", "text": "影响仍待观察"}),
        ("ending", "interpretation", {"type": "card", "text": "后续持续关注"}),
    )
    lines = []
    for index, (chapter, kind, visual) in enumerate(chapters):
        line = {
            "id": f"line-{index}",
            "text": "公司公布新方案",
            "on_camera": True,
            "source_article_id": "article-1",
            "chapter": chapter,
            "kind": kind,
            "visual": visual,
        }
        if chapter == "evidence":
            line["evidence_asset_id"] = visual["image_id"]
        lines.append(line)
    return {"production_mode": "digital_human_news", "profile_id": "host-1", "lines": lines}


def test_digital_human_on_camera_can_overlay_an_evidence_image():
    errors = validate_plan(
        _valid_digital_news_plan(),
        loaded_article_text={"article-1": "公司公布新方案"},
        image_ids={"img1", "img2"},
        passed_profile_ids={"host-1"},
    )

    assert errors == []


def test_agent_plan_acceptance_persists_the_same_music_as_manual_save(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from services.premium_video import turns
    from services.premium_video.bgm import choose_digital_news_bgm

    monkeypatch.setattr(turns, "_profile_sets", lambda _session: ({"host-1"}, set()))
    job = SimpleNamespace(
        id="agent-music", entry_article_id="article-1", stage="plan",
        plan_json='{"production_mode": "digital_human_news"}', timeline_json="{}",
    )
    pack = {
        "articles": [{"id": "article-1", "loaded": True, "text": "公司公布新方案"}],
        "images": [{"id": "img1"}, {"id": "img2"}],
    }
    draft = _valid_digital_news_plan()
    draft["title"] = "公司发布新产品"
    draft_file = tmp_path / "drafts" / "plan.json"
    draft_file.parent.mkdir()
    draft_file.write_text(json.dumps(draft), encoding="utf-8")
    _, shown, _ = turns._accept_plan(None, job, tmp_path, pack)
    saved = json.loads(job.plan_json)
    assert shown == saved
    assert saved["bgm"] == choose_digital_news_bgm(job, draft, pack)
    assert saved["bgm"]["asset"] and saved["bgm"]["profile"] == "news_energetic"

    draft["bgm"] = {"mode": "fixed", "asset": "static/music/REVENGE.mp3"}
    draft_file.write_text(json.dumps(draft), encoding="utf-8")
    turns._accept_plan(None, job, tmp_path, pack)
    draft.pop("bgm")
    draft["title"] = "季度财报公布"
    draft_file.write_text(json.dumps(draft), encoding="utf-8")
    turns._accept_plan(None, job, tmp_path, pack)
    assert json.loads(job.plan_json)["bgm"]["asset"] == "static/music/REVENGE.mp3"


def test_digital_human_plan_requires_a_presenter_to_appear():
    plan = _valid_digital_news_plan()
    for line in plan["lines"]:
        line["on_camera"] = False

    errors = validate_plan(
        plan,
        loaded_article_text={"article-1": "公司公布新方案"},
        image_ids={"img1", "img2"},
        passed_profile_ids=set(),
    )

    assert any("试听已通过" in error for error in errors)


def test_digital_human_title_requires_three_lines_when_supplied():
    plan = _valid_digital_news_plan()
    plan["title_lines"] = ["第一行", "第二行"]

    errors = validate_plan(
        plan,
        loaded_article_text={"article-1": "公司公布新方案"},
        image_ids={"img1", "img2"},
        passed_profile_ids={"host-1"},
    )

    assert any("正好有三行" in error for error in errors)


def test_digital_human_evidence_id_must_match_the_displayed_image():
    plan = _valid_digital_news_plan()
    plan["lines"][2]["visual"]["image_id"] = "img2"

    errors = validate_plan(
        plan,
        loaded_article_text={"article-1": "公司公布新方案"},
        image_ids={"img1", "img2"},
        passed_profile_ids={"host-1"},
    )

    assert any("证据素材" in err and "配图" in err for err in errors)
