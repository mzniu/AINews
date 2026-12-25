"""Director governance skills are wired into catalog, prompt, and workspace sync."""
from pathlib import Path

GOVERNANCE_SKILLS = (
    "production_routes.md",
    "visual_ownership.md",
    "plan_invalidation.md",
    "cover_hook.md",
    "social_safe_zones.md",
    "feedback_evolution.md",
)

SKILL_ROOT = Path("services/premium_video/skills")


def test_governance_skill_files_exist():
    for name in GOVERNANCE_SKILLS:
        assert (SKILL_ROOT / name).is_file(), name


def test_catalog_references_route_and_meta():
    catalog = Path("services/premium_video/skills.py").read_text(encoding="utf-8")
    assert "plan.meta" in catalog or "plan.meta.route" in catalog
    assert "production_routes.md" in catalog
    assert "talking_news" in catalog
    assert "plan_invalidation.md" in catalog
    assert "visual_ownership.md" in catalog


def test_director_prompt_references_governance():
    source = Path("services/premium_video/turns.py").read_text(encoding="utf-8")
    assert "production_routes.md" in source
    assert "explainer_light" in source
    assert "plan.meta.route" in source
    assert "feedback_evolution.md" in source
    for name in GOVERNANCE_SKILLS:
        assert name in source


def test_turns_sync_includes_governance_skills():
    from pathlib import Path as P

    assert (SKILL_ROOT / "user" / "README.md").is_file()
    names = P("services/premium_video/turns.py").read_text(encoding="utf-8")
    for skill in GOVERNANCE_SKILLS:
        assert skill in names