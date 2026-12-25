# 抓取后配图去重 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 下载并通过尺寸初筛之后，字节相同或差异哈希距离不超过 6 的图不留新文件，当前文章改为链接已有原件。

**Architecture:** 指纹、挑选原件、内容库复制和引用计数放在 `services/ingestion/image_content_dedupe.py`。编排器用当前这一个 Session，在重抓删掉本文旧行之后调用它。跨文章原件复制到 `data/image-store/`，文章目录里的旧文件这步不删。补填只写哈希。

**Tech Stack:** Pillow（已有）、SQLAlchemy、PostgreSQL `ADD COLUMN IF NOT EXISTS`（本机库）、SQLite（自动测试）、现有 `process_post_download_intake` 和 `download_image`。

**Spec:** `docs/superpowers/specs/2026-10-18-image-intake-dedupe-design.md`

## Global Constraints

- 本机库是 PostgreSQL。SQLite 只出现在测试把库指到临时文件时。PostgreSQL 加列使用 `ADD COLUMN IF NOT EXISTS`，放在 `ensure_article_image_hash_columns`，不要写进 `_ensure_sqlite_columns`。
- 别的文章网址相同不算重复。只有本批已经留下的图、规范化网址相同，才跳过下载。`normalize_image_url` 会在 `?` 处截断，微信 `wx_fmt` 不同的图字节可以不同。
- 有 SHA-256 相同的可复用行时，只在这些行里挑原件。没有时才用差异哈希，汉明距离不超过 6，6 包含在内。
- 去重查询和改 `local_path` 使用编排器当前 Session，发生在该 Session 已删除本文旧行之后，和新行同一次提交。不要另开 Session。
- 内容库复制先写临时文件，SHA-256 与原件一致后再换成正式路径。正式路径已存在但哈希不一致，视为失败：不改已有行，不删新文件。这步不删除文章目录里的旧文件。
- 删除已有行指向的文件前，用 `resolve_local_asset_path` 之后的路径计数。还有其他行使用则不删文件，也不删旁边的去水印产物。`data/...` 和 `/data/...` 都要解析后再比。
- 重抓先删本文 `article_images` 行，再删 `images` 目录里未被剩余行指向的文件。被指向的路径，本次 `download_image` 不得写入。
- 链接行记录原件的 SHA-256 和差异哈希，不抄选题档或传播分。不改 `image_dedupe.py`。不在启动时补填。
- `intake.dedupe_enabled` 默认 true，`intake.dhash_max_distance` 默认 6。关闭时不比较、不进内容库，新行仍写自己的两个哈希。
- 测试命令用 `python -m pytest`，在仓库根目录执行。提交信息用一行中文。每条提交前在该进程设置 `GIT_AUTHOR_NAME`、`GIT_AUTHOR_EMAIL`、`GIT_COMMITTER_NAME`、`GIT_COMMITTER_EMAIL` 为 `Mingzhu Niu` / `aindy@126.com`。不要改 git config。只 `git add` 该任务列出的文件。
- 不要提交知识图谱改动、`desktop/scripts/tools` 里的二进制、未提交的 GIF 选题档改动、`desktop/src-tauri/nsis/installer.nsi`。

---

### Task 1: 文件指纹

**Files:**
- Create: `services/ingestion/image_fingerprint.py`
- Test: `tests/test_image_fingerprint.py`

**Interfaces:**
- Consumes: 无
- Produces: `file_sha256(path: Path) -> str | None`，64 位小写十六进制，读不出文件返回 `None`。`image_dhash(path: Path) -> str | None`，16 位小写十六进制；第一帧、灰度、`Image.Resampling.LANCZOS` 缩到 9×8，每行左边像素大于右边则为 1。失败返回 `None`。`hamming_distance(left: str, right: str) -> int`。

- [x] **Step 1: Write the failing test**

创建 `tests/test_image_fingerprint.py`：

```python
import hashlib
from pathlib import Path

from PIL import Image

from services.ingestion.image_fingerprint import file_sha256, hamming_distance, image_dhash


def test_file_sha256_is_lowercase_hex_of_file_bytes(tmp_path: Path):
    path = tmp_path / "a.bin"
    path.write_bytes(b"same-bytes")
    assert file_sha256(path) == hashlib.sha256(b"same-bytes").hexdigest()
    assert file_sha256(tmp_path / "missing.bin") is None


def test_hamming_distance_counts_bits():
    assert hamming_distance("0000000000000000", "000000000000003f") == 6
    assert hamming_distance("0000000000000000", "000000000000007f") == 7


def test_image_dhash_is_stable_for_the_same_pixels(tmp_path: Path):
    path = tmp_path / "solid.jpg"
    Image.new("RGB", (640, 360), color=(20, 40, 60)).save(path, quality=90)
    again = tmp_path / "solid-again.jpg"
    Image.new("RGB", (640, 360), color=(20, 40, 60)).save(again, quality=40)
    first = image_dhash(path)
    second = image_dhash(again)
    assert first is not None and len(first) == 16
    assert hamming_distance(first, second) <= 6
    assert image_dhash(tmp_path / "missing.jpg") is None
```

- [x] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_image_fingerprint.py -v`

Expected: FAIL。`services.ingestion.image_fingerprint` 不存在。

- [x] **Step 3: Write minimal implementation**

创建 `services/ingestion/image_fingerprint.py`：

```python
"""SHA-256 and 64-bit difference hash for downloaded article images."""
from __future__ import annotations

import hashlib
from pathlib import Path


def file_sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def hamming_distance(left: str, right: str) -> int:
    return (int(left, 16) ^ int(right, 16)).bit_count()


def image_dhash(path: Path) -> str | None:
    try:
        from PIL import Image

        with Image.open(path) as img:
            img.seek(0)
            gray = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            pixels = list(gray.getdata())
        bits = 0
        for y in range(8):
            row = pixels[y * 9 : (y + 1) * 9]
            for x in range(8):
                bits = (bits << 1) | (1 if row[x] > row[x + 1] else 0)
        return f"{bits:016x}"
    except Exception:
        return None
```

- [x] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_image_fingerprint.py -v`

Expected: PASS。3 passed。

- [x] **Step 5: Commit**

```powershell
git add services/ingestion/image_fingerprint.py tests/test_image_fingerprint.py
git commit -m "配图去重用文件 SHA-256 和同一套差异哈希。"
```

---

### Task 2: 三列和索引

**Files:**
- Create: `src/db/article_image_schema.py`
- Modify: `src/db/models/ingestion.py`（`ArticleImage` 三列）
- Modify: `src/db/engine.py`（`init_db` 里 `create_all` 之后调用 ensure）
- Test: `tests/test_article_image_hash_schema.py`

**Interfaces:**
- Consumes: 无
- Produces: `ArticleImage.content_sha256`、`image_dhash`、`linked_image_id`，均可空，`linked_image_id` 不是外键。`postgres_hash_ddl() -> list[str]`。`ensure_article_image_hash_columns(engine) -> None`。索引名 `ix_article_images_content_sha256`。

- [x] **Step 1: Write the failing test**

创建 `tests/test_article_image_hash_schema.py`：

```python
import inspect

from sqlalchemy import create_engine, text

from src.db.article_image_schema import ensure_article_image_hash_columns, postgres_hash_ddl
from src.db.engine import _ensure_sqlite_columns
from src.db.models.ingestion import ArticleImage


def test_model_hash_columns_are_nullable_without_fk():
    table = ArticleImage.__table__
    for name in ("content_sha256", "image_dhash", "linked_image_id"):
        column = table.columns[name]
        assert column.nullable
        assert not column.foreign_keys


def test_postgres_ddl_uses_if_not_exists_and_plain_index():
    ddl = "\n".join(postgres_hash_ddl())
    assert "ADD COLUMN IF NOT EXISTS content_sha256 VARCHAR(64)" in ddl
    assert "ADD COLUMN IF NOT EXISTS image_dhash VARCHAR(16)" in ddl
    assert "ADD COLUMN IF NOT EXISTS linked_image_id VARCHAR(32)" in ddl
    assert "CREATE INDEX IF NOT EXISTS ix_article_images_content_sha256" in ddl
    assert "UNIQUE" not in ddl
    assert "content_sha256" not in inspect.getsource(_ensure_sqlite_columns)


def test_sqlite_existing_table_gains_hash_columns(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE article_images ("
                "id VARCHAR(32) PRIMARY KEY, article_id VARCHAR(32), "
                "original_url VARCHAR(1024), local_path VARCHAR(512))"
            )
        )
    ensure_article_image_hash_columns(engine)
    with engine.begin() as conn:
        names = {row[1] for row in conn.execute(text("PRAGMA table_info(article_images)"))}
        indexes = {row[1] for row in conn.execute(text("PRAGMA index_list(article_images)"))}
    assert {"content_sha256", "image_dhash", "linked_image_id"} <= names
    assert "ix_article_images_content_sha256" in indexes
```

- [x] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_article_image_hash_schema.py -v`

Expected: FAIL。模块或列不存在。

- [x] **Step 3: Write minimal implementation**

在 `ArticleImage.screen_reason` 后面加上，不要给 `linked_image_id` 加 `ForeignKey`：

```python
content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
image_dhash: Mapped[str | None] = mapped_column(String(16), nullable=True)
linked_image_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
```

`index=True` 的索引名由 SQLAlchemy 生成，不一定等于规格里的名字。已有 PostgreSQL 表还要靠下面的 ensure。创建 `src/db/article_image_schema.py`：

```python
"""Add article image hash columns on existing SQLite and PostgreSQL databases."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.db.engine import is_sqlite_url

HASH_COLUMNS = {
    "content_sha256": "VARCHAR(64)",
    "image_dhash": "VARCHAR(16)",
    "linked_image_id": "VARCHAR(32)",
}
INDEX_SQL = (
    "CREATE INDEX IF NOT EXISTS ix_article_images_content_sha256 "
    "ON article_images (content_sha256)"
)


def postgres_hash_ddl() -> list[str]:
    alters = [
        f"ALTER TABLE article_images ADD COLUMN IF NOT EXISTS {name} {col_type}"
        for name, col_type in HASH_COLUMNS.items()
    ]
    return [*alters, INDEX_SQL]


def ensure_article_image_hash_columns(engine: Engine) -> None:
    with engine.begin() as conn:
        if is_sqlite_url(engine.url):
            rows = conn.execute(text("PRAGMA table_info(article_images)")).fetchall()
            names = {row[1] for row in rows}
            if not names:
                return
            for name, col_type in HASH_COLUMNS.items():
                if name not in names:
                    conn.execute(text(f"ALTER TABLE article_images ADD COLUMN {name} {col_type}"))
        else:
            for statement in postgres_hash_ddl():
                if statement == INDEX_SQL:
                    break
                conn.execute(text(statement))
        conn.execute(text(INDEX_SQL))
```

在 `src/db/engine.py` 的 `init_db` 里，`Base.metadata.create_all(_engine)` 之后、`ensure_image_search_columns` 之前加上：

```python
from src.db.article_image_schema import ensure_article_image_hash_columns

ensure_article_image_hash_columns(_engine)
```

- [x] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_article_image_hash_schema.py tests/test_industry_migration.py -v`

Expected: PASS。已有的 SQLite 加列测试仍然通过。

- [x] **Step 5: Commit**

```powershell
git add src/db/article_image_schema.py src/db/models/ingestion.py src/db/engine.py tests/test_article_image_hash_schema.py
git commit -m "配图表补上内容哈希列，已有 PostgreSQL 表启动时加列。"
```

---

### Task 3: 挑选原件和内容库复制

**Files:**
- Create: `services/ingestion/image_content_dedupe.py`
- Test: `tests/test_image_content_dedupe.py`

**Interfaces:**
- Consumes: `file_sha256`、`hamming_distance`
- Produces:
  - `ImageCandidate`，字段 `image_id: str | None`、`article_id: str`、`original_url: str`、`local_path: str`、`content_sha256: str`、`image_dhash: str | None`、`linked_image_id: str | None`
  - `choose_content_match(candidates, *, sha256: str, dhash: str | None, max_distance: int) -> ImageCandidate | None`
  - `promote_file_to_content_store(source: Path) -> str | None`，成功返回 `data/image-store/...`，失败返回 `None`

同一池内的顺序：`linked_image_id` 为空优先，然后路径里含 `image-store/`，然后 `image_id` 字典序。`image_id` 为空时排在有 id 的后面。

- [x] **Step 1: Write the failing test**

在 `tests/test_image_content_dedupe.py` 写入：

```python
from pathlib import Path

from services.ingestion.image_content_dedupe import (
    ImageCandidate,
    choose_content_match,
    promote_file_to_content_store,
)
from services.ingestion.image_fingerprint import file_sha256


def _candidate(image_id: str, sha: str, dhash: str, *, linked: str | None = None, path: str = "data/ingested/a.jpg") -> ImageCandidate:
    return ImageCandidate(
        image_id=image_id,
        article_id="art-" + image_id,
        original_url="https://cdn.example/a.jpg",
        local_path=path,
        content_sha256=sha,
        image_dhash=dhash,
        linked_image_id=linked,
    )


def test_sha_match_wins_over_closer_dhash_id():
    sha_hit = _candidate("zzzz", "abc", "ffffffffffffffff")
    dhash_hit = _candidate("aaaa", "other", "000000000000003f")
    chosen = choose_content_match(
        [dhash_hit, sha_hit],
        sha256="abc",
        dhash="0000000000000000",
        max_distance=6,
    )
    assert chosen is sha_hit


def test_dhash_distance_6_links_and_7_does_not():
    near = _candidate("near", "other", "000000000000003f")
    far = _candidate("far", "else", "000000000000007f")
    assert choose_content_match([near], sha256="new", dhash="0000000000000000", max_distance=6) is near
    assert choose_content_match([far], sha256="new", dhash="0000000000000000", max_distance=6) is None


def test_promote_reuses_store_only_when_hash_matches(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    source = tmp_path / "original.jpg"
    source.write_bytes(b"canonical-bytes")
    stored = promote_file_to_content_store(source)
    assert stored is not None and stored.startswith("data/image-store/")
    assert file_sha256(source) in stored
    sha = file_sha256(source)
    bad = get_data_dir() / "image-store" / sha[:2] / f"{sha}.jpg"
    bad.write_bytes(b"not-the-same")
    other = tmp_path / "again.jpg"
    other.write_bytes(b"canonical-bytes")
    assert promote_file_to_content_store(other) is None
    assert bad.read_bytes() == b"not-the-same"
```

`promote` 的扩展名来自源文件。测试里源文件是 `.jpg`，正式路径才是 `.jpg`。第一步写入后，第二步把正式文件改坏，再复制必须失败且不覆盖坏文件。

- [x] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_image_content_dedupe.py -v`

Expected: FAIL。`image_content_dedupe` 不存在。

- [x] **Step 3: Write minimal implementation**

创建 `services/ingestion/image_content_dedupe.py`，先放数据和这两个函数。后续任务往这个文件加函数，不要另开模块。

```python
"""Link a newly downloaded article image to an existing file."""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from services.ingestion.image_fingerprint import file_sha256, hamming_distance
from src.utils.paths import get_data_dir, path_relative_to_data


@dataclass(frozen=True)
class ImageCandidate:
    image_id: str | None
    article_id: str
    original_url: str
    local_path: str
    content_sha256: str
    image_dhash: str | None
    linked_image_id: str | None


def _rank(candidate: ImageCandidate) -> tuple:
    owns_file = 0 if not candidate.linked_image_id else 1
    normalized = candidate.local_path.replace("\\", "/")
    in_store = 0 if "image-store/" in normalized else 1
    identity = candidate.image_id if candidate.image_id is not None else "\uffff"
    return (owns_file, in_store, identity)


def choose_content_match(
    candidates: list[ImageCandidate],
    *,
    sha256: str,
    dhash: str | None,
    max_distance: int,
) -> ImageCandidate | None:
    sha_hits = [item for item in candidates if item.content_sha256 == sha256]
    if sha_hits:
        return min(sha_hits, key=_rank)
    if not dhash:
        return None
    near = [
        item
        for item in candidates
        if item.image_dhash and hamming_distance(item.image_dhash, dhash) <= max_distance
    ]
    if not near:
        return None
    return min(near, key=_rank)


def promote_file_to_content_store(source: Path) -> str | None:
    sha = file_sha256(source)
    if not sha or not source.is_file():
        return None
    ext = source.suffix.lower() or ".img"
    dest_dir = get_data_dir() / "image-store" / sha[:2]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{sha}{ext}"
    if dest.is_file():
        if file_sha256(dest) == sha:
            return path_relative_to_data(dest)
        return None
    temporary = dest.with_name(dest.name + ".part")
    try:
        shutil.copyfile(source, temporary)
        if file_sha256(temporary) != sha:
            temporary.unlink(missing_ok=True)
            return None
        temporary.replace(dest)
    except OSError:
        temporary.unlink(missing_ok=True)
        return None
    return path_relative_to_data(dest)
```

- [x] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_image_content_dedupe.py -v`

Expected: PASS。3 passed。若正式路径扩展名和源文件不一致，改测试里的 `bad` 路径，使它使用 `promote` 实际写下的那个文件名。断言仍是：哈希不一致时返回 `None`，且坏文件内容不变。

- [x] **Step 5: Commit**

```powershell
git add services/ingestion/image_content_dedupe.py tests/test_image_content_dedupe.py
git commit -m "字节相同优先于差异哈希，内容库复制校验通过才替换。"
```

---

### Task 4: 初筛通过后的链接

**Files:**
- Modify: `services/ingestion/image_intake.py`（`load_image_intake_config` 增加两个键）
- Modify: `services/ingestion/image_content_dedupe.py`
- Modify: `config/image_scoring.yaml`（`intake:` 下）
- Test: `tests/test_image_content_dedupe.py`

**Interfaces:**
- Consumes: `ImageCandidate`、`choose_content_match`、`promote_file_to_content_store`、`process_post_download_intake`、`screen_image_intake`、`file_sha256`、`image_dhash`
- Produces:
  - `load_image_intake_config` 额外返回 `dedupe_enabled: bool`（缺键为 true）和 `dhash_max_distance: int`（缺键为 6）
  - `load_reusable_candidates(session) -> list[ImageCandidate]`
  - `retarget_rows_to_store(session, old_local_path: str, store_path: str, sha256: str, dhash: str | None) -> None`
  - `settle_downloaded_image(session, *, article_id: str, original_url: str, local_path: str | None, sha256: str | None, download_status: str, batch: list[ImageCandidate], config: dict | None = None) -> dict | None`
  - 返回 `None` 只表示同一篇文章的重复，调用方不建行，新文件已删除。下载失败返回 `{}`。硬拒绝返回现有初筛字段。链接成功的字典含 `screen_reason="linked_duplicate"`、`linked_image_id`、内容库 `local_path`，以及原件的两个哈希。

`screen_status is None` 的行先跑 `screen_image_intake`。不通过则跳过，不写回 `screen_status`。没有 `content_sha256` 的行不进入候选。

- [x] **Step 1: Write the failing test**

把下面测试追加到 `tests/test_image_content_dedupe.py`。文件顶部保留 Task 3 的导入，并加上 `file_sha256`、`image_dhash`、`settle_downloaded_image`、`load_image_intake_config`。用临时 SQLite，并设置 `AINEWS_DATA_DIR` 后调用 `get_data_dir.cache_clear()`。旧图网址带 `logo`，现行初筛会拒绝它；新图是同一批字节但网址不含 `logo`，所以新图自己能通过初筛，同时不该链到这条未通过的旧行。

```python
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db.engine import Base
from src.db.models.ingestion import ArticleImage, IngestedArticle, IngestionSource
from services.ingestion.image_content_dedupe import settle_downloaded_image
from services.ingestion.image_intake import load_image_intake_config


def _session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'dedupe.db'}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(IngestionSource(id="src", slug="src", display_name="T", adapter_class="noop"))
    session.add(
        IngestedArticle(id="old", source_id="src", canonical_url="https://example.com/old", title="old")
    )
    session.add(
        IngestedArticle(id="new", source_id="src", canonical_url="https://example.com/new", title="new")
    )
    session.commit()
    return session


def _jpeg(path: Path, color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 360), color=color).save(path, quality=90)


def test_exact_bytes_link_promotes_store_and_deletes_new_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "src" / "old" / "images" / "img_001.jpg"
    _jpeg(original, (10, 20, 30))
    sha = file_sha256(original)
    session.add(
        ArticleImage(
            id="canon",
            article_id="old",
            original_url="https://cdn.example/one.jpg?wx_fmt=jpeg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=sha,
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    fresh = tmp_path / "data" / "ingested" / "src" / "new" / "images" / "img_001.jpg"
    _jpeg(fresh, (10, 20, 30))
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://other.example/two.jpg?wx_fmt=png",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
    )
    assert fields is not None
    assert fields["screen_reason"] == "linked_duplicate"
    assert fields["linked_image_id"] == "canon"
    assert fields["local_path"].startswith("data/image-store/")
    assert not fresh.is_file()
    session.refresh(session.get(ArticleImage, "canon"))
    assert session.get(ArticleImage, "canon").local_path == fields["local_path"]
    assert original.is_file()


def test_same_normalized_url_with_different_bytes_keeps_new_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "keep.jpg"
    fresh = tmp_path / "data" / "ingested" / "fresh.jpg"
    _jpeg(original, (1, 2, 3))
    _jpeg(fresh, (200, 10, 10))
    session.add(
        ArticleImage(
            id="other",
            article_id="old",
            original_url="https://mmbiz.qpic.cn/a?wx_fmt=jpeg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://mmbiz.qpic.cn/a?wx_fmt=png",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
    )
    assert fields is not None
    assert fields["screen_reason"] is None
    assert fields["linked_image_id"] is None
    assert fresh.is_file()
    assert session.get(ArticleImage, "other").local_path == path_relative_to_data(original)


def test_deleted_uncommitted_row_is_not_a_canonical(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "old.jpg"
    fresh = tmp_path / "data" / "ingested" / "new.jpg"
    _jpeg(original, (9, 9, 9))
    original_bytes = original.read_bytes()
    fresh.write_bytes(original_bytes)
    session.add(
        ArticleImage(
            id="going",
            article_id="new",
            original_url="https://cdn.example/old.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.flush()
    session.query(ArticleImage).filter_by(id="going").delete()
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/brand-new.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
    )
    assert fields is not None
    assert fields["linked_image_id"] is None
    assert fresh.is_file()


def test_null_screen_that_fails_current_intake_is_not_canonical(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "logo-bytes.jpg"
    fresh = tmp_path / "data" / "ingested" / "fresh.jpg"
    _jpeg(original, (12, 12, 12))
    fresh.write_bytes(original.read_bytes())
    session.add(
        ArticleImage(
            id="old-logo",
            article_id="old",
            original_url="https://cdn.example/logo-mark.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status=None,
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/photo.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
    )
    assert fields["linked_image_id"] is None
    assert fields["screen_status"] == "passed"
    assert fresh.is_file()
    assert session.get(ArticleImage, "old-logo").screen_status is None
    assert session.get(ArticleImage, "old-logo").local_path == path_relative_to_data(original)


def test_dedupe_disabled_keeps_both_files_and_writes_own_hash(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "old.jpg"
    fresh = tmp_path / "data" / "ingested" / "new.jpg"
    _jpeg(original, (4, 5, 6))
    fresh.write_bytes(original.read_bytes())
    session.add(
        ArticleImage(
            id="canon",
            article_id="old",
            original_url="https://cdn.example/a.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/b.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
        config={"intake": {"dedupe_enabled": False, "min_file_bytes": 100}},
    )
    assert fields["linked_image_id"] is None
    assert fields["content_sha256"] == file_sha256(fresh)
    assert fresh.is_file()


def test_yaml_defaults_dedupe_on_with_distance_6():
    text = open("config/image_scoring.yaml", encoding="utf-8").read()
    assert "dedupe_enabled: true" in text
    assert "dhash_max_distance: 6" in text
    settings = load_image_intake_config({"intake": {}})
    assert settings["dedupe_enabled"] is True
    assert settings["dhash_max_distance"] == 6
```

同一篇文章的本批重复在 Task 6 的下载循环里测：`settle` 发现 `batch` 里已有相同 SHA-256 且 `article_id` 相同则返回 `None` 并删除新文件。在本任务追加：

```python
from services.ingestion.image_content_dedupe import ImageCandidate


def test_same_article_batch_match_drops_the_row(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    first = tmp_path / "data" / "ingested" / "first.jpg"
    second = tmp_path / "data" / "ingested" / "second.jpg"
    _jpeg(first, (7, 8, 9))
    second.write_bytes(first.read_bytes())
    sha = file_sha256(first)
    batch = [
        ImageCandidate(
            image_id=None,
            article_id="new",
            original_url="https://cdn.example/first.jpg",
            local_path=path_relative_to_data(first),
            content_sha256=sha,
            image_dhash=image_dhash(first),
            linked_image_id=None,
        )
    ]
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/second.jpg",
        local_path=path_relative_to_data(second),
        sha256=sha,
        download_status="ok",
        batch=batch,
    )
    assert fields is None
    assert not second.is_file()
    assert first.is_file()
    assert not (tmp_path / "data" / "image-store").exists()


def test_store_copy_failure_keeps_the_new_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "old.jpg"
    fresh = tmp_path / "data" / "ingested" / "new.jpg"
    _jpeg(original, (15, 16, 17))
    fresh.write_bytes(original.read_bytes())
    stored = path_relative_to_data(original)
    session.add(
        ArticleImage(
            id="canon",
            article_id="old",
            original_url="https://cdn.example/a.jpg",
            local_path=stored,
            download_status="ok",
            screen_status="passed",
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    monkeypatch.setattr(
        "services.ingestion.image_content_dedupe.promote_file_to_content_store",
        lambda source: None,
    )
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/b.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
    )
    assert fields["linked_image_id"] is None
    assert fields["content_sha256"] == file_sha256(fresh)
    assert fresh.is_file()
    assert session.get(ArticleImage, "canon").local_path == stored
```

- [x] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_image_content_dedupe.py -v`

Expected: FAIL。`settle_downloaded_image` 或配置键不存在。Task 3 的 3 个测试仍通过。

- [x] **Step 3: Write minimal implementation**

`load_image_intake_config` 的返回字典加上：

```python
"dedupe_enabled": bool(intake.get("dedupe_enabled", True)),
"dhash_max_distance": int(intake.get("dhash_max_distance", 6)),
```

`config/image_scoring.yaml` 的 `intake:` 下、`qrcode_detect` 附近加上：

```yaml
  dedupe_enabled: true
  dhash_max_distance: 6
```

在 `image_content_dedupe.py` 增加 `load_reusable_candidates`、`retarget_rows_to_store`、`settle_downloaded_image`。查询用调用方传入的 `session`。`screen_status is None` 时调用 `screen_image_intake`，不给该行赋值。复制成功后 `retarget_rows_to_store` 把解析后路径相同的行改到内容库，并写上原件的 `content_sha256` 和 `image_dhash`。然后删除新文件，返回链接字段。宽、高、字节数用 `probe_local_image` 读内容库文件。

同一篇文章的命中只看 `batch` 里 `article_id` 相同、且 SHA-256 相同或差异哈希距离不超过设定值的项。命中则删除新文件并返回 `None`，不调用 `promote_file_to_content_store`。

`dedupe_enabled` 为 false 时不调用 `load_reusable_candidates`，不删除新文件，返回初筛字段加上这张新文件自己的两个哈希。

硬拒绝和二维码分支直接返回 `process_post_download_intake` 的字段。

复制返回 `None` 时，新文件留下，`linked_image_id` 为 `None`，哈希是新文件自己的。

- [x] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_image_content_dedupe.py tests/test_image_intake.py -v`

Expected: PASS。原有初筛测试仍然通过。

- [x] **Step 5: Commit**

```powershell
git add services/ingestion/image_intake.py services/ingestion/image_content_dedupe.py config/image_scoring.yaml tests/test_image_content_dedupe.py
git commit -m "初筛通过后按内容链接已有配图，同一篇不留第二行。"
```

---

### Task 5: 删文件前数引用

**Files:**
- Modify: `services/ingestion/image_content_dedupe.py`
- Modify: `services/ingestion/article_image_delete.py`
- Modify: `services/ingestion/image_intake.py`（`apply_intake_to_article_image_row` 的硬拒绝）
- Test: `tests/test_article_image_delete.py`、`tests/test_image_content_dedupe.py`

**Interfaces:**
- Consumes: `resolve_local_asset_path`
- Produces: `resolved_path_shared(session, local_path: str | None, *, exclude_id: str | None) -> bool`。解析后路径相同则为 true。`data/ingested/a.jpg` 和 `/data/ingested/a.jpg` 算同一个文件。

- [x] **Step 1: Write the failing test**

在 `tests/test_article_image_delete.py` 追加：

```python
def test_delete_keeps_file_while_another_row_resolves_to_it(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    shot = data_dir / "ingested" / "shot.jpg"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"shared-bytes")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{tmp_path / 'del.db'}")
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    _reset_db_engine()
    init_db()
    session = get_session_factory()()
    session.add(IngestionSource(id="src", slug="src", display_name="T", adapter_class="noop"))
    session.add(IngestedArticle(id="art1", source_id="src", canonical_url="https://example.com/a", title="A"))
    session.add(IngestedArticle(id="art2", source_id="src", canonical_url="https://example.com/b", title="B"))
    session.add(
        ArticleImage(
            id="img1",
            article_id="art1",
            original_url="https://cdn.example/shot.jpg",
            local_path="data/ingested/shot.jpg",
            download_status="ok",
        )
    )
    session.add(
        ArticleImage(
            id="img2",
            article_id="art2",
            original_url="https://cdn.example/shot.jpg",
            local_path="/data/ingested/shot.jpg",
            download_status="ok",
        )
    )
    session.commit()
    from services.ingestion.article_image_delete import delete_article_image

    delete_article_image(session, "img1")
    assert shot.is_file()
    session2 = get_session_factory()()
    delete_article_image(session2, "img2")
    assert not shot.is_file()
```

在 `tests/test_image_content_dedupe.py` 追加：

```python
def test_hard_reject_does_not_delete_a_shared_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data
    from services.ingestion.image_intake import apply_intake_to_article_image_row

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    shared = tmp_path / "data" / "ingested" / "shared.jpg"
    _jpeg(shared, (30, 30, 30))
    stored = path_relative_to_data(shared)
    session.add(
        ArticleImage(
            id="owner",
            article_id="old",
            original_url="https://cdn.example/owner.jpg",
            local_path=stored,
            download_status="ok",
            screen_status="passed",
            width=640,
            height=360,
            byte_size=shared.stat().st_size,
        )
    )
    session.add(
        ArticleImage(
            id="reject-me",
            article_id="new",
            original_url="https://cdn.example/reject.jpg",
            local_path="/data/ingested/shared.jpg",
            download_status="ok",
            screen_status="passed",
            width=640,
            height=360,
            byte_size=shared.stat().st_size,
        )
    )
    session.commit()
    row = session.get(ArticleImage, "reject-me")
    apply_intake_to_article_image_row(
        row,
        config={"intake": {"min_short_edge": 10000, "min_file_bytes": 1, "bad_url_hints": []}},
    )
    session.commit()
    assert row.local_path is None
    assert row.screen_status == "rejected"
    assert shared.is_file()
```

- [x] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_article_image_delete.py tests/test_image_content_dedupe.py -v`

Expected: FAIL。第二行还在时文件已被删掉，或硬拒绝删掉了共用文件。

- [x] **Step 3: Write minimal implementation**

```python
def resolved_path_shared(session, local_path: str | None, *, exclude_id: str | None) -> bool:
    from src.db.models.ingestion import ArticleImage
    from src.utils.paths import resolve_local_asset_path

    target = resolve_local_asset_path(local_path) if local_path else None
    if target is None:
        return False
    target = target.resolve()
    rows = session.query(ArticleImage).filter(ArticleImage.local_path.isnot(None))
    if exclude_id:
        rows = rows.filter(ArticleImage.id != exclude_id)
    for row in rows:
        other = resolve_local_asset_path(row.local_path)
        if other is not None and other.resolve() == target:
            return True
    return False
```

`delete_article_image` 在 `_delete_local_image_files` 之前调用它。为 true 时不删文件，也不删去水印产物，`deleted_files` 为空列表。

`apply_intake_to_article_image_row` 在硬拒绝时：

```python
from sqlalchemy.orm import object_session

session = object_session(row)
shared = session is not None and resolved_path_shared(session, row.local_path, exclude_id=row.id)
if not shared:
    apply_hard_reject_file_delete(row.local_path, result)
row.screen_status = "rejected"
row.download_status = "rejected"
row.local_path = None
```

`process_post_download_intake` 仍直接删除刚下载的新文件。它还没有行指向。

- [x] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_article_image_delete.py tests/test_image_content_dedupe.py tests/test_image_intake.py -v`

Expected: PASS。

- [x] **Step 5: Commit**

```powershell
git add services/ingestion/image_content_dedupe.py services/ingestion/article_image_delete.py services/ingestion/image_intake.py tests/test_article_image_delete.py tests/test_image_content_dedupe.py
git commit -m "还有别的配图行指向同一文件时，不删文件。"
```

---

### Task 6: 接进下载和重抓

**Files:**
- Modify: `services/ingestion/asset_downloader.py`（`download_image` 增加 `reserved_paths`）
- Modify: `services/ingestion/image_content_dedupe.py`（本批网址、引用路径、清目录）
- Modify: `services/ingestion/article_video_intake.py`
- Modify: `services/ingestion/orchestrator.py`
- Test: `tests/test_image_content_dedupe.py`、`tests/test_asset_downloader_reserved.py`

**Interfaces:**
- Consumes: `settle_downloaded_image`、`ImageCandidate`、`resolved_path_shared`
- Produces:
  - `batch_has_same_url(url: str, batch: list[ImageCandidate]) -> bool`，只用 `normalize_image_url`
  - `candidate_from_record(article_id: str, record: dict) -> ImageCandidate | None`，仅 `screen_status == "passed"` 且已有 `content_sha256` 和 `local_path`
  - `referenced_image_paths(session, *, exclude_article_id: str | None = None) -> set[Path]`
  - `unlink_unreferenced_files(images_dir: Path, referenced: set[Path]) -> None`
  - `download_image(..., reserved_paths: set[Path] | None = None)`。目标路径解析后落在 `reserved_paths` 里时，改用 `img_{index:03d}_{n}{ext}`，不覆盖。

`_download_article_images` 增加 `session`、`article_id`、`reserved_paths`。`ingest_url` 和 `recrawl_article` 都传入 `self.session`。两处 `ArticleImage(...)` 都写入 `content_sha256`、`image_dhash`、`linked_image_id`。不读、不写 `ImageRelevanceEvaluation`。

- [x] **Step 1: Write the failing test**

创建 `tests/test_asset_downloader_reserved.py`：

```python
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from services.ingestion.asset_downloader import download_image


def test_download_does_not_overwrite_a_reserved_path(tmp_path: Path):
    kept = tmp_path / "img_001.jpg"
    Image.new("RGB", (640, 360), color="blue").save(kept, quality=90)
    original = kept.read_bytes()
    with patch(
        "services.ingestion.asset_downloader._fetch_image_bytes",
        return_value=(original, "image/jpeg", ""),
    ):
        result = download_image(
            "https://cdn.example/new.jpg",
            tmp_path,
            index=1,
            reserved_paths={kept.resolve()},
        )
    assert result["success"] is True
    assert result["sha256"]
    assert not result["local_path"].endswith("img_001.jpg")
    assert kept.read_bytes() == original
```

`tests/test_image_content_dedupe.py` 追加：

```python
def test_unlink_skips_referenced_file_and_keeps_content_store(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    images = tmp_path / "data" / "ingested" / "src" / "new" / "images"
    shared = images / "img_001.jpg"
    loose = images / "img_002.jpg"
    _jpeg(shared, (1, 1, 1))
    _jpeg(loose, (2, 2, 2))
    store = tmp_path / "data" / "image-store" / "ab" / "abcd.jpg"
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_bytes(b"store")
    session.add(
        ArticleImage(
            id="keep",
            article_id="old",
            original_url="https://cdn.example/shared.jpg",
            local_path=path_relative_to_data(shared),
            download_status="ok",
            screen_status="passed",
            content_sha256="abc",
        )
    )
    session.commit()
    referenced = referenced_image_paths(session, exclude_article_id="new")
    unlink_unreferenced_files(images, referenced)
    assert shared.is_file()
    assert not loose.is_file()
    assert store.is_file()


def test_batch_url_skip_ignores_other_article_query_string():
    batch = [
        ImageCandidate(
            image_id=None,
            article_id="new",
            original_url="https://cdn.example/a.jpg?x=1",
            local_path="data/ingested/a.jpg",
            content_sha256="abc",
            image_dhash=None,
            linked_image_id=None,
        )
    ]
    assert batch_has_same_url("https://cdn.example/a.jpg?x=2", batch) is True
    assert batch_has_same_url("https://cdn.example/b.jpg", batch) is False


def test_embedded_frame_uses_settle_and_links(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data
    from services.ingestion.article_video_intake import intake_embedded_videos

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "still.jpg"
    _jpeg(original, (8, 8, 8))
    session.add(
        ArticleImage(
            id="still",
            article_id="old",
            original_url="https://cdn.example/still.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    video = tmp_path / "data" / "videos" / "v.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"placeholder")
    frame = tmp_path / "data" / "ingested" / "src" / "new" / "images" / "v1_frame_01.jpg"
    frame.parent.mkdir(parents=True, exist_ok=True)
    frame.write_bytes(original.read_bytes())
    monkeypatch.setattr(
        "services.ingestion.article_video_intake.download_article_video",
        lambda *args, **kwargs: {"success": True, "local_path": "data/videos/v.mp4"},
    )
    monkeypatch.setattr(
        "services.ingestion.article_video_intake.extract_video_frame_paths",
        lambda *args, **kwargs: [frame],
    )
    records = intake_embedded_videos(
        ["https://cdn.example/clip.mp4"],
        images_dir=frame.parent,
        referer="https://cdn.example/page",
        start_sort_order=0,
        session=session,
        article_id="new",
        batch=[],
    )
    assert len(records) == 1
    assert records[0]["screen_reason"] == "linked_duplicate"
    assert records[0]["linked_image_id"] == "still"
    assert not frame.is_file()
```

再读 `services/ingestion/orchestrator.py`，断言两处 `ArticleImage(` 的参数文本都包含 `content_sha256=image.get("content_sha256")`。用文件文本断言即可，避免把整次抓取拉起来。

- [x] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_asset_downloader_reserved.py tests/test_image_content_dedupe.py -v`

Expected: FAIL。`reserved_paths` 或清目录函数不存在。

- [x] **Step 3: Write minimal implementation**

`download_image` 在 `path.write_bytes` 之前，若 `path.resolve()` 属于 `reserved_paths`，改文件名再写。缺省 `reserved_paths=None`，现有调用不变。

`referenced_image_paths` 查询 `local_path` 非空、且 `article_id` 不是 `exclude_article_id` 的行，把 `resolve_local_asset_path` 的结果放进集合。`unlink_unreferenced_files` 只删除目录里解析后不在该集合中的文件。

`recrawl_article` 里现在是先清空 `images` 再 `ArticleImage.delete()`。改成：

```python
self.session.query(ArticleImage).filter_by(article_id=article_id).delete()
referenced = referenced_image_paths(self.session, exclude_article_id=article_id)
unlink_unreferenced_files(images_dir, referenced)
```

视频目录的清理保持原样。随后 `_download_article_images(..., session=self.session, article_id=article_id, reserved_paths=referenced)`。

`ingest_url` 没有旧行可删。调用前 `referenced = referenced_image_paths(self.session)`，同样传给下载。

`_download_article_images` 维护 `batch: list[ImageCandidate]`。每个图片 URL 先 `batch_has_same_url`，为真则 `continue`，不下载。下载成功后调用 `settle_downloaded_image`。返回 `None` 则不追加记录。否则 `update` 字段、追加，并把 `candidate_from_record` 的结果放进 `batch`。把 `result["sha256"]` 传给 `settle_downloaded_image`。

`intake_embedded_videos` 增加可选参数 `session=None`、`article_id=None`、`batch=None`、`reserved_paths=None`。抽帧输出路径若落在 `reserved_paths`，改成 `v{n}_frame_{idx:02d}_{k}.jpg` 再写。`session` 不为空时，每一帧走 `settle_downloaded_image`，`None` 不追加，留下的帧追加进同一个 `batch`。`session` 为空时保持现在只做初筛的行为。

两处构造 `ArticleImage` 时加上：

```python
content_sha256=image.get("content_sha256"),
image_dhash=image.get("image_dhash"),
linked_image_id=image.get("linked_image_id"),
```

- [x] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_asset_downloader_reserved.py tests/test_image_content_dedupe.py tests/test_ingestion_orchestrator.py -v`

Expected: PASS。现有编排器测试用假的 `local_path`，初筛会因文件不存在而拒绝，不会进链接。若它因为新参数失败，给 `download_image` 的假函数接收 `**kwargs`。

- [x] **Step 5: Commit**

```powershell
git add services/ingestion/asset_downloader.py services/ingestion/image_content_dedupe.py services/ingestion/article_video_intake.py services/ingestion/orchestrator.py tests/test_asset_downloader_reserved.py tests/test_image_content_dedupe.py tests/test_ingestion_orchestrator.py
git commit -m "重抓不再覆盖仍被使用的配图，新图链接已有原件。"
```

只添加测试里真的改过的文件。`test_ingestion_orchestrator.py` 没改就不要加。

---

### Task 7: 补填已有图的哈希

**Files:**
- Modify: `services/ingestion/image_content_dedupe.py`
- Create: `scripts/image_hash_backfill.py`
- Test: `tests/test_image_hash_backfill.py`

**Interfaces:**
- Consumes: `file_sha256`、`image_dhash`
- Produces: `backfill_image_hashes(session) -> dict`，键为 `updated`、`skipped_missing`、`sha_only`。脚本 `python scripts/image_hash_backfill.py` 调用 `init_db` 和这个函数。测试不要对开发者本机库执行脚本。

只处理 `download_status == "ok"`、`local_path` 非空、`screen_status` 为 `passed` 或 NULL，且两个哈希至少有一个为空的行。能读出字节就写 `content_sha256`。差异哈希失败则留空并计入 `sha_only`。不改 `local_path`、`linked_image_id`、`screen_status`。

- [x] **Step 1: Write the failing test**

```python
def test_backfill_writes_sha_for_readable_file_and_skips_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    good = tmp_path / "data" / "ingested" / "good.jpg"
    _jpeg(good, (3, 4, 5))
    missing = tmp_path / "data" / "ingested" / "gone.jpg"
    session.add(
        ArticleImage(
            id="good",
            article_id="old",
            original_url="https://cdn.example/good.jpg",
            local_path=path_relative_to_data(good),
            download_status="ok",
            screen_status=None,
        )
    )
    session.add(
        ArticleImage(
            id="gone",
            article_id="old",
            original_url="https://cdn.example/gone.jpg",
            local_path=path_relative_to_data(missing),
            download_status="ok",
            screen_status="passed",
        )
    )
    session.add(
        ArticleImage(
            id="rejected",
            article_id="old",
            original_url="https://cdn.example/no.jpg",
            local_path=path_relative_to_data(good),
            download_status="ok",
            screen_status="rejected",
        )
    )
    session.commit()
    stats = backfill_image_hashes(session)
    assert stats["updated"] == 1
    assert stats["skipped_missing"] == 1
    row = session.get(ArticleImage, "good")
    assert row.content_sha256 == file_sha256(good)
    assert row.image_dhash == image_dhash(good)
    assert row.screen_status is None
    assert row.linked_image_id is None
    assert session.get(ArticleImage, "rejected").content_sha256 is None
    again = backfill_image_hashes(session)
    assert again["updated"] == 0
```

把 `_session`、`_jpeg`、`file_sha256`、`image_dhash` 的导入放在这个测试文件里，或者从 `tests/test_image_content_dedupe.py` 不共享私有函数，在本文件写一份同样的 `_session`。不要为了复用去改 Task 4 的测试结构。

另加一个无法做差异哈希、但字节可读的文件：写一个空后缀的二进制文件 `note.bin`，内容是 `b"not-an-image"`。`content_sha256` 被写入，`image_dhash` 仍为 `None`，`sha_only == 1`。`local_path` 不变。

- [x] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_image_hash_backfill.py -v`

Expected: FAIL。`backfill_image_hashes` 不存在。

- [x] **Step 3: Write minimal implementation**

在 `image_content_dedupe.py` 实现 `backfill_image_hashes`。文件不存在或 `file_sha256` 返回 `None` 时计入 `skipped_missing`，不写列。成功则 `updated += 1`。`image_dhash` 返回 `None` 时计入 `sha_only`。最后 `session.commit()` 并返回字典。

`scripts/image_hash_backfill.py` 把仓库根目录加入 `sys.path`，调用 `init_db()`，取 session，打印 `backfill_image_hashes` 的字典，关闭 session。不要在导入时连接数据库。

- [x] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_image_hash_backfill.py tests/test_image_content_dedupe.py tests/test_image_fingerprint.py tests/test_article_image_hash_schema.py tests/test_article_image_delete.py tests/test_asset_downloader_reserved.py -v`

Expected: PASS。不要运行 `python scripts/image_hash_backfill.py`，那会补本机 PostgreSQL。

- [x] **Step 5: Commit**

```powershell
git add services/ingestion/image_content_dedupe.py scripts/image_hash_backfill.py tests/test_image_hash_backfill.py
git commit -m "给已经留下的配图补写 SHA-256 和差异哈希。"
```

补填命令留到用户明确要求对本机库执行时再跑。这版计划不包含启动时自动补填，也不包含安装包。
