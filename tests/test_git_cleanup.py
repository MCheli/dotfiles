"""Tests for bin/git-cleanup against real git repositories in a temp folder.

Run:  python3 -m unittest tests/test_git_cleanup.py
"""

import importlib.machinery
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "git-cleanup"


def load_module():
    loader = importlib.machinery.SourceFileLoader("git_cleanup", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = mod
    loader.exec_module(mod)
    return mod


gc = load_module()
DAY = 86400


def git(cwd, *args, when=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
    if when is not None:
        env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = f"@{int(when)} +0000"
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=env)
    if p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p.stdout.strip()


def commit(cwd, name, when=None):
    (Path(cwd) / name).write_text(name)
    git(cwd, "add", name)
    git(cwd, "commit", "-q", "-m", name, when=when)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name).resolve()
        self.origin = t / "origin.git"
        self.repos = t / "repos"
        self.repos.mkdir()
        self.repo = self.repos / "proj"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.repo)], check=True,
                       capture_output=True)
        git(self.repo, "config", "commit.gpgsign", "false")
        git(self.repo, "checkout", "-q", "-b", "main")
        commit(self.repo, "base")
        git(self.repo, "push", "-q", "-u", "origin", "main")
        git(self.repo, "remote", "set-head", "origin", "main")
        self.wtdir = self.repo / ".claude" / "worktrees"
        self.wtdir.mkdir(parents=True)
        self.logs = t / "logs"
        self.now = time.time() + 2 * DAY  # past the 24 h activity guard for everything made here

    def tearDown(self):
        self.tmp.cleanup()

    def cfg(self, dry=False):
        return gc.Config(repos_root=self.repos, log_dir=self.logs, dry_run=dry)

    def branches(self):
        return set(git(self.repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").split())

    def run_gc(self, dry=False, now=None):
        out = io.StringIO()
        pushes = []
        rc = gc.run_all(self.cfg(dry), now=now or self.now, out=out,
                        pusher=lambda *a: (pushes.append(a), (True, "test"))[1])
        return rc, out.getvalue(), pushes

    def branch_with_commit(self, name, when=None, push=True):
        git(self.repo, "checkout", "-q", "-b", name, "main")
        commit(self.repo, f"{name}.txt", when=when)
        if push:
            git(self.repo, "push", "-q", "-u", "origin", name)
        git(self.repo, "checkout", "-q", "main")


class BranchRules(Base):
    def test_branch_rules(self):
        self.branch_with_commit("merged-ff")
        git(self.repo, "merge", "-q", "--ff-only", "merged-ff")
        git(self.repo, "push", "-q", "origin", "main")

        git(self.repo, "checkout", "-q", "-b", "squashed", "main")
        commit(self.repo, "s1.txt")
        commit(self.repo, "s2.txt")
        git(self.repo, "push", "-q", "-u", "origin", "squashed")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--squash", "squashed")
        git(self.repo, "commit", "-q", "-m", "squash")
        git(self.repo, "push", "-q", "origin", "main")

        self.branch_with_commit("gone-old", when=self.now - 10 * DAY)
        self.branch_with_commit("gone-new", when=self.now - 2 * DAY)
        git(self.repo, "push", "-q", "origin", "--delete", "gone-old", "gone-new")

        self.branch_with_commit("unpushed")
        git(self.repo, "checkout", "-q", "unpushed")
        commit(self.repo, "extra.txt", when=self.now - 30 * DAY)
        git(self.repo, "checkout", "-q", "main")

        self.branch_with_commit("local-only", when=self.now - 30 * DAY, push=False)
        git(self.repo, "branch", "local-merged", "main")
        git(self.repo, "branch", "master", "main")

        before = self.branches()
        rc, out, pushes = self.run_gc(dry=True)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.branches(), before, "dry run must not delete")
        self.assertIn("would delete branch merged-ff", out)

        rc, out, pushes = self.run_gc()
        self.assertEqual(rc, 0, out)
        self.assertEqual(pushes, [])
        self.assertEqual(self.branches(), {"main", "master", "gone-new", "unpushed", "local-only"}, out)

    def test_recent_branch_kept(self):
        git(self.repo, "branch", "fresh", "main")
        rc, out, _ = self.run_gc(now=time.time())
        self.assertIn("fresh", self.branches())
        self.assertIn("touched in the last 24 h", out)

    def test_checked_out_branch_kept(self):
        git(self.repo, "checkout", "-q", "-b", "current", "main")
        rc, out, _ = self.run_gc()
        self.assertIn("current", self.branches())
        self.assertIn("main", self.branches())


class WorktreeRules(Base):
    def add_wt(self, name, branch, where=None):
        path = (where or self.wtdir) / name
        git(self.repo, "worktree", "add", "-q", "-b", branch, str(path), "main")
        return path

    def lock(self, path, pid, start_epoch):
        stamp = datetime.fromtimestamp(start_epoch, timezone.utc).strftime("%a %b %d %H:%M:%S %Y")
        git(self.repo, "worktree", "lock", "--reason", f"claude session x (pid {pid} start {stamp})", str(path))

    def test_worktrees(self):
        clean = self.add_wt("clean", "wt-clean")
        dirty = self.add_wt("dirty", "wt-dirty")
        (dirty / "notes.txt").write_text("unsaved")
        live = self.add_wt("live", "wt-live")
        me = gc.process_start(os.getpid())
        self.assertIsNotNone(me)
        self.lock(live, os.getpid(), me)
        dead = self.add_wt("dead", "wt-dead")
        self.lock(dead, 999_999, time.time() - DAY)
        reused = self.add_wt("reused", "wt-reused")  # pid alive but started at another time
        self.lock(reused, os.getpid(), me - 3600)
        unmerged = self.add_wt("unmerged", "wt-unmerged")
        commit(unmerged, "work.txt")
        outside = self.add_wt("outside", "wt-outside", where=Path(self.tmp.name))

        rc, out, _ = self.run_gc(dry=True)
        self.assertTrue(clean.exists() and dead.exists())
        self.assertIn("would remove worktree clean", out)

        rc, out, pushes = self.run_gc()
        self.assertEqual(rc, 0, out)
        self.assertFalse(clean.exists(), out)
        self.assertFalse(dead.exists(), out)
        self.assertFalse(reused.exists(), out)
        self.assertTrue(dirty.exists() and (dirty / "notes.txt").exists())
        self.assertTrue(live.exists())
        self.assertTrue(unmerged.exists())
        self.assertTrue(outside.exists())
        left = self.branches()
        for gone in ("wt-clean", "wt-dead", "wt-reused"):
            self.assertNotIn(gone, left)
        for kept in ("wt-dirty", "wt-live", "wt-unmerged", "wt-outside"):
            self.assertIn(kept, left)
        porcelain = git(self.repo, "worktree", "list", "--porcelain")
        self.assertIn("locked claude session x", porcelain)  # the live lock stays

    def test_stale_lock_cleared_on_kept_worktree(self):
        wt = self.add_wt("keepme", "wt-keepme")
        commit(wt, "work.txt")
        self.lock(wt, 999_999, time.time() - DAY)
        rc, out, _ = self.run_gc()
        self.assertTrue(wt.exists())
        self.assertNotIn("locked", git(self.repo, "worktree", "list", "--porcelain"))

    def test_prune_missing_dir(self):
        wt = self.add_wt("gone", "wt-gone")
        subprocess.run(["rm", "-rf", str(wt)], check=True)
        rc, out, _ = self.run_gc()
        self.assertNotIn(str(wt), git(self.repo, "worktree", "list", "--porcelain"))


class Failures(Base):
    def test_fetch_failure_pushes(self):
        git(self.repo, "remote", "set-url", "origin", str(Path(self.tmp.name) / "missing.git"))
        rc, out, pushes = self.run_gc()
        self.assertEqual(rc, 1)
        self.assertEqual(len(pushes), 1)
        self.assertIn("fetch failed", pushes[0][1])

    def test_stale_origin_head(self):
        # origin/HEAD left pointing at a branch the remote no longer has (master -> main rename)
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
        git(self.repo, "branch", "done", "main")
        rc, out, pushes = self.run_gc()
        self.assertEqual(rc, 0, out)
        self.assertNotIn("done", self.branches())

    def test_dry_run_never_pushes(self):
        git(self.repo, "remote", "set-url", "origin", str(Path(self.tmp.name) / "missing.git"))
        rc, out, pushes = self.run_gc(dry=True)
        self.assertEqual(rc, 1)
        self.assertEqual(pushes, [])


class Locks(unittest.TestCase):
    def test_lock_parsing(self):
        self.assertFalse(gc.lock_is_stale(None))
        self.assertFalse(gc.lock_is_stale(""))
        self.assertFalse(gc.lock_is_stale("initializing"))
        self.assertTrue(gc.lock_is_stale("claude session a (pid 5 start Wed Dec 16 12:31:52 2026)",
                                         starter=lambda pid: None))
        t = datetime(2026, 12, 16, 12, 31, 52, tzinfo=timezone.utc).timestamp()
        self.assertFalse(gc.lock_is_stale("claude session a (pid 5 start Wed Dec 16 12:31:52 2026)",
                                          starter=lambda pid: t))
        self.assertTrue(gc.lock_is_stale("claude session a (pid 5 start Wed Dec 16 12:31:52 2026)",
                                         starter=lambda pid: t - 100))
        self.assertFalse(gc.lock_is_stale("claude session a (pid 5 start Wed Dec 16 12:31:52 2026)",
                                          starter=lambda pid: -1.0))

    def test_parse_worktrees(self):
        wts = gc.parse_worktrees("worktree /a\nHEAD 1\nbranch refs/heads/main\n\n"
                                 "worktree /b\nHEAD 2\ndetached\nlocked \"x\\ny\"\nprunable gone\n")
        self.assertEqual(wts[0].branch, "main")
        self.assertIsNone(wts[1].branch)
        self.assertEqual(wts[1].locked, "x\ny")
        self.assertTrue(wts[1].prunable)


if __name__ == "__main__":
    unittest.main()
