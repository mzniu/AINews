import json

from tests.media_agent_fakes import make_article, memory_session


def _work(session, article):
    from services.media_agent.works import open_for_article

    work, _created = open_for_article(session, article.id)
    return work


def test_fact_gate_names_the_field_and_edit_does_not_clear_on_invalid():
    from services.media_agent.drafts import mark_edited, refresh_fact_gate

    session = memory_session()
    article = make_article(
        session,
        content_text="增长两成",
        video_draft_json=json.dumps({"main_line1": "增长 10 倍", "summary": "口播"}, ensure_ascii=False),
    )
    work = _work(session, article)
    gate = refresh_fact_gate(session, work)
    assert gate["passed"] is False
    assert any(item["field"] == "main_line1" for item in gate["violations"])
    mark_edited(session, work, "summary")
    assert "summary" in json.loads(work.edited_fields_json)


def test_switch_playbook_keeps_checked_fields():
    from services.media_agent.drafts import mark_edited, switch_playbook

    session = memory_session()
    article = make_article(
        session,
        video_draft_json=json.dumps({"main_line1": "手改标题", "summary": "旧口播"}, ensure_ascii=False),
    )
    work = _work(session, article)
    mark_edited(session, work, "main_line1")
    note = switch_playbook(
        session,
        work,
        {"main_line1": "新标题", "summary": "新口播"},
        keep_fields=["main_line1"],
        playbook_version_id="pb1",
    )
    saved = json.loads(article.video_draft_json)
    assert saved["main_line1"] == "手改标题"
    assert saved["summary"] == "新口播"
    assert "main_line1" in json.loads(work.edited_fields_json)
    assert "summary" not in json.loads(work.edited_fields_json)
    assert "主标题第一行" in note


def test_apply_skips_fields_outside_replace_set():
    from services.media_agent.drafts import apply_generated_draft, mark_edited

    session = memory_session()
    article = make_article(session, video_draft_json=json.dumps({"main_line1": "手改标题", "summary": "旧"}, ensure_ascii=False))
    work = _work(session, article)
    mark_edited(session, work, "main_line1")
    apply_generated_draft(session, work, {"main_line1": "新", "summary": "新口播"}, replace_fields={"summary"})
    saved = json.loads(article.video_draft_json)
    assert saved["main_line1"] == "手改标题"
    assert saved["summary"] == "新口播"


def test_restore_field_marks_edited():
    from services.media_agent.drafts import apply_generated_draft, restore_field

    session = memory_session()
    article = make_article(session, video_draft_json=json.dumps({"summary": "旧口播"}, ensure_ascii=False))
    work = _work(session, article)
    apply_generated_draft(session, work, {"summary": "新口播"}, replace_fields={"summary"})
    restore_field(session, work, "summary")
    assert json.loads(article.video_draft_json)["summary"] == "旧口播"
    assert "summary" in json.loads(work.edited_fields_json)


def test_rewrite_unedited_violations_leaves_hand_edits():
    from services.media_agent.drafts import mark_edited, refresh_fact_gate, rewrite_unedited_violations

    session = memory_session()
    article = make_article(
        session,
        content_text="增长两成",
        video_draft_json=json.dumps({"main_line1": "增长 10 倍", "summary": "还有 10 倍"}, ensure_ascii=False),
    )
    work = _work(session, article)
    mark_edited(session, work, "main_line1")
    refresh_fact_gate(session, work)
    rewrite_unedited_violations(session, work, {"main_line1": "不该写", "summary": "口播"})
    saved = json.loads(article.video_draft_json)
    assert saved["main_line1"] == "增长 10 倍"
    assert saved["summary"] == "口播"

    mark_edited(session, work, "summary")
    refresh_fact_gate(session, work)
    saved["main_line1"] = "增长 10 倍"
    saved["summary"] = "还有 10 倍"
    article.video_draft_json = json.dumps(saved, ensure_ascii=False)
    refresh_fact_gate(session, work)
    note = rewrite_unedited_violations(session, work, {"main_line1": "新", "summary": "新"})
    assert "仍要出片" in note
    assert json.loads(article.video_draft_json)["summary"] == "还有 10 倍"


def test_switch_without_edits_rewrites_everything():
    from services.media_agent.drafts import switch_playbook

    session = memory_session()
    article = make_article(session, video_draft_json=json.dumps({"summary": "旧"}, ensure_ascii=False))
    work = _work(session, article)
    note = switch_playbook(session, work, {"summary": "新"}, keep_fields=[], playbook_version_id="pb1")
    assert note == "已按新打法重写全文"
    assert json.loads(article.video_draft_json)["summary"] == "新"
