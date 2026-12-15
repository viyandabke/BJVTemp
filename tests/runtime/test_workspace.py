import asyncio
import hashlib
import subprocess
from pathlib import Path

import pytest

from engine.ports import WorkspaceManager, WorkspaceRequest
from engine.runtime.workspace import GitWorktreeManager, WorkspaceError


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "workload"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "app.py").write_text("print('v1')\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


@pytest.fixture
def mgr(tmp_path: Path) -> GitWorktreeManager:
    return GitWorktreeManager(tmp_path / "workspaces", tmp_path / "artifacts")


def _req(repo: Path, cid: str, ref: str = "main") -> WorkspaceRequest:
    return WorkspaceRequest(candidate_id=cid, repo_root=repo, base_ref=ref)


def test_implements_protocol(mgr):
    assert isinstance(mgr, WorkspaceManager)


@pytest.mark.asyncio
async def test_create_and_idempotent(repo, mgr, tmp_path):
    ws = await mgr.create(_req(repo, "cand-1"))
    assert ws.id == "cand-1"
    assert ws.candidate_id == "cand-1"
    assert ws.branch == "cand/cand-1"
    assert ws.path == (tmp_path / "workspaces" / "cand-1").resolve()
    assert (ws.path / "app.py").read_text() == "print('v1')\n"
    assert _git(repo, "rev-parse", "--abbrev-ref", "cand/cand-1") == "cand/cand-1"

    again = await mgr.create(_req(repo, "cand-1"))
    assert again == ws

    # A fresh manager (e.g. after restart) also returns the same workspace.
    mgr2 = GitWorktreeManager(tmp_path / "workspaces", tmp_path / "artifacts")
    third = await mgr2.create(_req(repo, "cand-1"))
    assert third.path == ws.path and third.branch == ws.branch


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad",
    ["x; rm -rf /", "../x", "-x", "", "a/b", "..", ".hidden", "a b", "$(id)", "x" * 65, "a\nb"],
)
async def test_invalid_candidate_ids(repo, mgr, bad):
    with pytest.raises(WorkspaceError):
        await mgr.create(_req(repo, bad))


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_ref", ["-x", "--output=/tmp/pwn", "does-not-exist", ""])
async def test_invalid_base_ref(repo, mgr, bad_ref):
    with pytest.raises(WorkspaceError):
        await mgr.create(_req(repo, "c1", bad_ref))


@pytest.mark.asyncio
async def test_repo_root_must_be_git(tmp_path, mgr):
    notrepo = tmp_path / "plain"
    notrepo.mkdir()
    with pytest.raises(WorkspaceError):
        await mgr.create(_req(notrepo, "c1"))
    with pytest.raises(WorkspaceError):
        await mgr.create(_req(tmp_path / "missing", "c1"))


@pytest.mark.asyncio
async def test_unknown_workspace(mgr):
    with pytest.raises(WorkspaceError):
        await mgr.snapshot("nope")
    with pytest.raises(WorkspaceError):
        await mgr.snapshot("../etc")


@pytest.mark.asyncio
async def test_snapshot_changes_after_edits(repo, mgr):
    ws = await mgr.create(_req(repo, "c1"))
    s0 = await mgr.snapshot(ws.id)
    assert s0.id == f"git:{s0.commit_sha}"
    assert s0.workspace_id == "c1"
    assert len(s0.commit_sha) == 40

    (ws.path / "app.py").write_text("print('v2')\n")
    (ws.path / "new.txt").write_text("hello\n")
    s1 = await mgr.snapshot(ws.id)
    assert s1.commit_sha != s0.commit_sha
    assert _git(ws.path, "status", "--porcelain") == ""
    assert _git(repo, "rev-parse", "cand/c1") == s1.commit_sha
    # snapshot identity is the commit's content-addressed sha
    assert "new.txt" in _git(repo, "show", "--name-only", "--format=", s1.commit_sha)


@pytest.mark.asyncio
async def test_snapshot_ignores_hooks(repo, mgr):
    ws = await mgr.create(_req(repo, "c1"))
    hooks = Path(_git(repo, "rev-parse", "--git-common-dir"))
    hooks = (repo / hooks if not hooks.is_absolute() else hooks) / "hooks"
    hooks.mkdir(exist_ok=True)
    hook = hooks / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    (ws.path / "app.py").write_text("print('hooked')\n")
    snap = await mgr.snapshot(ws.id)
    assert snap.commit_sha


@pytest.mark.asyncio
async def test_diff_contains_committed_and_uncommitted(repo, mgr, tmp_path):
    ws = await mgr.create(_req(repo, "c1"))
    (ws.path / "app.py").write_text("print('committed')\n")
    await mgr.snapshot(ws.id)
    (ws.path / "wip.txt").write_text("uncommitted-line\n")

    ref = await mgr.diff(ws.id)
    assert ref.uri.startswith("file://")
    path = Path(ref.uri.removeprefix("file://"))
    assert path.parent == (tmp_path / "artifacts" / "c1").resolve()
    assert path.name.startswith("diff-") and path.suffix == ".patch"
    text = path.read_text()
    assert "+print('committed')" in text
    assert "-print('v1')" in text
    assert "+uncommitted-line" in text
    assert ref.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert ref.media_type == "text/x-diff"
    # diff must not mutate the workspace index/commits
    assert "wip.txt" in _git(ws.path, "status", "--porcelain")


@pytest.mark.asyncio
async def test_fork_from_snapshot(repo, mgr):
    parent = await mgr.create(_req(repo, "parent"))
    (parent.path / "app.py").write_text("print('parent')\n")
    snap = await mgr.snapshot(parent.id)

    child = await mgr.create(_req(repo, "child", snap.commit_sha))
    assert child.base_ref == snap.commit_sha
    assert (child.path / "app.py").read_text() == "print('parent')\n"
    assert _git(child.path, "rev-parse", "HEAD") == snap.commit_sha

    (child.path / "app.py").write_text("print('child')\n")
    ref = await mgr.diff(child.id)
    text = Path(ref.uri.removeprefix("file://")).read_text()
    assert "-print('parent')" in text and "+print('child')" in text
    assert "print('v1')" not in text


@pytest.mark.asyncio
async def test_concurrent_creates(repo, mgr):
    wss = await asyncio.gather(*(mgr.create(_req(repo, f"c{i}")) for i in range(3)))
    assert sorted(w.id for w in wss) == ["c0", "c1", "c2"]
    for w in wss:
        assert (w.path / "app.py").exists()
    listed = _git(repo, "worktree", "list", "--porcelain")
    for w in wss:
        assert str(w.path) in listed
    # concurrent snapshots too
    for w in wss:
        (w.path / "f.txt").write_text(w.id)
    snaps = await asyncio.gather(*(mgr.snapshot(w.id) for w in wss))
    assert len({s.commit_sha for s in snaps}) == 3


@pytest.mark.asyncio
async def test_dispose_idempotent_keeps_branch(repo, mgr):
    ws = await mgr.create(_req(repo, "c1"))
    (ws.path / "dirty.txt").write_text("x")
    snap = await mgr.snapshot(ws.id)
    (ws.path / "dirty2.txt").write_text("y")
    await mgr.dispose(ws.id)
    assert not ws.path.exists()
    assert _git(repo, "rev-parse", "cand/c1") == snap.commit_sha
    await mgr.dispose(ws.id)  # idempotent
    await mgr.dispose("never-existed")  # unknown id is a no-op

    # Re-creating after dispose reuses the kept branch.
    again = await mgr.create(_req(repo, "c1"))
    assert _git(again.path, "rev-parse", "HEAD") == snap.commit_sha
