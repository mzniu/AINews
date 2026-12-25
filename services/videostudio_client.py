"""Client for the VideoStudio reference-to-video API.

The human-facing page is https://videostudio.alading.tech/api.
Requests go to https://videostudio.alading.tech/v1 and send X-API-Key.
"""
from __future__ import annotations

import mimetypes
import os
import time
from pathlib import Path
from typing import Any

import requests

DEFAULT_BASE_URL = "https://videostudio.alading.tech"
FAST_WORKFLOW = "minimax_h3_r2v_v5_fast"
FAST_PROMPT_FIELD = "664:prompt"
FAST_DURATION_FIELD = "132:value"
FAST_WIDTH_FIELD = "665:自定义宽"
FAST_HEIGHT_FIELD = "665:自定义高"
FAST_IMAGE_FIELD = "137:image"
_TERMINAL_FAILURES = {"failed", "cancelled", "rejected"}


class VideoStudioError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def normalize_base_url(url: str | None) -> str:
    base = (url or "").strip().rstrip("/")
    if base.endswith("/api"):
        base = base[: -len("/api")]
    return base or DEFAULT_BASE_URL


def client_from_env(session: Any = None) -> "VideoStudioClient":
    return VideoStudioClient(
        api_key=os.getenv("VIDEOSTUDIO_API_KEY", ""),
        base_url=os.getenv("VIDEOSTUDIO_BASE_URL", DEFAULT_BASE_URL),
        session=session,
    )


class VideoStudioClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        session: Any = None,
        timeout: float = 60,
    ):
        key = (api_key or "").strip()
        if not key:
            raise VideoStudioError("未配置 VIDEOSTUDIO_API_KEY")
        self.api_key = key
        self.base_url = normalize_base_url(base_url)
        self.timeout = timeout
        self._session = session if session is not None else requests.Session()

    def health(self) -> dict[str, Any]:
        return self._json(self._get("/v1/health"))

    def upload_file(self, path: str | Path, *, name: str | None = None) -> dict[str, Any]:
        source = Path(path)
        filename = name or source.name
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        with source.open("rb") as handle:
            response = self._session.post(
                self._url("/v1/files"),
                headers=self._headers(),
                files={"file": (filename, handle, mime)},
                timeout=self.timeout,
            )
        return self._json(response)

    def optimize_prompt(
        self,
        prompt: str,
        *,
        duration: int = 15,
        files: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"prompt": prompt, "duration": duration}
        if files is not None:
            body["files"] = files
        return self._json(self._post("/v1/prompts/optimize", json=body))

    def create_job(
        self,
        workflow: str,
        *,
        params: dict[str, Any] | None = None,
        files: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"workflow": workflow}
        if params:
            body["params"] = params
        if files:
            body["files"] = files
        return self._json(self._post("/v1/jobs", json=body))

    def get_job(self, job_id: str) -> dict[str, Any]:
        return self._json(self._get(f"/v1/jobs/{job_id}"))

    def wait(self, job_id: str, *, timeout: float = 900, interval: float = 5) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            detail = self.get_job(job_id)
            status = str(detail.get("status") or "")
            if status == "done":
                return detail
            if status in _TERMINAL_FAILURES:
                raise VideoStudioError(str(detail.get("error") or status))
            if time.monotonic() >= deadline:
                raise VideoStudioError(f"任务超时: {job_id}")
            time.sleep(interval)

    def download_media(self, job_id: str, dest: str | Path) -> Path:
        response = self._session.get(
            self._url(f"/v1/jobs/{job_id}/media"),
            headers=self._headers(),
            params={"download": "true"},
            timeout=self.timeout,
            stream=True,
        )
        self._check(response)
        target = Path(dest)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=256 * 1024):
                if chunk:
                    handle.write(chunk)
        return target

    def generate_from_image(
        self,
        image_path: str | Path,
        prompt: str,
        dest: str | Path,
        *,
        duration: int = 10,
        width: int | None = None,
        height: int | None = None,
        optimize: bool = True,
        workflow: str = FAST_WORKFLOW,
        timeout: float = 900,
        interval: float = 5,
    ) -> dict[str, Any]:
        uploaded = self.upload_file(image_path)
        files = {FAST_IMAGE_FIELD: str(uploaded["name"])}
        text = prompt
        if optimize:
            text = str(self.optimize_prompt(prompt, duration=duration, files=files)["prompt"])
        params: dict[str, Any] = {
            FAST_PROMPT_FIELD: text,
            FAST_DURATION_FIELD: duration,
        }
        if width is not None:
            params[FAST_WIDTH_FIELD] = width
        if height is not None:
            params[FAST_HEIGHT_FIELD] = height
        created = self.create_job(workflow, params=params, files=files)
        detail = self.wait(str(created["job_id"]), timeout=timeout, interval=interval)
        output = self.download_media(str(created["job_id"]), dest)
        return {
            **detail,
            "job_id": created["job_id"],
            "prompt": text,
            "output_path": str(output),
        }

    def _get(self, path: str, **kwargs: Any) -> Any:
        return self._session.get(
            self._url(path),
            headers=self._headers(),
            timeout=self.timeout,
            **kwargs,
        )

    def _post(self, path: str, **kwargs: Any) -> Any:
        return self._session.post(
            self._url(path),
            headers=self._headers(),
            timeout=self.timeout,
            **kwargs,
        )

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    def _headers(self) -> dict[str, str]:
        return {"X-API-Key": self.api_key}

    def _json(self, response: Any) -> dict[str, Any]:
        self._check(response)
        payload = response.json()
        if not isinstance(payload, dict):
            raise VideoStudioError("接口返回的不是 JSON 对象", status_code=response.status_code)
        return payload

    def _check(self, response: Any) -> None:
        if response.ok:
            return
        payload = None
        try:
            payload = response.json()
        except ValueError:
            payload = None
        raise VideoStudioError(
            _error_message(payload, getattr(response, "text", "") or "", response.status_code),
            status_code=response.status_code,
        )


def _error_message(payload: Any, text: str, status_code: int) -> str:
    if isinstance(payload, dict):
        detail = payload.get("detail")
        if isinstance(detail, str) and detail.strip():
            return detail
        if isinstance(detail, list) and detail:
            first = detail[0]
            if isinstance(first, dict) and first.get("msg"):
                return str(first["msg"])
            return str(first)
        message = payload.get("message")
        if isinstance(message, str) and message.strip():
            return message
    snippet = (text or "").strip()
    return snippet[:300] or f"HTTP {status_code}"
