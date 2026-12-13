"""Git tracking and cleanliness checks, file hashes and dataset location check.

Every Git call goes through one runner function with the signature
``runner(args, cwd) -> (returncode, stdout)``. ``args`` is the argument list
after ``git`` (no shell is used). Tests replace the runner with
``set_git_runner(fake)`` or pass ``runner=fake`` to a function.
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence, Tuple, Union

from phase_d.errors import DatasetError, PreregistrationError

PathLike = Union[str, Path]
GitRunner = Callable[[Sequence[str], Path], Tuple[int, str]]

# Repository root: the parent of the phase_d package directory.
DEFAULT_REPO_ROOT = Path(__file__).resolve().parent.parent


def default_git_runner(args: Sequence[str], cwd: Path) -> Tuple[int, str]:
    """Run ``git <args>`` in ``cwd`` without a shell; return (code, stdout)."""
    completed = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
        check=False,
    )
    return completed.returncode, completed.stdout


_runner: GitRunner = default_git_runner


def set_git_runner(runner: Optional[GitRunner]) -> GitRunner:
    """Install ``runner`` as the module default (None restores the real one).

    Returns the previously installed runner so a test can restore it.
    """
    global _runner
    previous = _runner
    _runner = runner if runner is not None else default_git_runner
    return previous


def _git(args: Sequence[str], repo_root: Path, runner: Optional[GitRunner]) -> Tuple[int, str]:
    return (runner if runner is not None else _runner)(list(args), repo_root)


def file_sha256(path: PathLike) -> str:
    """Return the lowercase hex SHA-256 of the file's bytes."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_commit(
    repo_root: PathLike = DEFAULT_REPO_ROOT,
    runner: Optional[GitRunner] = None,
) -> str:
    """Return the current HEAD commit hash."""
    code, out = _git(["rev-parse", "HEAD"], Path(repo_root), runner)
    commit = out.strip()
    if code != 0 or not commit:
        raise PreregistrationError("cannot determine the current Git commit")
    return commit


def assert_committed(
    paths: Iterable[PathLike],
    repo_root: PathLike = DEFAULT_REPO_ROOT,
    runner: Optional[GitRunner] = None,
) -> None:
    """Raise PreregistrationError if any path is missing, untracked or
    differs from HEAD (staged or unstaged)."""
    root = Path(repo_root)
    for raw in paths:
        path = Path(raw)
        if not path.is_absolute():
            path = root / path
        if not path.is_file():
            raise PreregistrationError(f"file is missing: {raw}")
        target = str(path)
        code, _ = _git(["ls-files", "--error-unmatch", "--", target], root, runner)
        if code != 0:
            raise PreregistrationError(f"file is not tracked by Git: {raw}")
        code, _ = _git(["diff", "--quiet", "HEAD", "--", target], root, runner)
        if code != 0:
            raise PreregistrationError(
                f"file differs from the committed version (HEAD): {raw}"
            )


def assert_hash(path: PathLike, expected: str) -> None:
    """Raise PreregistrationError if the file's SHA-256 differs from ``expected``."""
    if not Path(path).is_file():
        raise PreregistrationError(f"file is missing: {path}")
    actual = file_sha256(path)
    if actual.lower() != str(expected).strip().lower():
        raise PreregistrationError(
            f"sha256 mismatch for {path}: expected {expected}, found {actual}"
        )


def assert_dataset_outside_repo(
    path: PathLike,
    repo_root: PathLike = DEFAULT_REPO_ROOT,
    runner: Optional[GitRunner] = None,
) -> None:
    """Raise DatasetError if ``path`` is inside the Git work tree."""
    root = Path(repo_root)
    code, out = _git(["rev-parse", "--show-toplevel"], root, runner)
    top = out.strip()
    if code != 0 or not top:
        raise DatasetError("cannot determine the Git work tree to check the dataset location")
    work_tree = Path(top).resolve()
    resolved = Path(path).resolve()
    if resolved == work_tree or work_tree in resolved.parents:
        raise DatasetError(f"dataset must be outside the Git work tree: {path}")
