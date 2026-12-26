"""A language model can propose edits, never mutate the draft or grant rights."""
import json

import pytest

from src.db.models.ingestion import IngestedArticle
from src.db.models.playbook import PlaybookVersion
from tests.test_video_remake import RIGHTS, create, read, source, studio
from tests.test_video_remake_edit import edit, save


@pytest.fixture
def writer(studio, monkeypatch):
    from services.premium_video import remake_writing, user_skills

    client, factory, _ = studio
    with factory() as db:
        db.add(IngestedArticle(id="news", title="我的试验", source_id="demo", canonical_url="https://example.org",
                              content_text="操作用时从30秒降到18秒。", content_path="D:/private/draft.md"))
        db.add(PlaybookVersion(id="book", body="先说结论，再给依据", status="published"))
        db.commit()
    monkeypatch.setattr(user_skills, "list_user_skills", lambda: [
        {"name": "我的口播", "slug": "voice", "body": "多用短句"},
        {"name": "无关资料", "slug": "other", "body": "不要发送这条偏好"},
    ])
    calls, result = [], {}
    def fake(payload):
        calls.append(json.dumps(payload, ensure_ascii=False))
        return json.dumps(result, ensure_ascii=False)
    monkeypatch.setattr(remake_writing, "complete", fake)
    return client, calls, result


def test_propose_on_selected_sources_and_protect_locked_lines(writer, studio):
    client, calls, result = writer
    url = create(studio)
    draft = edit(client, url)
    draft["lines"][0].update(locks=["text"], text="我的开场")
    draft["lines"][1].update(locks=["picture"])
    save(client, url, draft)
    params = {"version": 2, "instruction": "讲得简洁一些，增加对比", "article_id": "news",
              "playbook_id": "book", "preference": "voice"}
    assert client.post(url + "/remake/suggest", json=params).status_code == 409
    preview = client.post(url + "/remake/brief", json=params).json()
    assert not calls
    assert "我的试验" in str(preview) and "多用短句" in str(preview)
    result["changes"] = [
        {"id": "part-1", "text": "错误改动"},
        {"id": "part-2", "text": "完成操作只用了18秒。", "quote": "操作用时从30秒降到18秒。", "presenter": "hidden"},
        {"id": "part-3", "text": "提升了90%。", "quote": "提升了90%。"},
        {"id": "part-2", "add_after": True, "text": "过去需要30秒。", "quote": "操作用时从30秒降到18秒。"},
        {"id": "part-4", "add_after": True, "text": "我实测失败了。"},
        {"id": "forged", "text": "不属于本稿"},
    ]
    answer = client.post(url + "/remake/suggest", json={**params, "consent": preview["consent"]})
    assert answer.status_code == 200, answer.text
    assert len(calls) == 1
    for expected in ("先说结论", "多用短句", "讲得简洁", "18秒", "开场"):
        assert expected in calls[0]
    for forbidden in ("旧逐字稿", "原片字幕", "我的教程", "D:/", "不要发送这条偏好", "source.mp4", "sha256", "点击保存"):
        assert forbidden not in calls[0]
    suggestions = answer.json()["changes"]
    assert len(suggestions) == 3
    assert suggestions[0]["id"] == "part-2" and not suggestions[0].get("presenter")
    assert "18秒" in suggestions[0]["source_note"] and "我的试验" in suggestions[0]["source_note"]
    assert suggestions[1]["warnings"] and "90" not in suggestions[1]["source_note"]
    assert suggestions[2]["add_after"] and suggestions[2]["duration_delta"] > 0
    assert any("依据" in msg for msg in answer.json()["skipped"])
    assert edit(client, url)["version"] == 2 and not edit(client, url)["lines"][1]["text"]


def test_brief_refuses_missing_material_stale_selection_and_unconfirmed_changes(writer, studio):
    client, calls, result = writer
    url = create(studio)
    base = {"version": 1, "instruction": "改成提问式开头"}
    for extra in ({}, {"article_id": "absent"}, {"version": 9, "article_id": "news"},
                  {"facts": "D:/原文件.mp4"}, {"part_id": "absent", "facts": "我的测试资料"}):
        assert client.post(url + "/remake/brief", json={**base, **extra}).status_code == 409
    params = {**base, "facts": "我已经完成了操作。", "part_id": "part-1"}
    brief = client.post(url + "/remake/brief", json=params).json()
    assert client.post(url + "/remake/suggest", json={**params, "facts": "已改动", "consent": brief["consent"]}).status_code == 409
    assert not calls
    result["changes"] = [{"id": "part-2", "text": "越界"}, {"id": "part-1", "text": "完成了吗？"}]
    response = client.post(url + "/remake/suggest", json={**params, "consent": brief["consent"]}).json()
    assert [row["id"] for row in response["changes"]] == ["part-1"]
    assert "part-2" not in calls[0]


def test_authorized_speech_only_and_handle_invalid_model_json(writer, studio):
    client, calls, result = writer
    url = create(studio, rights=RIGHTS)
    params = {"version": 1, "instruction": "改成我的说法"}
    brief = client.post(url + "/remake/brief", json=params).json()
    response = client.post(url + "/remake/suggest", json={**params, "consent": brief["consent"]})
    assert response.status_code == 409 and "建议" in response.json()["detail"]
    assert "选择素材" in calls[0] and "越界结论" not in calls[0]
    assert read(client, url)[0]["remake"]["version"] == 1


def test_references_can_include_web_links_but_never_local_file_names(writer, studio):
    client, calls, result = writer
    url = create(studio)
    link = "资料见 https://example.org/reports/1"
    params = {"version": 1, "instruction": "按资料改稿", "facts": link}
    for suffix in (r" C:\Users\alex\x", "，D:/文件.mp4", r" \\server\private", " file:///tmp/a.mp4", " /home/alex/data"):
        bad = client.post(url + "/remake/brief", json={**params, "facts": link + suffix})
        assert bad.status_code == 409
    preview = client.post(url + "/remake/brief", json=params)
    assert preview.status_code == 200, preview.text
    result["changes"] = [{"id": "part-1", "text": "请看资料。", "quote": link}]
    answer = client.post(url + "/remake/suggest", json={**params, "consent": preview.json()["consent"]}).json()
    data = edit(client, url)
    data["lines"][0]["source_note"] = answer["changes"][0]["source_note"]
    save(client, url, data)
    assert link in edit(client, url)["lines"][0]["source_note"]
    assert len(calls) == 1
