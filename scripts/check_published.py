"""Check that GitHub Pages serves exactly what is on origin/main. Needs the network.

Usage: python scripts/check_published.py [--wait SECONDS]

Compares every published file byte by byte and checks that the rest is not served.
Run it after each push to main; --wait keeps trying while Pages deploys.
"""

import argparse
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import quote

from verify import ROOT, SITE_URL, excluded_paths, is_published


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def fetch(path):
    """(status, body) of a path of the site; the query avoids the CDN's cache."""
    url = f"{SITE_URL}{quote(path)}?check={time.time_ns()}"
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, b""


def compare(files, fetch=fetch):
    """Problems of the published site against {path: bytes}."""
    excluded = excluded_paths(files.get("_config.yml", b"").decode("utf-8"))
    problems = []
    for path, expected in sorted(files.items()):
        status, body = fetch(path)
        if not is_published(path, excluded):
            if status != 404:
                problems.append(f"{path}: must not be served, but answers {status}")
        elif status != 200:
            problems.append(f"{path}: answers {status}")
        elif body != expected:
            problems.append(f"{path}: is not the version on origin/main")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wait", type=int, default=0, metavar="SECONDS")
    deadline = time.monotonic() + parser.parse_args().wait

    git("fetch", "--quiet", "origin", "main")
    commit = git("rev-parse", "FETCH_HEAD").decode().strip()
    names = git("ls-tree", "-r", "-z", "--name-only", commit).decode("utf-8").split("\0")
    files = {name: git("show", f"{commit}:{name}") for name in names if name}

    while True:
        try:
            problems = compare(files)
        except OSError as error:  # No connection, DNS failure or timeout.
            problems = [f"could not reach the site: {error}"]
        if not problems or time.monotonic() >= deadline:
            break
        time.sleep(10)

    for problem in problems:
        print(problem)
    if problems:
        print(f"FAILED: the site does not match {commit[:7]}")
        return 1
    print(f"OK: the site serves {commit[:7]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
