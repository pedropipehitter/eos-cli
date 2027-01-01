#!/usr/bin/env python3
"""Check whether a new gh release still works with eos.

Compares the newest gh with the version in tests/gh-version. If they differ,
runs tests/test_eos.py with both and reports one of:

  unchanged     nothing new
  passes        the new version works: the recorded version can be raised
  breaks        the new version fails and the recorded one passes
  update-check  the new version asks the fake API for something it does not know
  inconclusive  download trouble, or the recorded version does not pass either

With --report, "passes", "breaks" and "update-check" each keep one open issue
per gh version in $GITHUB_REPOSITORY, using $GITHUB_TOKEN.
"""
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import gh_release

HERE = Path(__file__).resolve().parent
TITLES = {
    "passes": "gh {} works with eos: raise the recorded version",
    "breaks": "gh {} breaks eos",
    "update-check": "gh {} needs an update to the fake GitHub API in tests",
}


def classify(recorded_status, new_status):
    """Turn the two exit codes of test_eos.py into a verdict."""
    if recorded_status != 0 or new_status not in (0, 1, 3):
        return "inconclusive"
    return {0: "passes", 1: "breaks", 3: "update-check"}[new_status]


def run_tests(gh):
    p = subprocess.run([sys.executable, str(HERE / "test_eos.py")], text=True, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, env={**os.environ, "EOS_TEST_GH": str(gh)})
    print(p.stdout)
    return p.returncode, p.stdout


def check(recorded, newest=None):
    """Return (verdict, new version, details)."""
    try:
        newest = newest or gh_release.newest()
        if newest == recorded:
            return "unchanged", newest, ""
        with tempfile.TemporaryDirectory() as folder:
            old_gh, new_gh = (gh_release.download(v, folder) for v in (recorded, newest))
            old_status, _ = run_tests(old_gh)
            new_status, output = run_tests(new_gh)
    except OSError as e:  # includes every urllib error
        return "inconclusive", newest, str(e)
    return classify(old_status, new_status), newest, output


def api(method, path, body=None):
    request = urllib.request.Request(
        f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{os.environ['GITHUB_REPOSITORY']}{path}",
        method=method, data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=60) as r:
        return json.load(r)


def report(verdict, recorded, newest, details, api=api):
    """Open one issue per gh version, and reuse the open 'works' issue for newer versions."""
    title = TITLES[verdict].format(newest)
    issues = [i for i in api("GET", "/issues?state=all&per_page=100") if "pull_request" not in i]
    if any(i["title"] == title for i in issues):
        return "already reported"
    body = (f"Recorded version: {recorded} (`tests/gh-version`)\nNew version: {newest}\n\n"
            f"Release notes: {gh_release.RELEASES}/tag/v{newest}\n")
    if verdict == "passes":
        body += f"\nThe tests pass with both. To accept it, change `tests/gh-version` to `{newest}`.\n"
        start, end = TITLES["passes"].split("{}")
        for i in issues:
            if i["state"] == "open" and i["title"].startswith(start) and i["title"].endswith(end):
                api("PATCH", f"/issues/{i['number']}", {"title": title, "body": body})
                return f"updated issue {i['number']}"
    else:
        body += f"\nThe tests pass with {recorded} and not with {newest}.\n\n```\n{details[-6000:]}\n```\n"
    return f"opened issue {api('POST', '/issues', {'title': title, 'body': body})['number']}"


def main():
    recorded = (HERE / "gh-version").read_text().strip()
    verdict, newest, details = check(recorded)
    print(f"{verdict}: recorded gh {recorded}, newest {newest or 'unknown'}")
    if verdict == "inconclusive":
        reason = details.strip().splitlines()[-1] if details.strip() else "the recorded version did not pass"
        print(f"::warning::gh check was inconclusive: {reason}")
    elif verdict in TITLES and "--report" in sys.argv[1:]:
        print(report(verdict, recorded, newest, details))


if __name__ == "__main__":
    main()
