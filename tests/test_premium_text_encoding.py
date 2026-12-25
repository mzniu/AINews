from services.premium_video.text_encoding import repair_plan_text, repair_utf8_mojibake


def test_repair_utf8_mojibake_restores_chinese():
    good = "八千名员工，集体喊话老板：回来上班。"
    garbled = good.encode("utf-8").decode("latin-1")
    assert repair_utf8_mojibake(garbled) == good


def test_repair_plan_text_walks_chapters_and_lines():
    line = "八千名员工".encode("utf-8").decode("latin-1")
    chapter = "十一月十七日".encode("utf-8").decode("latin-1")
    plan = {
        "lines": [{"text": line}],
        "chapters": [{"copy": chapter}],
    }
    fixed = repair_plan_text(plan)
    assert fixed["lines"][0]["text"] == "八千名员工"
    assert fixed["chapters"][0]["copy"] == "十一月十七日"


def test_clean_chinese_is_unchanged():
    text = "已经是正常中文，不用动。"
    assert repair_utf8_mojibake(text) == text


def test_broken_utf8_stream_salvage_restores_most_chapter_copy():
    good = "十一月十七日，超十七万人连署、八千员工怒呛出走，力拼AI教父黄仁勋回锅。"
    garbled = good.encode("utf-8").decode("latin-1")
    garbled = garbled.replace("超", "è¶ ", 1)
    fixed = repair_utf8_mojibake(garbled)
    assert "十一月十七日" in fixed
    assert "连署" in fixed
    assert "黄仁勋" in fixed