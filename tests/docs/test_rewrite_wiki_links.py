"""The wiki mirror rewrites links in docs/install/ pages to wiki page names and GitHub URLs."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "rewrite-wiki-links.sh"
BLOB_URL = "https://github.com/example-org/ops-desk/blob/main"


def rewrite(page: str) -> str:
    result = subprocess.run(
        [str(SCRIPT), BLOB_URL], input=page, capture_output=True, text=True, check=True
    )
    return result.stdout


@pytest.mark.parametrize(
    ("link", "wiki_link"),
    [
        ("[x](runner.md)", "[x](runner)"),
        (
            "[x](first-run-setup.md#run-the-steps-one-at-a-time)",
            "[x](first-run-setup#run-the-steps-one-at-a-time)",
        ),
        ("[x](./core.md)", "[x](core)"),
        ("[x](README.md)", "[x](Home)"),
        ("[x](README.md#reference)", "[x](Home#reference)"),
        (
            "[x](../adr/0004-runner-trust-model.md)",
            f"[x]({BLOB_URL}/docs/adr/0004-runner-trust-model.md)",
        ),
        ("[x](../../deploy/core/compose.yaml)", f"[x]({BLOB_URL}/deploy/core/compose.yaml)"),
        ("[x](../../deploy/core/)", f"[x]({BLOB_URL}/deploy/core/)"),
    ],
)
def test_rewrites_each_kind_of_relative_link(link: str, wiki_link: str) -> None:
    assert rewrite(f"See {link}.\n") == f"See {wiki_link}.\n"


@pytest.mark.parametrize(
    "link",
    [
        "[x](https://github.com/fubfrug/ops-desk/blob/main/README.md)",
        "[x](https://example.com/page.md)",
        "[x](#same-page-anchor)",
        "`[runner](runner)`",
    ],
)
def test_leaves_absolute_links_and_anchors_alone(link: str) -> None:
    assert rewrite(f"{link}\n") == f"{link}\n"


def test_rewrites_every_link_on_one_line() -> None:
    page = "[a](core.md) and [b](../adr/0011-x.md) and [c](runner.md#enroll-the-runner)\n"

    assert rewrite(page) == (
        f"[a](core) and [b]({BLOB_URL}/docs/adr/0011-x.md) and [c](runner#enroll-the-runner)\n"
    )


def test_leaves_code_and_text_outside_links_unchanged() -> None:
    page = "Run `cp .env.example .env` in ../../deploy/core.\n\n```bash\nls docs/README.md\n```\n"

    assert rewrite(page) == page


def test_refuses_to_run_without_the_blob_url() -> None:
    result = subprocess.run([str(SCRIPT)], input="", capture_output=True, text=True)

    assert result.returncode == 2
    assert "usage:" in result.stderr
