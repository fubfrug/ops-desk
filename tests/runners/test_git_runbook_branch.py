"""The git half of the runbook PR backend, against a local bare repository.

No Forgejo is involved: the clone URL is a `file://` path, and the Forgejo API call that opens
the pull request is not made here. The test needs the `git` and `ssh-keygen` binaries.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from runner.evidence_backends import EvidenceBackendError
from runner.held_credentials import HeldCredential
from runner.runbook_pr_backend import RunbookDraft, publish_signed_branch

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None or shutil.which("ssh-keygen") is None,
    reason="needs git and ssh-keygen",
)

BRANCH = "ops-desk/runbook-high-load-abc123"


def git(directory: Path, *arguments: str) -> str:
    environment = {"PATH": os.environ["PATH"], "HOME": str(directory)}
    finished = subprocess.run(
        ["git", *arguments], cwd=directory, env=environment, capture_output=True, text=True
    )
    finished.check_returncode()
    return finished.stdout


def bare_repository(root: Path) -> Path:
    """`root/floorwatch/infra.git`, with one commit on `main` that holds `README.md`."""
    seed = root / "seed"
    seed.mkdir()
    git(seed, "init", "--initial-branch", "main")
    (seed / "README.md").write_text("infra\n")
    git(seed, "add", "README.md")
    git(seed, "-c", "user.name=seed", "-c", "user.email=seed@test", "commit", "-m", "seed")
    bare = root / "floorwatch" / "infra.git"
    git(root, "clone", "--bare", str(seed), str(bare))
    return bare


def draft_for(root: Path, path: str, signing_key: str) -> RunbookDraft:
    credential = HeldCredential(
        name="forgejo_pr",
        endpoint=f"file://{root}",
        secrets={"signing_key": signing_key, "author_email": "agent@floorwatch.test"},
    )
    return RunbookDraft(
        endpoint=credential.endpoint,
        owner="floorwatch",
        repository="infra",
        path=path,
        content="# HighLoad\n",
        title="Runbook for HighLoad",
        description="",
        credential=credential,
    )


@pytest.fixture
def signing_key(tmp_path: Path) -> str:
    key_file = tmp_path / "agent_key"
    subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key_file)], check=True
    )
    return key_file.read_text()


def test_the_runbook_lands_on_a_new_branch_in_a_signed_commit(
    tmp_path: Path, signing_key: str
) -> None:
    bare = bare_repository(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    base = publish_signed_branch(
        draft_for(tmp_path, "runbooks/high-load.md", signing_key), workspace, BRANCH
    )

    assert base == "main"
    assert git(bare, "show", f"{BRANCH}:runbooks/high-load.md") == "# HighLoad\n"
    assert "gpgsig" in git(bare, "cat-file", "commit", BRANCH)
    assert "runbooks" not in git(bare, "ls-tree", "--name-only", "main")


def test_an_existing_file_is_never_overwritten(tmp_path: Path, signing_key: str) -> None:
    bare = bare_repository(tmp_path)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    with pytest.raises(EvidenceBackendError, match="already exists"):
        publish_signed_branch(draft_for(tmp_path, "README.md", signing_key), workspace, BRANCH)

    assert BRANCH not in git(bare, "branch", "--list")
