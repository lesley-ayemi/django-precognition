"""Run the official laravel-precognition JS client against a live server.

Requires Node 18+ and `npm install` in tests/conformance/. Skipped otherwise.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.testapp.models import Post

HERE = Path(__file__).parent / "conformance"
NODE = shutil.which("node")

CLIENT_MISSING = NODE is None or not (HERE / "node_modules" / "laravel-precognition").exists()

if CLIENT_MISSING and os.environ.get("REQUIRE_CONFORMANCE"):
    raise RuntimeError("REQUIRE_CONFORMANCE is set but node or the JS client is missing")

pytestmark = pytest.mark.skipif(
    CLIENT_MISSING, reason="needs node and `npm install` in tests/conformance"
)


def test_official_client_conformance(live_server, transactional_db):
    post = Post.objects.create(title="Existing", body="b")
    result = subprocess.run(
        [NODE, str(HERE / "conformance.mjs"), live_server.url, str(post.pk)],
        capture_output=True, text=True, timeout=60,
    )
    print(result.stdout)
    assert result.returncode == 0, result.stdout + result.stderr
    post.refresh_from_db()
    assert post.body == "b", "precognitive PATCH must not write"
    assert list(Post.objects.values_list("title", flat=True).order_by("pk")) == ["Existing", "Real"]
