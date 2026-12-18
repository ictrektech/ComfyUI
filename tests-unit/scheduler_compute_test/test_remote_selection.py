import shutil
import subprocess
from pathlib import Path

import pytest


def test_remote_selection_rewrites_prompt_after_queue_wrapper_ready():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    result = subprocess.run(
        [node, str(Path(__file__).with_name("remote_selection_test.js"))],
        cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
