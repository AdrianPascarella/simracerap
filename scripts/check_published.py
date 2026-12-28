"""Check that GitHub Pages serves exactly what is on origin/main. Needs the network.

Usage: python scripts/check_published.py [--wait SECONDS]

Compares every published file byte by byte and checks that nothing else is served, not
even what earlier commits deleted. Run it after each push to main; --wait keeps trying
while Pages deploys. The CDN can hand out an old copy for 10 minutes, whatever the query
string says, so only a failure after --wait 660 is certain.
"""

import argparse
import http.client
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from verify import ROOT, SITE_URL, is_published, read_config


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def fetch(path):
    """(status, body) of a path of the site."""
    try:
        with urllib.request.urlopen(SITE_URL + quote(path), timeout=20) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, b""


def compare(files, deleted, fetch=fetch):
    """Problems of the published site against {path: bytes} and the deleted paths."""
    excluded, _ = read_config(files.get("_config.yml", b"").decode("utf-8"))
    paths = sorted({*files, *deleted})
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(fetch, paths))
    problems = []
    for path, (status, body) in zip(paths, answers):
        if path not in files or not is_published(path, excluded):
            if status != 404:
                problems.append(f"{path}: must not be served, but answers {status}")
        elif status != 200:
            problems.append(f"{path}: answers {status}")
        elif body != files[path]:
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
    log = git("log", "--diff-filter=D", "--no-renames", "--name-only", "--format=", "-z", commit)
    deleted = {name for name in log.decode("utf-8").split("\0") if name}

    while True:
        try:
            problems = compare(files, deleted)
        # No connection, DNS failure, timeout or an answer cut short.
        except (OSError, http.client.HTTPException) as error:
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
