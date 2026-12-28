"""Verify the website without network access or third-party packages.

Usage: python scripts/verify.py

Runs its own tests first and then checks the working tree. Every problem is printed
as "file:line: message"; the exit code is 1 if there is any.
"""

import posixpath
import re
import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SITE_URL = "https://adrianpascarella.github.io/simracerap/"

# What GitHub Pages is meant to serve. Anything else must be in _config.yml's `exclude`.
SITE_SUFFIXES = {".html", ".css", ".svg", ".png", ".jpg", ".webp", ".ico", ".woff2"}
BINARY_SUFFIXES = {".png", ".jpg", ".webp", ".ico", ".woff2"}  # Everything else is text.

VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "source", "track", "wbr",
}

# The repository is public: none of this may appear in any file.
PRIVATE = [
    ("absolute local path", re.compile(
        r"\b[A-Za-z]:(?:\\+|/)\w|(?<![\w.])(?:/mnt)?(?:/[a-z])?/(?:home|Users)/\w"
    )),
    ("e-mail address", re.compile(r"\b[\w.+-]+@(?!\dx\.)[\w-]+(?:\.[\w-]+)+\b")),
    ("IP address", re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?!\w|\.\d)")),
    ("token or key", re.compile(
        r"\b(?:gh[pousr]_|github_pat_|AIza|ya29\.|GOCSPX-|sk-)[\w-]{10,}"
        r"|(?<![\w/])1(?://|%2F%2F)[\w-]{20,}"  # Google refresh token
        r"|-----BEGIN [A-Z ]*PRIVATE KEY"
    )),
]


class Page(HTMLParser):
    """One parsed page: its problems, its ids and the links to resolve later."""

    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.problems = []  # (line, message)
        self.links = []  # (line, url)
        self.ids = set()
        self.current = []  # (line, href) of the links marked as the current page
        self.metas = {}
        self.lang = None
        self.title = ""
        self.redirect = False
        self.doctype = False
        self.counts = {"h1": 0, "main": 0, "title": 0}
        self._open = []  # (tag, line)
        self.feed(text)
        self.close()
        for tag, line in self._open:
            self.problems.append((line, f"<{tag}> is never closed"))
        self._check_document()

    def _problem(self, message):
        self.problems.append((self.getpos()[0], message))

    def handle_decl(self, decl):
        self.doctype = self.doctype or decl.lower() == "doctype html"

    def handle_starttag(self, tag, attrs):
        line = self.getpos()[0]
        if tag not in VOID:
            self._open.append((tag, line))
        names = [name for name, _ in attrs]
        for name in sorted({n for n in names if names.count(n) > 1}):
            self._problem(f"<{tag}> repeats the attribute {name}")
        attrs = {name: value or "" for name, value in attrs}

        if tag in self.counts and not self._in_foreign():
            self.counts[tag] += 1
        if tag == "script" or any(name.startswith("on") for name in attrs):
            self._problem("JavaScript is not allowed on this site")
        if tag == "img" and "alt" not in attrs:
            self._problem("<img> has no alt")
        if tag == "html":
            self.lang = attrs.get("lang")
        if "id" in attrs:
            if attrs["id"] in self.ids:
                self._problem(f"duplicate id: {attrs['id']}")
            self.ids.add(attrs["id"])
        if tag == "meta":
            self._meta(line, attrs)
        for name in ("href", "src", "poster"):
            if name in attrs:
                self.links.append((line, attrs[name]))
        for candidate in attrs.get("srcset", "").split(","):
            if candidate.strip():
                self.links.append((line, candidate.split()[0]))
        self._css(line, attrs.get("style", ""))
        if attrs.get("aria-current") == "page":
            self.current.append((line, attrs.get("href", "")))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        # HTML ignores the slash in <p/>, so the element stays open; SVG honours it.
        if self._in_foreign():
            self._open.pop()

    def _in_foreign(self):
        return any(tag in ("svg", "math") for tag, _ in self._open)

    def _css(self, line, text):
        self.links += [(line + offset - 1, url) for offset, url in css_links(text)]

    def handle_endtag(self, tag):
        if self._open and self._open[-1][0] == tag:
            self._open.pop()
        elif any(tag == name for name, _ in self._open):
            while self._open[-1][0] != tag:
                name, line = self._open.pop()
                self.problems.append((line, f"<{name}> is not closed before </{tag}>"))
            self._open.pop()
        else:
            self._problem(f"</{tag}> closes nothing")

    def handle_data(self, data):
        tag = self._open[-1][0] if self._open else None
        if tag == "title" and not self._in_foreign():
            self.title += data
        elif tag == "style":
            self._css(self.getpos()[0], data)

    def _meta(self, line, attrs):
        if "charset" in attrs:
            self.metas["charset"] = attrs["charset"].lower()
        elif attrs.get("http-equiv", "").lower() == "refresh":
            self.redirect = True
            match = re.fullmatch(r"\s*0\s*;\s*url=(\S+)\s*", attrs.get("content", ""), re.I)
            if match:
                self.links.append((line, match[1]))
            else:
                self._problem("the redirect must be immediate: content=\"0; url=...\"")
        elif "name" in attrs:
            self.metas[attrs["name"].lower()] = attrs.get("content", "").strip()

    def _check_document(self):
        def require(condition, message):
            if not condition:
                self.problems.append((1, message))

        require(self.doctype, "no <!doctype html>")
        require(self.lang == "en", "<html> must have lang=\"en\"")
        require(self.metas.get("charset") == "utf-8", "no <meta charset=\"utf-8\">")
        require("width=device-width" in self.metas.get("viewport", ""), "no viewport")
        require(self.title.strip(), "no <title> text")
        for tag, count in self.counts.items():
            require(count == 1, f"expected one <{tag}>, found {count}")
        if not self.redirect:
            require(self.metas.get("description"), "no meta description")


def private_data(text):
    return [f"private data: {name}" for name, pattern in PRIVATE if pattern.search(text)]


def css_problems(text):
    """Unbalanced blocks, which silently drop the rules after them, and text sizes in px."""
    # Blank out comments and strings, keeping the line numbers.
    clean = re.sub(
        r"/\*.*?\*/|\"[^\"\n]*\"|'[^'\n]*'",
        lambda m: re.sub(r"[^\n]", " ", m[0]),
        text,
        flags=re.S,
    )
    problems, opened = [], []
    for number, line in enumerate(clean.splitlines(), 1):
        if "/*" in line:
            problems.append((number, "comment is never closed"))
        if re.search(r"\bfont(?:-size)?\s*:[^;}]*\dpx", line):
            message = "text size in px ignores the size set in the browser"
            problems.append((number, message))
        for char in line:
            if char == "{":
                opened.append(number)
            elif char == "}" and opened:
                opened.pop()
            elif char == "}":
                problems.append((number, "} closes nothing"))
    return problems + [(number, "{ is never closed") for number in opened]


def css_links(text):
    text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
    pattern = r"url\(\s*[\"']?([^\"')]+)|@import\s+[\"']([^\"']+)"
    return [
        (text.count("\n", 0, match.start()) + 1, (match[1] or match[2]).strip())
        for match in re.finditer(pattern, text)
    ]


def resolve(source, url):
    """The file a relative `url` found in `source` leads to, as a path from the root."""
    if url.startswith(SITE_URL):
        source, url = "index.html", url[len(SITE_URL):]
    path = unquote(urlsplit(url).path)
    if not path:
        return source
    path = posixpath.join(posixpath.dirname(source), path)
    if path.endswith(("/", "/.", "/..")) or path in (".", ".."):
        path = posixpath.join(path, "index.html")
    return posixpath.normpath(path)


def link_problem(source, url, served, pages):
    """Why `url`, found in the file `source`, does not work; None if it does."""
    parts = urlsplit(url.removeprefix(SITE_URL))
    if parts.scheme == "data":
        return None
    if parts.scheme or parts.netloc:
        if parts.scheme != "https":
            return f"external link is not https: {url}"
        return None  # Checking it would need the network.
    if parts.path.startswith("/"):
        return f"root-relative link leaves the site's folder: {url}"
    path = resolve(source, url)
    # Compared as text: Pages is case-sensitive, Windows is not.
    if path not in served and path != source:
        return f"broken link: {url}"
    fragment = unquote(parts.fragment)
    # "#top" always works, even if no element has that id.
    if fragment and fragment.lower() != "top" and path in pages:
        if fragment not in pages[path].ids:
            return f"broken anchor: {url}"
    return None


def read_config(config):
    """The `exclude` list of _config.yml and the problems found reading it.

    Only a plain list of paths is supported. Anything else is a problem, because a
    misread list could publish work files without notice.
    """
    excluded, problems, in_list, indent = [], [], False, None
    for number, line in enumerate(config.splitlines(), 1):
        item = re.fullmatch(r"( *)- +([\"']?)([\w./ -]+?)\2(?:\s+#.*)?\s*", line)
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if re.fullmatch(r"exclude:\s*(?:#.*)?", line) and not in_list:
            in_list = True
        elif item and in_list and indent in (None, item[1]):
            indent = item[1]
            excluded.append(item[3])
        else:
            problems.append((number, "only a plain exclude list is supported"))
    return excluded, problems


def is_published(path, excluded):
    """Whether Pages (Jekyll) would serve `path`."""
    if any(part[0] in "._#" or part[-1] == "~" for part in path.split("/")):
        return False
    return not any(
        path == item.rstrip("/") or path.startswith(item.rstrip("/") + "/")
        for item in excluded
    )


def check(files):
    """All the problems of a site given as {relative posix path: bytes}."""
    problems = []
    texts = {}
    for path, data in sorted(files.items()):
        if Path(path).suffix in BINARY_SUFFIXES:
            # Images can carry an author or a path in their metadata.
            metadata = b"\n".join(re.findall(rb"[ -~]{12,}", data)).decode("ascii")
            problems += [(path, 1, message) for message in private_data(metadata)]
            continue
        try:
            texts[path] = data.decode("utf-8").replace("\r\n", "\n")
        except UnicodeDecodeError:
            problems.append((path, 1, "is not UTF-8"))

    if "index.html" not in files:
        problems.append(("index.html", 1, "is missing"))
    excluded, config_problems = read_config(texts.get("_config.yml", ""))
    problems += [("_config.yml", line, message) for line, message in config_problems]
    if ".nojekyll" in files:
        message = "would turn off Jekyll, and with it the exclude list"
        problems.append((".nojekyll", 1, message))
    served = {path for path in files if is_published(path, excluded)}
    pages = {path: Page(text) for path, text in texts.items() if path.endswith(".html")}

    for path, page in pages.items():
        problems += [(path, line, message) for line, message in page.problems]
        for line, href in page.current:
            if resolve(path, href) != path:
                problems.append((path, line, f"aria-current marks another page: {href}"))

    for path, text in texts.items():
        if path.endswith(".html"):
            links = pages[path].links
        elif path.endswith(".css"):
            problems += [(path, line, message) for line, message in css_problems(text)]
            links = css_links(text)
        else:
            links = []
        for line, url in links:
            message = link_problem(path, url, served, pages)
            if message:
                problems.append((path, line, message))
        for number, content in enumerate(text.splitlines(), 1):
            problems += [(path, number, message) for message in private_data(content)]

    for path in served:
        if Path(path).suffix not in SITE_SUFFIXES:
            problems.append((path, 1, "would be published: add it to exclude in _config.yml"))
        for item in excluded:
            if path.startswith(item.rstrip("/")):
                message = f"Jekyll may apply the exclude entry {item} to this name too"
                problems.append((path, 1, message))
    return sorted(problems)


def git_names(*options):
    output = subprocess.run(
        ["git", "ls-files", "-z", *options], cwd=ROOT, check=True, capture_output=True
    ).stdout
    return {name for name in output.decode("utf-8").split("\0") if name}


def main():
    sys.dont_write_bytecode = True
    suite = unittest.defaultTestLoader.discover(str(Path(__file__).parent), "test_*.py")
    result = unittest.TextTestRunner(verbosity=0).run(suite)
    if not result.testsRun:
        print("FAILED: no tests were found")
        return 1

    # Ignored files never reach Pages. New ones only do once they are in git.
    new = git_names("--others", "--exclude-standard")
    names = git_names("--cached") | new
    files = {name: (ROOT / name).read_bytes() for name in names if (ROOT / name).is_file()}
    problems = check(files)
    for path, line, message in problems:
        print(f"{path}:{line}: {message}")
    if problems or not result.wasSuccessful():
        print(f"FAILED: {len(problems)} problem(s) in the site")
        return 1
    for name in sorted(new):
        print(f"Note: {name} is not in git yet")
    print(f"OK: {len(files)} files checked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
