"""Standalone local-VL backfill for unevaluated article images.

Does not change AINews runtime config. Writes into image_relevance_evaluations
so the existing library/selection UI can read the scores.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_DATA_DIR = Path(os.environ.get("AINEWS_DATA_DIR") or r"C:\Users\aindy\AppData\Roaming\AINews")
os.environ.setdefault("AINEWS_DATA_DIR", str(DEFAULT_DATA_DIR))
os.environ.setdefault("AINEWS_RESOURCE_DIR", str(ROOT))
os.environ.setdefault(
    "INGESTION_DATABASE_URL",
    "postgresql+psycopg://ainews@127.0.0.1:55432/ainews",
)

from openai import OpenAI
from sqlalchemy import and_, case, nullslast
from sqlalchemy.exc import OperationalError

from services.ingestion.image_score_service import (
    _load_cached_results,
    _persist_evaluations,
)
from services.ingestion.image_score_vl import (
    _build_prompt,
    _encode_image_data_url,
    _parse_vl_response,
)
from services.ingestion.image_scorer import (
    ImageScoreResult,
    ScorableImage,
    compute_final_score,
    compute_media_bonuses,
    load_image_scoring_config,
    prefilter_image,
    rank_evaluations,
    _image_dimensions,
)
from services.ingestion.spread_eval.geometry import extract_geometry
from services.ingestion.spread_eval.types import GeometryDigest
from src.db.engine import get_session_factory
from src.db.models.ingestion import ArticleImage, ImageRelevanceEvaluation, IngestedArticle
from src.utils.paths import resolve_local_asset_path

LOCAL_PROFILE_ID = "local_qwen4_35b_a3b_compact"
_SKIPPED_EMBED = False


def _dispose_db_pool() -> None:
    try:
        from src.db.engine import get_engine

        get_engine().dispose()
    except Exception:
        pass


def _retry_db(fn, *, attempts: int = 12, delay: float = 8.0):
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except OperationalError as exc:
            last = exc
            print(f"DB retry {i + 1}/{attempts}: {exc}", flush=True)
            _dispose_db_pool()
            time.sleep(delay * (i + 1))
    assert last is not None
    raise last


def _disable_embedding_side_effect() -> None:
    global _SKIPPED_EMBED
    if _SKIPPED_EMBED:
        return
    try:
        import services.ingestion.image_search.embed_queue as embed_queue

        embed_queue.process_pending_embeddings = lambda *args, **kwargs: {"processed": 0}
    except Exception:
        pass
    _SKIPPED_EMBED = True


@dataclass
class WorkItem:
    image: ArticleImage
    article: IngestedArticle
    local_file: Path
    sha256: str
    kind: str  # prefilter_d | reuse | vl
    prefilter: Any = None
    reused_from: ImageScoreResult | None = None


def _keywords(article: IngestedArticle) -> list[str]:
    try:
        data = json.loads(article.keywords_json or "[]")
        return [str(x) for x in data] if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def _scorable(image: ArticleImage) -> ScorableImage:
    return ScorableImage(
        source_type="article_image",
        source_id=image.id,
        original_url=image.original_url or "",
        local_path=image.local_path,
        sort_order=int(image.sort_order or 0),
        origin=image.origin or "article_body",
        download_status=image.download_status or "ok",
    )


def _clone_result(src: ImageScoreResult, image: ArticleImage, *, reused_from: str) -> ImageScoreResult:
    breakdown = copy.deepcopy(src.breakdown) if src.breakdown else {}
    breakdown["reused_from"] = reused_from
    breakdown["reused_sha256"] = image.content_sha256
    return ImageScoreResult(
        source_type="article_image",
        source_id=image.id,
        original_url=image.original_url or "",
        local_path=image.local_path,
        total=float(src.total or 0),
        grade=str(src.grade or "D"),
        sort_order=int(image.sort_order or 0),
        origin=image.origin or "article_body",
        caption=src.caption,
        content_description=src.content_description,
        verdict=src.verdict,
        breakdown=breakdown,
        width=src.width,
        height=src.height,
        is_animated=src.is_animated,
    )


def _result_from_eval_row(row: ImageRelevanceEvaluation, image: ArticleImage) -> ImageScoreResult:
    breakdown = None
    if row.breakdown_json:
        try:
            breakdown = json.loads(row.breakdown_json)
        except json.JSONDecodeError:
            breakdown = None
    src = ImageScoreResult(
        source_type="article_image",
        source_id=row.source_id,
        original_url=row.original_url or "",
        local_path=row.local_path,
        total=float(row.relevance_score or 0),
        grade=str(row.relevance_grade or "D"),
        caption=row.caption,
        content_description=row.content_description,
        verdict=row.verdict,
        breakdown=breakdown,
    )
    return _clone_result(src, image, reused_from=row.source_id)


def _lookup_sha_eval(session, sha256: str) -> ImageRelevanceEvaluation | None:
    if not sha256:
        return None
    return (
        session.query(ImageRelevanceEvaluation)
        .join(
            ArticleImage,
            and_(
                ArticleImage.id == ImageRelevanceEvaluation.source_id,
                ImageRelevanceEvaluation.source_type == "article_image",
            ),
        )
        .filter(ArticleImage.content_sha256 == sha256)
        .filter(ImageRelevanceEvaluation.relevance_score.isnot(None))
        .filter(ImageRelevanceEvaluation.error_message.is_(None))
        .order_by(
            case((ImageRelevanceEvaluation.scorer_version == "2.0", 0), else_=1),
            ImageRelevanceEvaluation.scored_at.desc().nullslast(),
        )
        .first()
    )


def _failed_result(image: ArticleImage, err: str) -> ImageScoreResult:
    return ImageScoreResult(
        source_type="article_image",
        source_id=image.id,
        original_url=image.original_url or "",
        local_path=image.local_path,
        total=20,
        grade="D",
        sort_order=int(image.sort_order or 0),
        origin=image.origin or "article_body",
        verdict="本地VL失败，跳过",
        breakdown={"vl_error": err[:500], "local_vl_skip": True},
    )


def _forced_d(image: ArticleImage, pre) -> ImageScoreResult:
    return ImageScoreResult(
        source_type="article_image",
        source_id=image.id,
        original_url=image.original_url or "",
        local_path=image.local_path,
        total=float(pre.forced_score or 20),
        grade=pre.forced_grade or "D",
        sort_order=int(image.sort_order or 0),
        origin=image.origin or "article_body",
        breakdown={"prefilter": True, "penalties": pre.base_penalties, "local_vl_skip": True},
    )


def call_local_vl(
    *,
    client: OpenAI,
    model: str,
    article: IngestedArticle,
    image: ArticleImage,
    local_file: Path,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    vl_cfg = cfg.get("vl") or {}
    max_edge_px = int(vl_cfg.get("max_edge_px", 960))
    max_tokens = int(vl_cfg.get("max_tokens_per_image", 2200))
    excerpt = (article.content_text or article.summary or "")[: int(vl_cfg.get("content_excerpt_chars", 800))]
    try:
        digest = extract_geometry(local_file)
    except Exception:
        digest = GeometryDigest()
    prompt = _build_prompt(
        article_title=article.title or "",
        article_summary=article.summary,
        keywords=_keywords(article),
        content_excerpt=excerpt,
        image_ids=[image.id],
        geometry_by_id={image.id: digest.to_dict()},
    ) + "\n\n必须只输出一个 JSON 对象，不要 markdown，不要思考过程。"
    content = [
        {"type": "text", "text": prompt},
        {"type": "text", "text": f"图片 ID: {image.id}"},
        {
            "type": "image_url",
            "image_url": {"url": _encode_image_data_url(local_file, max_edge_px=max_edge_px)},
        },
    ]
    timeout_sec = int(vl_cfg.get("_local_timeout_sec") or vl_cfg.get("single_timeout_sec") or 180)
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": content}],
        max_tokens=max(max_tokens, 2200),
        temperature=0.2,
        timeout=timeout_sec,
        extra_body={
            "enable_thinking": False,
            "chat_template_kwargs": {"enable_thinking": False, "reasoning_effort": "low"},
        },
    )
    raw = (response.choices[0].message.content or "") if response.choices else ""
    parsed = _parse_vl_response(raw, expected_ids=[image.id])
    if not parsed:
        raise RuntimeError(f"VL JSON parse failed: {raw[:240]}")
    payload = parsed[0]
    img_w, img_h = _image_dimensions(local_file)
    media_bonuses = compute_media_bonuses(local_file, config=cfg)
    scored = compute_final_score(
        payload,
        extra_penalties=[],
        extra_bonuses=media_bonuses,
        width=img_w,
        height=img_h,
        config=cfg,
        geometry=digest,
    )
    scored.source_type = "article_image"
    scored.source_id = image.id
    scored.original_url = image.original_url or ""
    scored.local_path = image.local_path
    scored.sort_order = int(image.sort_order or 0)
    scored.origin = image.origin or "article_body"
    scored.is_animated = bool(media_bonuses) or bool((scored.breakdown or {}).get("is_animated"))
    return {"result": scored, "digest": digest}


def persist_one(
    session,
    article: IngestedArticle,
    scored: ImageScoreResult,
    *,
    scorer_version: str,
    error_message: str | None = None,
) -> None:
    _disable_embedding_side_effect()
    existing = [
        item
        for item in _load_cached_results(session, article.id)
        if not (item.source_type == scored.source_type and item.source_id == scored.source_id)
    ]
    ranked = rank_evaluations(existing + [scored])
    _persist_evaluations(
        session,
        article,
        ranked,
        scorer_version=scorer_version,
        vision_profile_id=LOCAL_PROFILE_ID,
        update_score_keys={(scored.source_type, scored.source_id)},
        prune_missing=False,
    )
    if error_message:
        row = (
            session.query(ImageRelevanceEvaluation)
            .filter_by(
                article_id=article.id,
                source_type=scored.source_type,
                source_id=scored.source_id,
            )
            .one()
        )
        row.error_message = error_message[:1000]
    session.commit()


def collect_work(session, *, limit: int, cfg: dict[str, Any]) -> list[WorkItem]:
    query = (
        session.query(ArticleImage, IngestedArticle)
        .join(IngestedArticle, IngestedArticle.id == ArticleImage.article_id)
        .outerjoin(
            ImageRelevanceEvaluation,
            and_(
                ImageRelevanceEvaluation.source_id == ArticleImage.id,
                ImageRelevanceEvaluation.source_type == "article_image",
            ),
        )
        .filter(ArticleImage.download_status == "ok")
        .filter(ArticleImage.local_path.isnot(None))
        .filter(ArticleImage.local_path != "")
        .filter(ImageRelevanceEvaluation.id.is_(None))
        .order_by(nullslast(IngestedArticle.published_at.desc()), ArticleImage.sort_order)
    )
    items: list[WorkItem] = []
    reusable: dict[str, ImageScoreResult] = {}
    pending_vl_shas: set[str] = set()
    for image, article in query.yield_per(200):
        if len(items) >= limit:
            break
        local_file = resolve_local_asset_path(image.local_path)
        if local_file is None or not local_file.exists():
            continue
        pre = prefilter_image(_scorable(image), local_file=local_file, config=cfg)
        if pre.skip:
            continue
        sha = (image.content_sha256 or "").strip()
        if pre.skip_vl and pre.forced_grade:
            items.append(
                WorkItem(image=image, article=article, local_file=local_file, sha256=sha, kind="prefilter_d", prefilter=pre)
            )
            continue
        if sha and sha in reusable:
            items.append(
                WorkItem(
                    image=image,
                    article=article,
                    local_file=local_file,
                    sha256=sha,
                    kind="reuse",
                    reused_from=_clone_result(reusable[sha], image, reused_from=reusable[sha].source_id),
                )
            )
            continue
        if sha and sha in pending_vl_shas:
            items.append(
                WorkItem(image=image, article=article, local_file=local_file, sha256=sha, kind="reuse")
            )
            continue
        existing = _lookup_sha_eval(session, sha) if sha else None
        if existing is not None:
            reused = _result_from_eval_row(existing, image)
            reusable[sha] = reused
            items.append(
                WorkItem(
                    image=image,
                    article=article,
                    local_file=local_file,
                    sha256=sha,
                    kind="reuse",
                    reused_from=reused,
                )
            )
            continue
        items.append(WorkItem(image=image, article=article, local_file=local_file, sha256=sha, kind="vl"))
        if sha:
            pending_vl_shas.add(sha)
    return items


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Backfill unevaluated images with a local OpenAI-compatible VL")
    parser.add_argument("--limit", type=int, default=100, help="How many unevaluated images to persist this run")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--waves", type=int, default=1, help="Repeat this many batches")
    parser.add_argument("--pause-sec", type=int, default=120, help="Rest between waves")
    parser.add_argument("--timeout", type=int, default=180, help="Per-image VL timeout seconds")
    parser.add_argument("--base-url", default="http://192.168.31.248:8080/v1")
    parser.add_argument("--model", default="Qwen4-35B-A3B-Compact.strata")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--log-file", help="Append UTF-8 logs here in addition to stdout")
    args = parser.parse_args()
    if args.log_file:
        log_path = Path(args.log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_handle = open(log_path, "a", encoding="utf-8")

        class _Tee:
            def __init__(self, stream):
                self.stream = stream

            def write(self, data: str) -> int:
                self.stream.write(data)
                log_handle.write(data)
                log_handle.flush()
                return len(data)

            def flush(self) -> None:
                self.stream.flush()
                log_handle.flush()

        sys.stdout = _Tee(sys.stdout)
        sys.stderr = _Tee(sys.stderr)

    cfg = load_image_scoring_config()
    cfg.setdefault("vl", {})
    cfg["vl"]["_local_timeout_sec"] = max(60, int(args.timeout))
    scorer_version = str(cfg.get("scorer_version") or "2.0")
    factory = get_session_factory()
    waves = max(1, args.waves)
    print(
        f"Local VL backfill waves={waves} limit={args.limit} workers={args.workers} "
        f"timeout={args.timeout}s pause={args.pause_sec}s model={args.model} {args.base_url}",
        flush=True,
    )

    worst = 0
    for wave in range(1, waves + 1):
        print(f"===== WAVE {wave}/{waves} {time.strftime('%Y-%m-%d %H:%M:%S')} =====", flush=True)
        try:
            code = run_wave(args, cfg, scorer_version, factory)
        except Exception as exc:
            print(f"WAVE {wave}/{waves} crashed: {exc}", flush=True)
            _dispose_db_pool()
            extra = max(60, int(args.pause_sec) * 6)
            print(f"Recovering, rest {extra}s then continue...", flush=True)
            time.sleep(extra)
            worst = max(worst, 1)
            continue
        worst = max(worst, code)
        if code == 2:
            print("No more unevaluated images, stopping.", flush=True)
            break
        if wave < waves and not args.dry_run:
            print(f"Resting {args.pause_sec}s before next wave...", flush=True)
            time.sleep(max(0, args.pause_sec))
    return worst


def run_wave(args, cfg: dict[str, Any], scorer_version: str, factory) -> int:
    def _collect():
        with factory() as session:
            print("Collecting unevaluated images...", flush=True)
            items = collect_work(session, limit=max(1, args.limit), cfg=cfg)
            session.expunge_all()
            return items

    work = _retry_db(_collect)

    counts = {"prefilter_d": 0, "reuse": 0, "vl": 0}
    for item in work:
        counts[item.kind] = counts.get(item.kind, 0) + 1
    print(
        f"Queued {len(work)} images: vl={counts['vl']} reuse={counts['reuse']} "
        f"prefilter_d={counts['prefilter_d']} dry_run={args.dry_run}",
        flush=True,
    )
    if not work:
        print("Queued 0 images.", flush=True)
        return 2
    if args.dry_run:
        return 0

    client = OpenAI(api_key="local", base_url=args.base_url.rstrip("/"))
    sha_lock = threading.Lock()
    sha_results: dict[str, ImageScoreResult] = {}
    stats = {"ok": 0, "fail": 0, "vl_s": 0.0}
    stats_lock = threading.Lock()

    def persist_result(
        article: IngestedArticle,
        scored: ImageScoreResult,
        error_message: str | None = None,
    ) -> bool:
        def _write():
            with factory() as session:
                fresh = session.get(IngestedArticle, article.id)
                if fresh is None:
                    raise RuntimeError(f"article missing: {article.id}")
                persist_one(
                    session,
                    fresh,
                    scored,
                    scorer_version=scorer_version,
                    error_message=error_message,
                )

        try:
            _retry_db(_write)
            return True
        except Exception as exc:
            print(f"PERSIST FAIL {scored.source_id}: {exc}", flush=True)
            return False

    def run_vl(item: WorkItem) -> tuple[WorkItem, ImageScoreResult | None, str | None]:
        try:
            t0 = time.time()
            payload = call_local_vl(
                client=client,
                model=args.model,
                article=item.article,
                image=item.image,
                local_file=item.local_file,
                cfg=cfg,
            )
            scored = payload["result"]
            elapsed = time.time() - t0
            with stats_lock:
                stats["vl_s"] += elapsed
            if item.sha256:
                with sha_lock:
                    sha_results[item.sha256] = scored
            return item, scored, None
        except Exception as exc:
            return item, None, str(exc)

    # Instant paths first so SHA cache is ready before waiters.
    for item in work:
        if item.kind == "prefilter_d":
            scored = _forced_d(item.image, item.prefilter)
            saved = persist_result(item.article, scored)
            with stats_lock:
                stats["ok" if saved else "fail"] += 1
            print(f"D  {item.image.id} {item.article.title[:40]}", flush=True)
        elif item.kind == "reuse" and item.reused_from is not None:
            saved = persist_result(item.article, item.reused_from)
            if saved and item.sha256:
                with sha_lock:
                    sha_results[item.sha256] = item.reused_from
            with stats_lock:
                stats["ok" if saved else "fail"] += 1
            print(f"REUSE {item.image.id} <- {item.reused_from.source_id}", flush=True)

    vl_items = [item for item in work if item.kind == "vl"]
    pending_reuse = [item for item in work if item.kind == "reuse" and item.reused_from is None]

    workers = max(1, min(args.workers, len(vl_items) or 1))
    if vl_items:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(run_vl, item) for item in vl_items]
            for fut in as_completed(futures):
                item, scored, err = fut.result()
                title = (item.article.title or "")[:40]
                if err or scored is None:
                    persist_result(item.article, _failed_result(item.image, err or "vl failed"), error_message=err or "vl failed")
                    with stats_lock:
                        stats["fail"] += 1
                    print(f"FAIL {item.image.id} {title} {err}", flush=True)
                    continue
                saved = persist_result(item.article, scored)
                with stats_lock:
                    stats["ok" if saved else "fail"] += 1
                print(
                    f"VL  {item.image.id} {scored.grade} {scored.total:.0f} {title}",
                    flush=True,
                )

    for item in pending_reuse:
        src = sha_results.get(item.sha256)
        if src is None:
            err = f"missing sha {item.sha256[:12]}"
            persist_result(item.article, _failed_result(item.image, err), error_message=err)
            with stats_lock:
                stats["fail"] += 1
            print(f"FAIL reuse-wait {item.image.id} {err}", flush=True)
            continue
        saved = persist_result(item.article, _clone_result(src, item.image, reused_from=src.source_id))
        with stats_lock:
            stats["ok" if saved else "fail"] += 1
        print(f"REUSE {item.image.id} <- {src.source_id}", flush=True)

    avg = (stats["vl_s"] / counts["vl"]) if counts["vl"] else 0
    print(
        f"Done ok={stats['ok']} fail={stats['fail']} vl={counts['vl']} "
        f"avg_vl_s={avg:.1f} profile={LOCAL_PROFILE_ID}",
        flush=True,
    )
    return 1 if stats["fail"] else 0



if __name__ == "__main__":
    raise SystemExit(main())
