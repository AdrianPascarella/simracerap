"""Each check must fail on a site broken on purpose. Nothing here touches the real pages."""

import unittest

from check_published import compare
from verify import SITE_URL, check, is_published, read_config

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Title</title>
<meta name="description" content="Description">
<link rel="stylesheet" href="style.css">
</head>
<body>
<a href="#main">Skip</a>
<main id="main">
<h1>Heading</h1>
<p>Text</p>
<a href="other.html#main">Other</a>
</main>
</body>
</html>
"""
SITE = {
    "index.html": PAGE,
    "other.html": PAGE,
    "style.css": "/* it's { fine */\na { color: red; }\n",
    "_config.yml": "# Comment\nexclude:\n  - scripts/  # tools\n  - \"notes.md\"\n",
    "scripts/tool.py": "print()\n",
    "notes.md": "Notes\n",
}


def messages(**changes):
    """Problems of index.html after replacing text in it: messages(old=..., new=...)."""
    assert changes["old"] in PAGE
    return problems({"index.html": PAGE.replace(changes["old"], changes["new"], 1)})


def problems(changes):
    files = {name: text.encode("utf-8") for name, text in {**SITE, **changes}.items()}
    return [f"{path}:{line}: {message}" for path, line, message in check(files)]


class SiteTest(unittest.TestCase):
    def assert_found(self, found, *expected):
        self.assertEqual(found, list(expected))

    def test_good_site_has_no_problems(self):
        self.assertEqual(problems({}), [])

    def test_unclosed_tag(self):
        self.assert_found(
            messages(old="<p>Text</p>", new="<p>Text"),
            "index.html:14: <p> is not closed before </main>",
        )
        self.assert_found(
            messages(old="</html>", new=""), "index.html:2: <html> is never closed"
        )

    def test_stray_closing_tag(self):
        self.assert_found(
            messages(old="Text", new="Text</b>"), "index.html:14: </b> closes nothing"
        )

    def test_self_closing_syntax_does_not_close(self):
        self.assert_found(
            messages(old="<p>Text</p>", new="<p/>"),
            "index.html:14: <p> is not closed before </main>",
        )

    def test_repeated_attribute_and_id(self):
        self.assert_found(
            messages(old="<p>", new='<p class="a" class="b">'),
            "index.html:14: <p> repeats the attribute class",
        )
        self.assert_found(
            messages(old="<p>", new='<p id="main">'), "index.html:14: duplicate id: main"
        )

    def test_required_metadata(self):
        cases = [
            ("<!doctype html>", "", "no <!doctype html>"),
            (' lang="en"', "", '<html> must have lang="en"'),
            ('<meta charset="utf-8">', "", 'no <meta charset="utf-8">'),
            ("width=device-width", "width=980", "no viewport"),
            ("<title>Title</title>", "<title> </title>", "no <title> text"),
            ('content="Description"', 'content=""', "no meta description"),
            ("<h1>Heading</h1>", "", "expected one <h1>, found 0"),
        ]
        for old, new, message in cases:
            with self.subTest(message):
                self.assert_found(messages(old=old, new=new), f"index.html:1: {message}")

    def test_scripts_and_images_without_alt(self):
        message = "index.html:14: JavaScript is not allowed on this site"
        self.assert_found(messages(old="Text", new="<script></script>"), message)
        self.assert_found(messages(old="<p>", new='<p onclick="x()">'), message)
        self.assert_found(
            messages(old="Text", new='<img src="style.css">'), "index.html:14: <img> has no alt"
        )

    def test_links(self):
        cases = {
            "missing.html": "broken link: missing.html",
            "Other.html": "broken link: Other.html",  # Pages is case-sensitive.
            "other.html#gone": "broken anchor: other.html#gone",
            "#gone": "broken anchor: #gone",
            "/other.html": "root-relative link leaves the site's folder: /other.html",
            SITE_URL + "missing.html": f"broken link: {SITE_URL}missing.html",
            "http://example.com/": "external link is not https: http://example.com/",
        }
        for url, message in cases.items():
            with self.subTest(url):
                self.assert_found(
                    messages(old="other.html#main", new=url), f"index.html:15: {message}"
                )
        for url in (
            "https://example.com/", SITE_URL, SITE_URL + "other.html", SITE_URL + "#main",
            "./other.html", "./", "#top", "data:,",
        ):
            with self.subTest(url):
                self.assertEqual(messages(old="other.html#main", new=url), [])

    def test_links_to_files_that_are_not_served(self):
        for url in ("notes.md", "scripts/tool.py", "_draft.html"):
            with self.subTest(url):
                page = PAGE.replace("other.html#main", url)
                self.assert_found(
                    problems({"index.html": page, "_draft.html": PAGE}),
                    f"index.html:15: broken link: {url}",
                )

    def test_links_from_a_folder(self):
        page = PAGE.replace("style.css", "../style.css").replace("other.html", "../other.html")
        self.assertEqual(problems({"blog/a.html": page}), [])
        self.assert_found(
            problems({"blog/a.html": page.replace("../style.css", "style.css")}),
            "blog/a.html:8: broken link: style.css",
        )
        self.assert_found(
            problems({"blog/a.html": page.replace("../style.css", "../../style.css")}),
            "blog/a.html:8: broken link: ../../style.css",
        )

    def test_full_link_to_a_section_of_the_home_page(self):
        home = PAGE.replace("<p>", '<p id="only">')
        other = PAGE.replace("other.html#main", SITE_URL + "#only")
        self.assertEqual(problems({"index.html": home, "other.html": other}), [])
        self.assert_found(
            problems({"other.html": other.replace("<p>", '<p id="only">')}),
            f"other.html:15: broken anchor: {SITE_URL}#only",
        )

    def test_images_outside_href_and_src(self):
        for new in (
            '<img alt="" srcset="style.css 1x, gone.png 2x">',
            '<video poster="gone.png"></video>',
            '<b style="background: url(gone.png)">x</b>',
            "<style>a { background: url(gone.png); }</style>",
        ):
            with self.subTest(new):
                self.assert_found(
                    messages(old="Text", new=new), "index.html:14: broken link: gone.png"
                )

    def test_inline_svg(self):
        svg = '<svg role="img"><title>Icon</title><path d="M0 0"/></svg>'
        self.assertEqual(messages(old="Text", new=svg), [])
        self.assert_found(
            messages(old="Text", new=svg.replace("/>", ">")),
            "index.html:14: <path> is not closed before </svg>",
        )

    def test_redirects(self):
        def redirect(content):
            return messages(
                old='<meta name="description" content="Description">',
                new=f'<meta http-equiv="refresh" content="{content}">',
            )

        self.assertEqual(redirect("0; url=other.html"), [])
        self.assert_found(redirect("0; url=gone.html"), "index.html:7: broken link: gone.html")
        self.assertIn("must be immediate", redirect("5; url=other.html")[0])

    def test_aria_current_on_the_wrong_page(self):
        self.assert_found(
            messages(old='<a href="other.html#main">',
                     new='<a href="other.html" aria-current="page">'),
            "index.html:15: aria-current marks another page: other.html",
        )

    def test_aria_current_written_in_other_ways(self):
        page = PAGE.replace("style.css", "../style.css")
        for href in ("a.html", "./a.html", "../blog/a.html", SITE_URL + "blog/a.html"):
            with self.subTest(href):
                link = f'<a href="{href}" aria-current="page">'
                found = problems({"blog/a.html": page.replace('<a href="other.html#main">', link)})
                self.assertEqual(found, [])

    def test_css(self):
        self.assert_found(
            problems({"style.css": "a {\n"}), "style.css:1: { is never closed"
        )
        self.assert_found(problems({"style.css": "a {}\n}\n"}), "style.css:2: } closes nothing")
        self.assert_found(
            problems({"style.css": "a {}\n/* open\n"}), "style.css:2: comment is never closed"
        )
        self.assert_found(
            problems({"style.css": "/*\n*/\na { background: url('gone.png'); }\n"}),
            "style.css:3: broken link: gone.png",
        )

    def test_text_size_in_px(self):
        message = "style.css:1: text size in px ignores the size set in the browser"
        for rule in ("font: 17px/1.6 serif", "font-size: 17px", "font-size: clamp(1px, 1em, 2em)"):
            with self.subTest(rule):
                self.assert_found(problems({"style.css": f"a {{ {rule}; }}\n"}), message)
        self.assertEqual(problems({"style.css": "a { font: 1rem/1.6 b; margin: 1px; }\n"}), [])

    def test_work_files_would_be_published(self):
        message = "1: would be published: add it to exclude in _config.yml"
        self.assert_found(problems({"todo.txt": "Do\n"}), f"todo.txt:{message}")
        self.assert_found(
            problems({"_config.yml": "exclude:\n  - scripts/\n"}), f"notes.md:{message}"
        )
        self.assert_found(
            problems({"_nojekyll/a.py": "1\n", ".nojekyll": ""}),
            ".nojekyll:1: would turn off Jekyll, and with it the exclude list",
        )
        # Jekyll also compares the entries as plain prefixes.
        self.assert_found(
            problems({"notes.md.html": PAGE}),
            "notes.md.html:1: Jekyll may apply the exclude entry notes.md to this name too",
        )

    def test_private_data(self):
        # Built in pieces so that this file passes the check itself.
        cases = {
            "absolute local path": "C:" + "\\Users\\someone",
            "e-mail address": "someone" + "@example.com",
            "IP address": "192.168" + ".1.20",
            "token or key": "ghp_" + "a" * 36,
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assert_found(
                    problems({"notes.md": f"Notes\n{text}\n"}),
                    f"notes.md:2: private data: {name}",
                )
        harmless = "youtube.com/@channel https://a.b/home/c 1.2.3 logo@2x.png\n"
        self.assertEqual(problems({"notes.md": harmless}), [])

    def test_private_data_in_other_forms(self):
        for text in (
            "C:" + "\\\\Users\\\\someone",  # Escaped, as in Python or JSON.
            "/c/Us" + "ers/someone",
            "/mnt/c/Us" + "ers/someone",
            "The server is 192.168" + ".1.20.",
            '"1/' + "/0g" + "a" * 30 + '"',  # Google refresh token.
            "refresh_token:1/" + "/0g" + "a" * 30,
            "refresh_token=1%2F" + "%2F0g" + "a" * 30,
        ):
            with self.subTest(text):
                self.assertIn("private data", str(problems({"notes.md": text})))

    def test_private_data_in_any_text_file(self):
        for name in (".env.local", "scripts/a.toml", ".github/w.yaml"):
            with self.subTest(name):
                self.assert_found(
                    problems({name: "ghp_" + "a" * 36}),
                    f"{name}:1: private data: token or key",
                )

    def test_private_data_inside_an_image(self):
        files = {name: text.encode("utf-8") for name, text in SITE.items()}
        files["a.png"] = b"\x89PNG\0\xff tEXtAuthor\0" + b"someone" + b"@example.com\0\x01"
        self.assertEqual(check(files), [("a.png", 1, "private data: e-mail address")])
        files["a.png"] = b"\x89PNG\0\xffC:/a\0\xffa@" + b"b.cd\x01"  # Chance matches in pixels.
        self.assertEqual(check(files), [])

    def test_not_utf8(self):
        files = {name: text.encode("utf-8") for name, text in SITE.items()}
        files["notes.md"] = "é".encode("latin-1")
        self.assertEqual(check(files), [("notes.md", 1, "is not UTF-8")])

    def test_windows_line_endings(self):
        windows = {name: text.replace("\n", "\r\n") for name, text in SITE.items()}
        self.assertEqual(problems(windows), [])

    def test_exclude_list(self):
        self.assertEqual(read_config(SITE["_config.yml"]), (["scripts/", "notes.md"], []))
        self.assertEqual(read_config(""), ([], []))
        self.assertFalse(is_published(".gitignore", []))
        self.assertTrue(is_published("a/b.html", ["b.html"]))

    def test_config_it_cannot_read_is_a_problem(self):
        # Silently misreading the list could publish work files.
        for line in (
            "exclude: [scripts/]", "  - '*.md'", '  - "my notes/', "include:",
            "  - a.md#b", "    - deeper/",
        ):
            with self.subTest(line):
                self.assertIn(
                    "_config.yml:5: only a plain exclude list is supported",
                    problems({"_config.yml": SITE["_config.yml"] + line + "\n"}),
                )


class PublishedTest(unittest.TestCase):
    files = {name: text.encode("utf-8") for name, text in SITE.items()}

    def compare(self, **answers):
        served = {
            "index.html": (200, self.files["index.html"]),
            "other.html": (200, self.files["other.html"]),
            "style.css": (200, self.files["style.css"]),
            **{name.replace("_", "."): answer for name, answer in answers.items()},
        }
        return compare(
            self.files, ["gone.html"], lambda path: served.get(path, (404, b""))
        )

    def test_same_site(self):
        self.assertEqual(self.compare(), [])

    def test_deleted_page_still_served(self):
        self.assertEqual(
            self.compare(gone_html=(200, b"old")),
            ["gone.html: must not be served, but answers 200"],
        )

    def test_old_missing_and_leaked_files(self):
        self.assertEqual(
            self.compare(index_html=(200, b"old"), style_css=(404, b""), notes_md=(200, b"x")),
            [
                "index.html: is not the version on origin/main",
                "notes.md: must not be served, but answers 200",
                "style.css: answers 404",
            ],
        )


if __name__ == "__main__":
    unittest.main()
