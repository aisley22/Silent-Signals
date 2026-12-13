"""Tests for phase_d.repo_state using a fake Git runner (no real Git, no network)."""

from __future__ import annotations

import hashlib

import pytest

from phase_d.errors import DatasetError, PreregistrationError
from phase_d.repo_state import (
    assert_committed,
    assert_dataset_outside_repo,
    assert_hash,
    file_sha256,
    git_commit,
    set_git_runner,
)

HEAD = "0123456789abcdef0123456789abcdef01234567"


class FakeGit:
    """Fake runner: records calls and returns configured results by subcommand."""

    def __init__(self, tracked=True, clean=True, head=HEAD, head_code=0, toplevel=None, top_code=0):
        self.tracked = tracked
        self.clean = clean
        self.head = head
        self.head_code = head_code
        self.toplevel = toplevel
        self.top_code = top_code
        self.calls = []

    def __call__(self, args, cwd):
        self.calls.append((list(args), cwd))
        if args[0] == "ls-files":
            return (0 if self.tracked else 1), ""
        if args[0] == "diff":
            return (0 if self.clean else 1), ""
        if args[0] == "rev-parse" and args[1] == "HEAD":
            return self.head_code, self.head + "\n"
        if args[0] == "rev-parse" and args[1] == "--show-toplevel":
            return self.top_code, (str(self.toplevel) if self.toplevel else "") + "\n"
        raise AssertionError(f"unexpected git call: {args}")


@pytest.fixture(autouse=True)
def _guard_default_runner():
    """Fail loudly if any test falls through to the real Git runner."""

    def forbidden(args, cwd):
        raise AssertionError("real Git runner used")

    previous = set_git_runner(forbidden)
    yield
    set_git_runner(previous)


@pytest.fixture
def tracked_file(tmp_path):
    path = tmp_path / "prereg.json"
    path.write_bytes(b"{}")
    return path


def test_missing_file_refused(tmp_path):
    fake = FakeGit()
    with pytest.raises(PreregistrationError, match="missing"):
        assert_committed([tmp_path / "nope.json"], tmp_path, runner=fake)


def test_untracked_file_refused(tmp_path, tracked_file):
    fake = FakeGit(tracked=False)
    with pytest.raises(PreregistrationError, match="not tracked"):
        assert_committed([tracked_file], tmp_path, runner=fake)
    assert fake.calls[0][0][:2] == ["ls-files", "--error-unmatch"]


def test_modified_file_refused(tmp_path, tracked_file):
    fake = FakeGit(clean=False)
    with pytest.raises(PreregistrationError, match="differs"):
        assert_committed([tracked_file], tmp_path, runner=fake)
    assert fake.calls[-1][0][:3] == ["diff", "--quiet", "HEAD"]


def test_clean_tracked_file_accepted_with_relative_path(tmp_path, tracked_file):
    fake = FakeGit()
    assert_committed([tracked_file.name], tmp_path, runner=fake)
    assert len(fake.calls) == 2


def test_module_default_runner_is_used(tmp_path, tracked_file):
    fake = FakeGit(tracked=False)
    set_git_runner(fake)
    with pytest.raises(PreregistrationError):
        assert_committed([tracked_file], tmp_path)
    assert fake.calls


def test_file_sha256_matches_hashlib(tmp_path):
    data = b"silent signals\x00\xff" * 1000
    path = tmp_path / "blob.bin"
    path.write_bytes(data)
    assert file_sha256(path) == hashlib.sha256(data).hexdigest()


def test_assert_hash_match_and_mismatch(tmp_path):
    path = tmp_path / "f.txt"
    path.write_bytes(b"abc")
    digest = hashlib.sha256(b"abc").hexdigest()
    assert_hash(path, digest)
    assert_hash(path, "  " + digest.upper() + "\n")
    with pytest.raises(PreregistrationError, match="mismatch"):
        assert_hash(path, "0" * 64)
    with pytest.raises(PreregistrationError, match="missing"):
        assert_hash(tmp_path / "absent.txt", digest)


def test_git_commit_returns_head_and_errors(tmp_path):
    assert git_commit(tmp_path, runner=FakeGit()) == HEAD
    with pytest.raises(PreregistrationError):
        git_commit(tmp_path, runner=FakeGit(head_code=128))
    with pytest.raises(PreregistrationError):
        git_commit(tmp_path, runner=FakeGit(head=""))


def test_dataset_inside_work_tree_refused(tmp_path):
    work_tree = (tmp_path / "repo").resolve()
    work_tree.mkdir()
    fake = FakeGit(toplevel=work_tree)
    with pytest.raises(DatasetError, match="outside"):
        assert_dataset_outside_repo(work_tree / "data" / "d.csv", work_tree, runner=fake)
    with pytest.raises(DatasetError):
        assert_dataset_outside_repo(work_tree, work_tree, runner=fake)


def test_dataset_outside_work_tree_accepted(tmp_path):
    work_tree = (tmp_path / "repo").resolve()
    work_tree.mkdir()
    outside = (tmp_path / "elsewhere" / "d.csv").resolve()
    assert_dataset_outside_repo(outside, work_tree, runner=FakeGit(toplevel=work_tree))
    # A sibling whose name merely starts with the work tree name is outside.
    sibling = (tmp_path / "repo-data" / "d.csv").resolve()
    assert_dataset_outside_repo(sibling, work_tree, runner=FakeGit(toplevel=work_tree))


def test_dataset_check_errors_when_work_tree_unknown(tmp_path):
    with pytest.raises(DatasetError):
        assert_dataset_outside_repo(tmp_path / "d.csv", tmp_path, runner=FakeGit(top_code=128))
