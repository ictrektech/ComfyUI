import pytest

pytest.importorskip("av")

import torch

from comfy_extras import nodes_scheduler_compute as compute
import folder_paths


def test_worker_graph_injects_inputs_and_captures_outputs():
    graph = {
        "5": {"class_type": "VAEEncode", "inputs": {"pixels": ["1", 0], "vae": ["2", 2]}},
        "2": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "model.safetensors"}},
    }
    bindings = [
        {"key": "in_0", "node": "5", "input": "pixels", "value": torch.zeros(1, 2, 2, 3)},
        {"key": "in_1", "node": "5", "input": "vae", "value": {"samples": torch.zeros(1, 4, 1, 1)}},
    ]
    worker, encoded, artifacts = compute.SchedulerSubgraphCompute._worker_graph(
        graph, bindings, [{"node": "5", "slot": 0}])
    assert len(encoded) == 2 and len(artifacts) == 1
    sources = [node for node in worker.values() if node["class_type"] == "SchedulerSubgraphInput"]
    assert len(sources) == 2
    assert worker["5"]["inputs"]["pixels"] == [
        next(key for key, node in worker.items() if node is sources[0]), 0]
    assert worker["5"]["inputs"]["vae"] == [
        next(key for key, node in worker.items() if node is sources[1]), 0]
    capture = next(node for node in worker.values() if node["class_type"] == "SchedulerSubgraphOutput")
    assert capture["inputs"]["value"] == ["5", 0]
    assert capture["inputs"]["file"] == artifacts[0]


def test_remote_value_rejects_unserializable_boundary_objects():
    assert compute.remote_value(3) == 3
    try:
        compute.remote_value(object())
    except ValueError as error:
        assert "cannot send" in str(error)
    else:
        raise AssertionError("boundary object was accepted")


def test_subgraph_input_and_output_round_trip_through_torch_files(tmp_path, monkeypatch):
    monkeypatch.setattr(folder_paths, "get_input_directory", lambda: str(tmp_path / "input"))
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path / "output"))
    (tmp_path / "input").mkdir()
    (tmp_path / "output").mkdir()
    value = {"samples": torch.arange(4, dtype=torch.float32).reshape(1, 1, 2, 2)}
    compute.SchedulerSubgraphOutput.execute(value, "vos_out_0.pt")
    loaded = compute.SchedulerSubgraphInput.execute("vos_out_0.pt").result[0]
    assert torch.equal(loaded["samples"], value["samples"])
    assert loaded["samples"].dtype == value["samples"].dtype


def test_safe_file_rejects_paths_outside_the_directory(tmp_path):
    (tmp_path / "ok.pt").write_bytes(b"x")
    assert compute.safe_file(tmp_path, "ok.pt") == (tmp_path / "ok.pt").resolve()
    for name in ("../ok.pt", "a/b.pt", ".hidden"):
        try:
            compute.safe_file(tmp_path, name)
        except ValueError:
            continue
        raise AssertionError(f"accepted unsafe name {name}")
