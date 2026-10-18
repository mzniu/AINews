from pathlib import Path

from services.ingestion.library_image_ranking import library_admit_by_verdict


def test_library_admit_by_verdict_defaults_true_when_key_missing():
    assert library_admit_by_verdict({}) is True
    assert library_admit_by_verdict({"library_min_relevance_score": 60}) is True


def test_library_admit_by_verdict_respects_explicit_false():
    assert library_admit_by_verdict({"library_admit_by_verdict": False}) is False
    assert library_admit_by_verdict({"library_admit_by_verdict": True}) is True


def test_repo_yaml_turns_library_verdict_gate_on():
    text = Path("config/image_scoring.yaml").read_text(encoding="utf-8")
    assert "library_admit_by_verdict: true" in text
    assert "仅作展示参考，不参与自动选图" not in text
    assert "文章内自动勾选仍可在优先档不够时用它补张数" in text
