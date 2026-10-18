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
