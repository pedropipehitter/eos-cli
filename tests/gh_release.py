#!/usr/bin/env python3
"""Download the official gh binary for one version and print its path.

    python3 tests/gh_release.py <version> <folder>
"""
import hashlib
import platform
import re
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

RELEASES = "https://github.com/cli/cli/releases"


def fetch(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()


def newest():
    """The newest released gh version, read from its git tags (no API rate limit)."""
    p = subprocess.run(["git", "ls-remote", "--tags", "https://github.com/cli/cli"], text=True, capture_output=True)
    versions = re.findall(r"refs/tags/v(\d+)\.(\d+)\.(\d+)$", p.stdout, re.M)
    if p.returncode != 0 or not versions:
        raise OSError(f"could not read gh versions: {p.stderr.strip()}")
    return ".".join(map(str, max(tuple(map(int, v)) for v in versions)))


def download(version, folder):
    machine = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}[platform.machine().lower()]
    system, kind = ("macOS", "zip") if sys.platform == "darwin" else ("linux", "tar.gz")
    name = f"gh_{version}_{system}_{machine}"
    base = f"{RELEASES}/download/v{version}"
    archive = Path(folder) / f"{name}.{kind}"
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.write_bytes(fetch(f"{base}/{archive.name}"))
    sums = dict(reversed(line.split()) for line in fetch(f"{base}/gh_{version}_checksums.txt").decode().splitlines())
    if hashlib.sha256(archive.read_bytes()).hexdigest() != sums.get(archive.name):
        raise OSError(f"checksum mismatch for {archive.name}")
    member = f"{name}/bin/gh"
    with (zipfile.ZipFile(archive) if kind == "zip" else tarfile.open(archive)) as a:
        data = a.read(member) if kind == "zip" else a.extractfile(member).read()
    gh = Path(folder) / f"gh-{version}"
    gh.write_bytes(data)
    gh.chmod(0o755)
    return gh


if __name__ == "__main__":
    print(download(sys.argv[1], sys.argv[2]))
