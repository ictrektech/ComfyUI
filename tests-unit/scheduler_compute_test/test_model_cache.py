import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import folder_paths
from comfy import model_cache


def model_projection(tmp_path, monkeypatch):
    models = tmp_path / "models"
    shared = tmp_path / "shared" / "model.safetensors"
    shared.parent.mkdir(parents=True)
    shared.write_bytes(b"weights")
    projection = models / "checkpoints" / "nested" / "model.safetensors"
    projection.parent.mkdir(parents=True)
    projection.symlink_to(shared)
    monkeypatch.setattr(folder_paths, "models_dir", str(models))
    monkeypatch.setitem(
        folder_paths.folder_names_and_paths,
        "checkpoints",
        ([str(models / "checkpoints")], folder_paths.supported_pt_extensions),
    )
    return projection, shared


def test_worker_model_cache_copies_shared_file_before_loading(tmp_path, monkeypatch):
    projection, shared = model_projection(tmp_path, monkeypatch)
    cache = tmp_path / "cache"
    monkeypatch.setenv("COMFYUI_MODEL_CACHE", str(cache))

    path = folder_paths.get_full_path("checkpoints", "nested/model.safetensors")

    cached = cache / "checkpoints" / "nested" / "model.safetensors"
    assert path == str(cached)
    assert cached.read_bytes() == b"weights"
    meta = json.loads(Path(cached).with_name(cached.name + ".meta.json").read_text())
    assert meta["size_bytes"] == len(b"weights")
    assert meta["fingerprint"] == model_cache.fingerprint(shared)
    assert meta["cache_fingerprint"] == model_cache.fingerprint(cached)
    assert len(meta["sha256"]) == 64
    assert not Path(str(cached) + ".part").exists()
    assert not Path(str(cached) + ".part.json").exists()

    shared.unlink()
    assert folder_paths.get_full_path("checkpoints", "nested/model.safetensors") == str(
        cached
    )


def test_model_cache_is_disabled_without_worker_setting(tmp_path, monkeypatch):
    projection, _ = model_projection(tmp_path, monkeypatch)
    monkeypatch.delenv("COMFYUI_MODEL_CACHE", raising=False)

    assert folder_paths.get_full_path("checkpoints", "nested/model.safetensors") == str(
        projection
    )


def test_model_cache_falls_back_to_shared_file_on_copy_error(
    tmp_path, monkeypatch, caplog
):
    projection, _ = model_projection(tmp_path, monkeypatch)
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "checkpoints").write_text("blocked")
    monkeypatch.setenv("COMFYUI_MODEL_CACHE", str(cache))

    assert folder_paths.get_full_path("checkpoints", "nested/model.safetensors") == str(
        projection
    )
    assert "Model cache copy failed" in caplog.text


def test_model_cache_resumes_partial_copy(tmp_path, monkeypatch):
    projection, shared = model_projection(tmp_path, monkeypatch)
    cache = tmp_path / "cache"
    monkeypatch.setenv("COMFYUI_MODEL_CACHE", str(cache))
    cached = cache / "checkpoints" / "nested" / "model.safetensors"
    part = Path(str(cached) + ".part")
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_bytes(shared.read_bytes()[:3])
    Path(str(cached) + ".part.json").write_text(
        json.dumps(
            {
                "source": str(shared.resolve()),
                "fingerprint": model_cache.fingerprint(shared),
                "size_bytes": shared.stat().st_size,
                "received_bytes": 3,
            }
        )
    )

    path = folder_paths.get_full_path("checkpoints", "nested/model.safetensors")

    assert path == str(cached)
    assert cached.read_bytes() == b"weights"
    assert not part.exists()
    assert not Path(str(cached) + ".part.json").exists()


def test_model_cache_uses_local_copy_until_deleted(tmp_path, monkeypatch):
    projection, shared = model_projection(tmp_path, monkeypatch)
    cache = tmp_path / "cache"
    monkeypatch.setenv("COMFYUI_MODEL_CACHE", str(cache))
    cached = cache / "checkpoints" / "nested" / "model.safetensors"
    folder_paths.get_full_path("checkpoints", "nested/model.safetensors")
    assert cached.read_bytes() == b"weights"

    shared.write_bytes(b"new weights")

    assert folder_paths.get_full_path("checkpoints", "nested/model.safetensors") == str(
        cached
    )
    assert cached.read_bytes() == b"weights"
    assert model_cache.delete_entry(
        str(cache), "checkpoints/nested/model.safetensors"
    ) == {"deleted": True}
    assert folder_paths.get_full_path("checkpoints", "nested/model.safetensors") == str(
        cached
    )
    assert cached.read_bytes() == b"new weights"


def test_model_cache_rejects_changed_cache_file(tmp_path, monkeypatch):
    projection, shared = model_projection(tmp_path, monkeypatch)
    cache = tmp_path / "cache"
    monkeypatch.setenv("COMFYUI_MODEL_CACHE", str(cache))
    cached = cache / "checkpoints" / "nested" / "model.safetensors"
    folder_paths.get_full_path("checkpoints", "nested/model.safetensors")
    assert cached.read_bytes() == b"weights"

    cached.write_bytes(b"corrupt")

    assert folder_paths.get_full_path("checkpoints", "nested/model.safetensors") == str(
        cached
    )
    assert cached.read_bytes() == b"weights"


def test_model_cache_requires_read_only_shared_source(tmp_path, monkeypatch):
    projection, shared = model_projection(tmp_path, monkeypatch)
    cache = tmp_path / "cache"
    monkeypatch.setenv("COMFYUI_MODEL_CACHE", str(cache))
    monkeypatch.setenv("COMFYUI_MODEL_CACHE_SOURCE", str(shared.parent))
    cached = cache / "checkpoints" / "nested" / "model.safetensors"

    assert folder_paths.get_full_path("checkpoints", "nested/model.safetensors") == str(
        projection
    )
    assert not cached.exists()

    real_statvfs = os.statvfs

    def read_only_statvfs(path):
        state = real_statvfs(path)
        if os.path.realpath(path) == os.path.realpath(shared.parent):
            return SimpleNamespace(
                f_flag=os.ST_RDONLY, f_bavail=state.f_bavail, f_frsize=state.f_frsize
            )
        return state

    monkeypatch.setattr(model_cache.os, "statvfs", read_only_statvfs)
    assert folder_paths.get_full_path("checkpoints", "nested/model.safetensors") == str(
        cached
    )


def test_model_cache_falls_back_when_disk_space_is_low(tmp_path, monkeypatch):
    projection, _ = model_projection(tmp_path, monkeypatch)
    cache = tmp_path / "cache"
    monkeypatch.setenv("COMFYUI_MODEL_CACHE", str(cache))
    monkeypatch.setattr(
        model_cache.shutil, "disk_usage", lambda _: SimpleNamespace(free=1)
    )

    assert folder_paths.get_full_path("checkpoints", "nested/model.safetensors") == str(
        projection
    )
    assert not (cache / "checkpoints" / "nested" / "model.safetensors").exists()


def test_model_cache_delete_rejects_symlink_parent(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    outside = tmp_path / "outside"
    outside.mkdir()
    target = outside / "model.safetensors"
    target.write_bytes(b"x")
    (cache / "checkpoints").parent.mkdir(parents=True)
    (cache / "checkpoints").symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError):
        model_cache.delete_entry(str(cache), "checkpoints/model.safetensors")
    assert target.exists()


def test_model_cache_lists_and_deletes_entries(tmp_path, monkeypatch):
    projection, shared = model_projection(tmp_path, monkeypatch)
    cache = tmp_path / "cache"
    monkeypatch.setenv("COMFYUI_MODEL_CACHE", str(cache))
    folder_paths.get_full_path("checkpoints", "nested/model.safetensors")
    cached = cache / "checkpoints" / "nested" / "model.safetensors"

    listed = model_cache.list_entries(str(cache))
    assert listed["total_bytes"] == len(b"weights")
    assert len(listed["items"]) == 1
    entry = listed["items"][0]
    assert entry["path"] == "checkpoints/nested/model.safetensors"
    assert entry["cached"] is True
    assert entry["size_bytes"] == len(b"weights")

    assert model_cache.delete_entry(str(cache), entry["path"]) == {"deleted": True}
    assert not cached.exists()
    assert not Path(str(cached) + ".meta.json").exists()
    assert model_cache.list_entries(str(cache))["items"] == []


@pytest.mark.asyncio
async def test_worker_cache_routes_require_auth_and_manage_entries(
    tmp_path, monkeypatch
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    cache = workspace / "model-cache" / "checkpoints" / "model.safetensors"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"weights")
    model_cache._write_json(
        str(cache) + ".meta.json",
        {
            "source": "shared/model.safetensors",
            "size_bytes": len(b"weights"),
            "fingerprint": [1, 2, 3, 4, 5],
            "cache_fingerprint": model_cache.fingerprint(cache),
            "sha256": "a" * 64,
        },
    )
    monkeypatch.setenv("VOS_USERINFO_URL", "http://127.0.0.1:1")
    from vos.gateway import compute

    monkeypatch.setattr(compute.cfg, "WORKER", {"drive_token": "d" * 64})
    monkeypatch.setattr(compute.cfg, "DATA", tmp_path / "data")
    monkeypatch.setattr(compute.cfg, "SHARED", tmp_path / "shared")
    token = "c" * 64
    monkeypatch.setenv(compute.scheduler.CHANNEL_ENV, token)

    class FakeGateway:
        def workspace(self, subject):
            return workspace, 20001

    app = web.Application()
    compute.add_compute(app, FakeGateway())
    async with TestClient(TestServer(app)) as client:
        response = await client.get("/scheduler/model-cache")
        assert response.status == 401
        headers = {"Authorization": "Bearer " + token}
        response = await client.get("/scheduler/model-cache", headers=headers)
        assert response.status == 200
        data = await response.json()
        assert data["total_bytes"] == len(b"weights")
        response = await client.delete(
            "/scheduler/model-cache/checkpoints/model.safetensors", headers=headers
        )
        assert response.status == 200
        assert await response.json() == {"deleted": True}
        assert not cache.exists()
