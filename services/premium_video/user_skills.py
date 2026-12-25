"""Skills the user adds for the premium director. They survive across turns."""
from __future__ import annotations

import re
from pathlib import Path

from src.utils.paths import get_data_dir

_NAME = re.compile(r"^[\w\u4e00-\u9fff][\w\u4e00-\u9fff .-]{0,39}$", re.UNICODE)


def skills_dir() -> Path:
    path = get_data_dir() / "agent-skills"
    path.mkdir(parents=True, exist_ok=True)
    return path


def skill_slug(name: str) -> str:
    text = " ".join(str(name or "").strip().split())
    if not _NAME.match(text):
        raise ValueError("技能名要用 1 到 40 个字，不要带斜杠")
    return text


def list_user_skills() -> list[dict]:
    rows = []
    for path in sorted(skills_dir().glob("*.md")):
        name, body = _split(path.read_text(encoding="utf-8"))
        rows.append({"slug": path.stem, "name": name or path.stem, "body": body})
    return rows


def save_user_skill(name: str, body: str) -> dict:
    title = skill_slug(name)
    text = str(body or "").strip()
    if not text:
        raise ValueError("技能内容是空的")
    if len(text) > 20_000:
        raise ValueError("技能内容太长")
    path = skills_dir() / f"{title}.md"
    path.write_text(f"# {title}\n\n{text}\n", encoding="utf-8")
    return {"slug": title, "name": title, "body": text}


def delete_user_skill(slug: str) -> None:
    title = skill_slug(slug)
    path = skills_dir() / f"{title}.md"
    if path.is_file():
        path.unlink()


def publish_into_workspace(workspace: Path) -> None:
    dest = workspace / "skills" / "user"
    dest.mkdir(parents=True, exist_ok=True)
    rows = list_user_skills()
    lines = ["# 用户添加的技能", ""]
    if not rows:
        lines.append("还没有。用户要求记住一种做法时，写到 skills/user/技能名.md。")
    for row in rows:
        (dest / f"{row['slug']}.md").write_text(f"# {row['name']}\n\n{row['body']}\n", encoding="utf-8")
        lines.append(f"- [{row['name']}]({row['slug']}.md)")
    (dest / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def collect_from_workspace(workspace: Path) -> None:
    """Keep skills the director wrote during this turn."""
    source = workspace / "skills" / "user"
    if not source.is_dir():
        return
    for path in source.glob("*.md"):
        if path.name == "index.md":
            continue
        name, body = _split(path.read_text(encoding="utf-8"))
        title = name or path.stem
        try:
            save_user_skill(title, body)
        except ValueError:
            continue


def _split(raw: str) -> tuple[str, str]:
    text = raw.lstrip("\ufeff").strip()
    if text.startswith("# "):
        first, _, rest = text.partition("\n")
        return first[2:].strip(), rest.strip()
    return "", text
