#!/usr/bin/env python3
"""Tests for bin/eos, run against a real gh binary and a local fake GitHub API.

    python3 tests/test_eos.py

EOS_TEST_GH    gh binary to use    (default: gh on PATH)
EOS_TEST_BASH  bash to run eos in  (default: bash on PATH; macOS ships 3.2 as /bin/bash)

Exit status: 0 passed, 1 failed, 3 inconclusive (gh missing, or gh asked the
fake API for something it does not know).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_github import FakeGitHub, release  # noqa: E402

EOS = Path(__file__).resolve().parent.parent / "bin" / "eos"
GH = shutil.which(os.environ.get("EOS_TEST_GH", "gh"))
BASH = shutil.which(os.environ.get("EOS_TEST_BASH", "bash"))
UNSUPPORTED = []

RELEASES = [
    release("v9.10.0", "Eos-v9.10.0-Mac.pkg", "Eos-v9.10.0-PC.exe"),
    release("v9.9.1", "Eos-v9.9.1-Mac.pkg", "Eos-v9.9.1-Mac.dmg", "Eos-v9.9.1-PC.exe"),
    release("v9.9.0", "Eos-v9.9.0-Mac.pkg"),
    release("v8.2.0", "Eos-v8.2.0-Mac.pkg", "Eos-v8.2.0-PC.exe"),
    release("v8.10.0", "Eos-v8.10.0-Mac.pkg", "Eos-v8.10.0-PC.exe"),
    release("v8.11.0", "Eos-v8.11.0-Mac.pkg", draft=True),
    release("v8.12.0", "Eos-v8.12.0-Mac.pkg", prerelease=True),
]


class Base(unittest.TestCase):
    def setUp(self):
        # Short path: macOS limits Unix socket paths to about 100 characters.
        self.tmp = Path(tempfile.mkdtemp(prefix="eos", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "eos"
        self.versions = self.home / "versions"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.env = {
            "PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.tmp), "EOS_HOME": str(self.home),
            "GH_CONFIG_DIR": str(self.tmp / "gh"), "GH_TOKEN": "test-token",
            "GH_NO_UPDATE_NOTIFIER": "1", "GH_TELEMETRY": "false", "DO_NOT_TRACK": "1",
            "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1",
        }

    def eos(self, *args, ok=True):
        p = subprocess.run([BASH, str(EOS), *args], env=self.env, text=True, capture_output=True,
                           timeout=60, stdin=subprocess.DEVNULL)
        detail = f"eos {' '.join(args)} exited {p.returncode}\n{p.stdout}{p.stderr}"
        self.assertEqual(p.returncode == 0, ok, detail)
        return p

    def put(self, tag, *names):
        for name in names or [f"Eos-{tag}-Mac.pkg"]:
            f = self.versions / tag / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("installer")

    def tree(self):
        """Every file and folder under EOS_HOME/versions, as relative paths."""
        return sorted(str(p.relative_to(self.versions)) for p in self.versions.rglob("*"))


class Local(Base):
    """Commands that only touch local files, with no gh installed."""

    def setUp(self):
        super().setUp()
        self.env["PATH"] = str(self.bin)
        for tool in ("ls", "sort", "tail", "grep", "find", "rm", "du", "cat", "mkdir", "mktemp", "mv"):
            (self.bin / tool).symlink_to(shutil.which(tool, path="/usr/bin:/bin"))

    def test_help(self):
        self.assertIn("eos latest", self.eos("--help").stdout)

    def test_remote_command_names_missing_gh(self):
        self.assertIn("missing dependency: gh", self.eos("get", "9.9.0", ok=False).stderr)

    def test_installed(self):
        self.assertIn("no installed versions", self.eos("installed").stdout)
        self.put("v9.9.0")
        self.assertIn("v9.9.0", self.eos("installed").stdout)

    def test_rm(self):
        self.put("v9.9.0")
        self.put("v9.10.0")
        self.eos("rm", "9.9.0")
        self.assertEqual(self.tree(), ["v9.10.0", "v9.10.0/Eos-v9.10.0-Mac.pkg"])
        self.eos("rm", "9.9.0", ok=False)

    def test_rm_stays_inside_versions(self):
        self.put("v9.9.0")
        outside = self.home / "keep"
        outside.mkdir()
        self.eos("rm", "v9.9.0/../../keep", ok=False)
        self.assertTrue(outside.is_dir())

    def test_clean_keeps_newest_by_version_number(self):
        for tag in ("v9.9.0", "v9.10.0", "v8.2.0"):
            self.put(tag)
        self.eos("clean")
        self.assertEqual(self.tree(), ["v9.10.0", "v9.10.0/Eos-v9.10.0-Mac.pkg"])

    def test_clean_ignores_newer_folder_without_installer(self):
        self.put("v9.9.0")
        (self.versions / "v9.10.0").mkdir()
        self.eos("clean")
        self.assertEqual(self.tree(), ["v9.9.0", "v9.9.0/Eos-v9.9.0-Mac.pkg"])

    def test_clean_ignores_stray_entries(self):
        self.put("v9.9.0")
        (self.versions / "zzz-notes.txt").write_text("mine")
        self.eos("clean")
        self.assertEqual(self.tree(), ["v9.9.0", "v9.9.0/Eos-v9.9.0-Mac.pkg", "zzz-notes.txt"])

    def test_clean_with_nothing_to_keep_deletes_nothing(self):
        (self.versions / "v9.9.0").mkdir(parents=True)
        self.eos("clean")
        self.assertEqual(self.tree(), ["v9.9.0"])


class WithGh(Base):
    """What eos relies on gh to do. These run again for every new gh release."""

    def setUp(self):
        super().setUp()
        (self.bin / "gh").symlink_to(GH)
        sock = self.tmp / "s"
        self.github = FakeGitHub(str(sock), RELEASES, latest="v9.10.0")
        self.addCleanup(self.finish)
        (self.tmp / "gh").mkdir()
        (self.tmp / "gh" / "config.yml").write_text(f"version: 1\nhttp_unix_socket: {sock}\n")

    def finish(self):
        UNSUPPORTED.extend(self.github.unsupported)
        self.github.close()

    def assertDownloaded(self, *paths):
        files = [p for p in self.tree() if (self.versions / p).is_file()]
        self.assertEqual(files, sorted(paths))
        for p in paths:
            tag, name = p.split("/")
            self.assertEqual((self.versions / p).read_bytes(), FakeGitHub.content(tag, name))
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ["versions"])

    def test_list(self):
        out = self.eos("list").stdout
        for tag in ("v9.10.0", "v8.2.0"):
            self.assertIn(tag, out)

    def test_get_mac_is_only_the_pkg(self):
        self.eos("get", "9.9.1")
        self.assertDownloaded("v9.9.1/Eos-v9.9.1-Mac.pkg")

    def test_get_pc_joins_mac_in_one_folder(self):
        self.eos("get", "v9.9.1")
        self.eos("get", "--pc", "v9.9.1")
        self.assertDownloaded("v9.9.1/Eos-v9.9.1-Mac.pkg", "v9.9.1/Eos-v9.9.1-PC.exe")

    def test_get_again_replaces_the_file(self):
        self.put("v9.9.0")
        self.eos("get", "9.9.0")
        self.assertDownloaded("v9.9.0/Eos-v9.9.0-Mac.pkg")

    def test_latest(self):
        self.eos("latest")
        self.assertDownloaded("v9.10.0/Eos-v9.10.0-Mac.pkg")

    def test_latest_in_major_skips_drafts_and_prereleases(self):
        self.eos("latest", "--pc", "8")
        self.assertDownloaded("v8.10.0/Eos-v8.10.0-PC.exe")

    def test_latest_in_unknown_major_says_so(self):
        self.assertIn("no releases found for major version 7", self.eos("latest", "7", ok=False).stderr)

    def assertFailedGetLeaves(self, before, *args):
        p = self.eos("get", *args, ok=False)
        self.assertTrue(p.stderr.strip(), "a failed download must explain itself")
        self.assertEqual(self.tree() if self.versions.exists() else [], before)
        if self.home.exists():
            self.assertLessEqual({p.name for p in self.home.iterdir()}, {"versions"})

    def test_missing_release_leaves_nothing_behind(self):
        self.assertFailedGetLeaves([], "9.99.0")

    def test_missing_platform_leaves_nothing_behind(self):
        self.assertFailedGetLeaves([], "--pc", "9.9.0")

    def test_interrupted_download_keeps_the_old_file(self):
        self.put("v9.9.0")
        self.github.truncate = True
        self.assertFailedGetLeaves(["v9.9.0", "v9.9.0/Eos-v9.9.0-Mac.pkg"], "9.9.0")
        self.assertEqual((self.versions / "v9.9.0/Eos-v9.9.0-Mac.pkg").read_text(), "installer")


def main():
    if not GH or not BASH:
        print("inconclusive: gh or bash not found", file=sys.stderr)
        return 3
    print(subprocess.run([GH, "--version"], text=True, capture_output=True).stdout.splitlines()[0])
    print(subprocess.run([BASH, "--version"], text=True, capture_output=True).stdout.splitlines()[0])
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules["__main__"])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.wasSuccessful():
        return 0
    if UNSUPPORTED:
        print("inconclusive: gh made requests the fake API does not know:", file=sys.stderr)
        for request in sorted(set(UNSUPPORTED)):
            print(f"  {request}", file=sys.stderr)
        return 3
    return 1


if __name__ == "__main__":
    sys.exit(main())
