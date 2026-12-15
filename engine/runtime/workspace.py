"""Git-worktree implementation of the ``WorkspaceManager`` port.

Each candidate attempt gets its own branch ``cand/<candidate_id>`` and a
linked worktree at ``<workspaces_root>/<candidate_id>`` of the *workload*
repository. Snapshots are ordinary commits on that branch, so a snapshot's
identity is content-addressed (``git:<commit_sha>``) and a child candidate can
fork/replan from a parent simply by using the parent snapshot's ``commit_sha``
as its ``base_ref``.

SECURITY NOTE: git worktrees are NOT a security sandbox. They only isolate
working-tree files and branches between candidates; an agent running inside a
worktree can still read/write anything the host user can (including the shared
``.git`` object store and other worktrees). Use containers or a remote sandbox
behind this same port for real isolation.

Hardening that *is* done here:
- candidate ids are validated against a strict allowlist regex before they are
  used in any path or branch name;
- base refs starting with ``-`` are rejected and refs are resolved to a commit
  SHA with ``git rev-parse --verify <ref>^{commit}``;
- every git call goes through ``asyncio.create_subprocess_exec`` (never a
  shell) with a timeout and a minimal explicit environment;
- hooks are disabled (``core.hooksPath=/dev/null`` plus ``--no-verify``) and
  commits use a fixed runtime identity with signing disabled;
- git operations are serialized per repository with an ``asyncio.Lock``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from engine.ports import ArtifactRef, Snapshot, Workspace, WorkspaceRequest

__all__ = ["GitWorktreeManager", "WorkspaceError", "CANDIDATE_ID_RE"]

CANDIDATE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
BRANCH_PREFIX = "cand/"
_META_DIRNAME = ".swarm-meta"  # starts with '.', so it can never collide with a candidate id

_GIT_CONFIG = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "commit.gpgsign=false",
    "-c", "user.name=swarm-runtime",
    "-c", "user.email=runtime@localhost",
    "-c", "core.quotepath=false",
)


class WorkspaceError(Exception):
    """A workspace operation failed; message includes git stderr when relevant."""


def _validate_candidate_id(candidate_id: str) -> str:
    if not isinstance(candidate_id, str) or not CANDIDATE_ID_RE.fullmatch(candidate_id):
        raise WorkspaceError(f"invalid candidate_id {candidate_id!r}: must match {CANDIDATE_ID_RE.pattern}")
    if ".." in candidate_id or candidate_id.endswith(".lock") or candidate_id.endswith("."):
        raise WorkspaceError(f"invalid candidate_id {candidate_id!r}: not a safe git branch component")
    return candidate_id


def _validate_ref(ref: str) -> str:
    if not isinstance(ref, str) or not ref or ref.startswith("-") or any(c in ref for c in "\x00\n\r"):
        raise WorkspaceError(f"invalid base_ref {ref!r}")
    return ref


class GitWorktreeManager:
    """``WorkspaceManager`` backed by ``git worktree``. Not a security sandbox."""

    def __init__(
        self,
        workspaces_root: Path,
        artifacts_root: Path,
        *,
        git_timeout_s: float = 60.0,
        git_binary: str = "git",
    ) -> None:
        workspaces_root = Path(workspaces_root)
        artifacts_root = Path(artifacts_root)
        workspaces_root.mkdir(parents=True, exist_ok=True)
        artifacts_root.mkdir(parents=True, exist_ok=True)
        self.workspaces_root = workspaces_root.resolve()
        self.artifacts_root = artifacts_root.resolve()
        self._meta_root = self.workspaces_root / _META_DIRNAME
        self._meta_root.mkdir(exist_ok=True)
        self._timeout = git_timeout_s
        self._git = git_binary
        self._repo_locks: dict[Path, asyncio.Lock] = {}
        self._create_locks: dict[str, asyncio.Lock] = {}

    # ------------------------------------------------------------------ git

    def _env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/local/bin"),
            "HOME": os.environ.get("HOME", "/nonexistent"),
            "GIT_TERMINAL_PROMPT": "0",
            "LC_ALL": "C",
        }
        if extra:
            env.update(extra)
        return env

    async def _run(
        self,
        cwd: Path,
        *args: str,
        env_extra: dict[str, str] | None = None,
        check: bool = True,
    ) -> tuple[int, str, str]:
        argv = [self._git, *_GIT_CONFIG, *args]
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(cwd),
                env=self._env(env_extra),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except (OSError, ValueError) as exc:
            raise WorkspaceError(f"failed to start git {args[:2]} in {cwd}: {exc}") from exc
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=self._timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise WorkspaceError(f"git {' '.join(args[:2])} timed out after {self._timeout}s in {cwd}") from None
        out = out_b.decode("utf-8", "replace")
        err = err_b.decode("utf-8", "replace")
        if check and proc.returncode != 0:
            raise WorkspaceError(
                f"git {' '.join(args)} failed (exit {proc.returncode}) in {cwd}: {err.strip() or out.strip()}"
            )
        return proc.returncode or 0, out, err

    def _lock_for(self, repo: Path) -> asyncio.Lock:
        lock = self._repo_locks.get(repo)
        if lock is None:
            lock = self._repo_locks[repo] = asyncio.Lock()
        return lock

    async def _repo_toplevel(self, repo_root: Path) -> Path:
        repo_root = Path(repo_root)
        if not repo_root.is_dir():
            raise WorkspaceError(f"repo_root {repo_root} is not a directory")
        resolved = repo_root.resolve()
        _, out, _ = await self._run(resolved, "rev-parse", "--show-toplevel")
        top = Path(out.strip()).resolve()
        if top != resolved:
            raise WorkspaceError(f"repo_root {resolved} is not the top level of a git repository (top: {top})")
        return top

    async def _resolve_commit(self, repo: Path, ref: str) -> str:
        _validate_ref(ref)
        rc, out, err = await self._run(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}", check=False)
        sha = out.strip()
        if rc != 0 or not re.fullmatch(r"[0-9a-f]{40}([0-9a-f]{24})?", sha):
            raise WorkspaceError(f"base_ref {ref!r} does not resolve to a commit in {repo}: {err.strip()}")
        return sha

    async def _branch_exists(self, repo: Path, branch: str) -> bool:
        rc, _, _ = await self._run(repo, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}", check=False)
        return rc == 0

    async def _registered_worktrees(self, repo: Path) -> set[Path]:
        _, out, _ = await self._run(repo, "worktree", "list", "--porcelain")
        return {
            Path(line[len("worktree "):]).resolve()
            for line in out.splitlines()
            if line.startswith("worktree ")
        }

    # ------------------------------------------------------------ metadata

    def _meta_path(self, workspace_id: str) -> Path:
        return self._meta_root / f"{workspace_id}.json"

    def _save_meta(self, ws: Workspace, repo: Path) -> None:
        data = {"workspace": ws.model_dump(mode="json"), "repo_root": str(repo)}
        tmp = self._meta_path(ws.id).with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(self._meta_path(ws.id))

    def _load_meta(self, workspace_id: str) -> tuple[Workspace, Path] | None:
        _validate_candidate_id(workspace_id)
        p = self._meta_path(workspace_id)
        if not p.exists():
            return None
        data = json.loads(p.read_text())
        return Workspace.model_validate(data["workspace"]), Path(data["repo_root"])

    def _require(self, workspace_id: str) -> tuple[Workspace, Path]:
        meta = self._load_meta(workspace_id)
        if meta is None:
            raise WorkspaceError(f"unknown workspace {workspace_id!r}")
        ws, repo = meta
        if not ws.path.is_dir():
            raise WorkspaceError(f"workspace {workspace_id!r} has been disposed (no worktree at {ws.path})")
        return ws, repo

    # ---------------------------------------------------------------- port

    async def create(self, request: WorkspaceRequest) -> Workspace:
        cid = _validate_candidate_id(request.candidate_id)
        _validate_ref(request.base_ref)
        create_lock = self._create_locks.setdefault(cid, asyncio.Lock())
        async with create_lock:
            repo = await self._repo_toplevel(request.repo_root)
            async with self._lock_for(repo):
                existing = self._load_meta(cid)
                if existing is not None:
                    ws, ex_repo = existing
                    if ex_repo != repo:
                        raise WorkspaceError(
                            f"candidate {cid!r} already has a workspace for repo {ex_repo}, not {repo}"
                        )
                    if ws.path.resolve() not in await self._registered_worktrees(repo):
                        # Disposed (or removed externally): re-attach the kept branch.
                        await self._run(repo, "worktree", "prune")
                        await self._run(repo, "worktree", "add", "--quiet", str(ws.path), ws.branch)
                    return ws

                base_sha = await self._resolve_commit(repo, request.base_ref)
                path = self.workspaces_root / cid
                branch = f"{BRANCH_PREFIX}{cid}"
                registered = await self._registered_worktrees(repo)
                if path not in registered:
                    if path.exists():
                        raise WorkspaceError(f"workspace path {path} exists but is not a worktree of {repo}")
                    await self._run(repo, "worktree", "prune")
                    if await self._branch_exists(repo, branch):
                        await self._run(repo, "worktree", "add", "--quiet", str(path), branch)
                    else:
                        await self._run(repo, "worktree", "add", "--quiet", "-b", branch, str(path), base_sha)
                ws = Workspace(id=cid, candidate_id=cid, path=path, branch=branch, base_ref=base_sha)
                self._save_meta(ws, repo)
                return ws

    async def snapshot(self, workspace_id: str) -> Snapshot:
        ws, repo = self._require(workspace_id)
        async with self._lock_for(repo):
            await self._run(ws.path, "add", "-A")
            await self._run(
                ws.path,
                "commit", "--quiet", "--allow-empty", "--no-verify", "--no-gpg-sign",
                "-m", f"swarm snapshot: {ws.id}",
            )
            _, out, _ = await self._run(ws.path, "rev-parse", "--verify", "HEAD")
        sha = out.strip()
        return Snapshot(id=f"git:{sha}", workspace_id=ws.id, commit_sha=sha, created_at=datetime.now(UTC))

    async def diff(self, workspace_id: str) -> ArtifactRef:
        """Diff base_ref -> current working tree (committed + uncommitted +
        untracked), computed via a throwaway index so the workspace is untouched."""
        ws, repo = self._require(workspace_id)
        out_dir = self.artifacts_root / ws.id
        out_dir.mkdir(parents=True, exist_ok=True)
        async with self._lock_for(repo):
            with tempfile.TemporaryDirectory(prefix="swarm-idx-") as tmpd:
                env = {"GIT_INDEX_FILE": str(Path(tmpd) / "index")}
                await self._run(ws.path, "read-tree", "HEAD", env_extra=env)
                await self._run(ws.path, "add", "-A", env_extra=env)
                _, patch, _ = await self._run(
                    ws.path, "diff", "--cached", "--binary", "--no-color", "--no-ext-diff",
                    ws.base_ref, "--", env_extra=env,
                )
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        target = out_dir / f"diff-{stamp}.patch"
        data = patch.encode("utf-8")
        tmp = target.with_suffix(".patch.tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        return ArtifactRef(uri=target.as_uri(), media_type="text/x-diff", sha256=hashlib.sha256(data).hexdigest())

    async def dispose(self, workspace_id: str) -> None:
        meta = self._load_meta(workspace_id)
        if meta is None:
            return
        ws, repo = meta
        if not repo.is_dir():
            return
        async with self._lock_for(repo):
            if ws.path.resolve() in await self._registered_worktrees(repo):
                await self._run(repo, "worktree", "remove", "--force", "--force", str(ws.path))
            await self._run(repo, "worktree", "prune")
