import json
from pathlib import Path

import pytest

from comfy_extras import scheduler_templates as templates


def test_render_graph_keeps_number_type():
    template = {"1": {"inputs": {"seed": "{{seed}}", "image": ["2", 0]}}}
    assert templates.render_graph(template, {"seed": 7})["1"]["inputs"]["seed"] == 7


def test_render_graph_keeps_substituted_text_inline():
    template = {"1": {"inputs": {"text": "a {{subject}} photo"}}}
    assert templates.render_graph(template, {"subject": "cat"})["1"]["inputs"]["text"] == "a cat photo"


def test_render_graph_rejects_missing_input():
    with pytest.raises(ValueError):
        templates.render_graph({"1": {"inputs": {"x": "{{missing}}"}}}, {})


def test_render_graph_rejects_empty_template():
    with pytest.raises(ValueError):
        templates.render_graph({}, {})


def test_graph_names_ignores_non_json(tmp_path):
    (tmp_path / "a.json").write_text("{}")
    (tmp_path / "b.txt").write_text("")
    assert templates.graph_names(tmp_path) == ["a"]


def test_load_graph_rejects_traversal(tmp_path):
    with pytest.raises(ValueError):
        templates.load_graph(tmp_path, "../secret")


def test_load_graph_reads_template(tmp_path):
    (tmp_path / "t.json").write_text(json.dumps({"1": {"class_type": "KSampler", "inputs": {}}}))
    assert templates.load_graph(tmp_path, "t")["1"]["class_type"] == "KSampler"


def test_builtin_templates_render():
    directory = Path(__file__).resolve().parents[2] / "comfy_extras" / "scheduler_workflows"
    assert "txt2img" in templates.graph_names(directory)
    graph = templates.render_graph(templates.load_graph(directory, "txt2img"), {
        "checkpoint": "model.safetensors", "prompt": "a cat", "negative_prompt": "blurry",
        "width": 512, "height": 512, "seed": 1, "steps": 20, "cfg": 7.0,
        "sampler": "euler", "scheduler": "normal",
    })
    assert graph["5"]["inputs"]["steps"] == 20
