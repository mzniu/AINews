"""Deleting a premium job removes only that job's files."""
from __future__ import annotations

import os
from pathlib import Path

from services.premium_video.cleanup import delete_job


class _Job:
    def __init__(self, job_id: str, video: str, audio: str):
        self.id = job_id
        self.video_path = video
        self.timeline_json = '{"lines": [{"audio_path": "%s", "avatar_path": ""}]}' % audio.replace("\\", "\\\\")


class _Session:
    def __init__(self):
        self.deleted = []
        self.messages = 0

    def query(self, _model):
        return self

    def filter_by(self, **_kwargs):
        return self

    def all(self):
        return []

    def delete(self, job=None):
        if job is None:
            self.messages += 1
            return
        self.deleted.append(job.id)


def test_delete_removes_job_files_and_keeps_a_shared_junction(tmp_path, monkeypatch):
    data = tmp_path / "data"
    job_id = "job1"
    project = data / "premium-remotion" / job_id / "project"
    project.mkdir(parents=True)
    shared = tmp_path / "shared-modules"
    marker = shared / "keep.txt"
    marker.parent.mkdir()
    marker.write_text("shared", encoding="utf-8")
    link = project / "node_modules"
    if os.name == "nt":
        import subprocess

        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(shared)], check=True)
    else:
        link.symlink_to(shared, target_is_directory=True)
    (data / "premium-videos").mkdir()
    video = data / "premium-videos" / f"{job_id}.mp4"
    video.write_bytes(b"mp4")
    audio_dir = tmp_path / "temp" / "line-temp"
    audio_dir.mkdir(parents=True)
    audio = audio_dir / "line.mp3"
    audio.write_bytes(b"mp3")
    director = tmp_path / "roaming" / "AINews" / "premium-director" / job_id
    director.mkdir(parents=True)
    (director / "session.v4.jsonl").write_text("turn", encoding="utf-8")
    workspace = tmp_path / "temp" / f"premium-{job_id}-abcd"
    workspace.mkdir()
    (workspace / "drafts").mkdir()

    monkeypatch.setattr("src.utils.paths.get_data_dir", lambda: data)
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path / "temp"))
    monkeypatch.setattr("services.premium_video.remotion_studio.stop_studio", lambda _job_id: None)

    session = _Session()
    delete_job(session, _Job(job_id, str(video), str(audio)))

    assert session.deleted == [job_id]
    assert session.messages == 1
    assert not project.exists()
    assert marker.is_file()
    assert not video.exists()
    assert not audio_dir.exists()
    assert not director.exists()
    assert not workspace.exists()
