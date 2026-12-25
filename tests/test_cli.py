"""The command: what it writes, what it prints, and what never leaks."""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

import yearglobe
from helpers import ME, OTHER, GitCase

NASTY = "<img src=x onerror=alert(1)>"  # a folder name cannot hold "/", so the closing tag is split
NASTY_PARENT, NASTY_LEAF = "x<", "script>" + NASTY


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


class CommandTest(GitCase):
    def run_main(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        self.html = os.path.join(self.root, "out.html")
        self.svg = os.path.join(self.root, "out.svg")
        code = 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                yearglobe.main([self.code, "-o", self.html, "--svg", self.svg, "--year", "2026", *extra])
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def data(self):
        found = re.search(r'<script type="application/json" id="year">(.*?)</script>', self.read(self.html), re.S)
        return json.loads(found.group(1))

    def private_project(self):
        folder = self.repo("zebrafolder", os.path.join(self.code, "quokkaparent"))
        self.commit(folder, filename="walrusfile.rs")
        self.run_git(folder, "remote", "add", "origin",
                     "https://narwhaluser:ocelot-token@ibexhost.example/axolotlowner/pangolinrepo.git")
        return ["zebrafolder", "quokkaparent", "walrusfile", "narwhaluser", "ocelot", "ibexhost", "axolotlowner",
                ME[0], ME[1], self.root, "/tmp/"]

    def test_hide_names_leaks_nothing(self):
        forbidden = self.private_project() + ["pangolinrepo"]
        code, out, _ = self.run_main("--hide-names")
        self.assertEqual(code, 0)
        self.assertNotIn("names", out)
        for path in (self.html, self.svg):
            text = self.read(path).lower()
            for secret in forbidden:
                self.assertNotIn(secret.lower(), text, (path, secret))
        self.assertEqual(self.data()["repos"][0]["name"], "House 1")

    def test_names_shown_but_never_emails_paths_or_credentials(self):
        forbidden = self.private_project()
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("This file names 1 repo. Use --hide-names if some are private.", out)
        self.assertRegex(out, r"^1 repo, 1 commit: .*out\.html \(\d+ KB\), .*out\.svg \(\d+ KB\)\n")
        self.assertIn("pangolinrepo", self.read(self.html))
        for path in (self.html, self.svg):
            text = self.read(path)
            for secret in forbidden:
                self.assertNotIn(secret.lower(), text.lower(), (path, secret))

    def test_hostile_folder_name_cannot_break_out(self):
        self.commit(self.repo(NASTY_LEAF, os.path.join(self.code, NASTY_PARENT)))
        self.commit(self.repo(NASTY))
        self.commit(self.repo("__DATA__\x01"), who=(ME[0], ME[1]), date="2026-04-01T00:00:00Z")
        self.assertEqual(self.run_main("--title", "</title><script>alert(2)</script>")[0], 0)
        page = Page(self.read(self.html))
        self.assertEqual([tag for tag, _ in page.tags].count("script"), 2)
        self.assertNotIn("img", [tag for tag, _ in page.tags])
        self.assertIn(NASTY, [repo["name"] for repo in self.data()["repos"]])
        ET.parse(self.svg)
        self.assertNotIn("onerror", self.read(self.svg))

    def test_closing_tag_in_a_name_cannot_break_out(self):
        # No folder can be called this, so the drawing is given the name directly.
        name = "</script><img src=x onerror=alert(1)>"
        repo = yearglobe.Repo(name, "Rust", 1, [1] + [0] * 11, 0)
        text = yearglobe.page([repo], name)
        tags = [tag for tag, _ in Page(text).tags]
        self.assertEqual((tags.count("script"), tags.count("img")), (2, 0))
        data = text.partition('id="year">')[2].partition("</script>")[0]
        self.assertNotIn("<", data)
        self.assertEqual(json.loads(data)["repos"][0]["name"], name)
        ET.fromstring(yearglobe.scene([repo], name, True))

    def test_one_inline_script_no_handlers_no_remote_loads(self):
        self.commit(self.repo("alpha"))
        self.run_main()
        text = self.read(self.html)
        page = Page(text)
        scripts = [attrs for tag, attrs in page.tags if tag == "script"]
        self.assertEqual(scripts, [{"type": "application/json", "id": "year"}, {}])
        for tag, attrs in page.tags:
            self.assertNotIn(tag, ("link", "img", "iframe", "object", "embed"))
            self.assertEqual([name for name in attrs if name.startswith("on") or name == "src"], [], tag)
        script = text.rpartition("<script>")[2]
        self.assertNotRegex(script, r"\.on[a-z]+\s*=|innerHTML|insertAdjacentHTML|\beval\(")
        for written in (text, self.read(self.svg)):
            self.assertEqual(set(re.findall(r"https?://[^\s\"')<]+", written)), {"http://www.w3.org/2000/svg"})
            self.assertNotRegex(written, r"@import|url\((?!#)")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_page_script_parses(self):
        script = os.path.join(self.root, "page.js")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(yearglobe.PAGE.rpartition("<script>")[2].partition("</script>")[0])
        subprocess.run(["node", "--check", script], check=True, capture_output=True)

    def test_touch_screens_are_told_to_tap(self):
        self.commit(self.repo("alpha"))
        self.run_main()
        page, _, script = self.read(self.html).rpartition("<script>")
        self.assertRegex(page, r'<p id="line"[^>]*>Point at a house')
        self.assertIn("matchMedia('(pointer: coarse)').matches) line.textContent = line.textContent.replace('Point at', 'Tap')", script)

    def test_same_repos_give_the_same_bytes(self):
        for name in ("alpha", "beta", "gamma"):
            self.commit(self.repo(name))
        self.run_main()
        first = (self.read(self.html), self.read(self.svg))
        self.run_main()
        self.assertEqual(first, (self.read(self.html), self.read(self.svg)))

    def test_months_and_stats(self):
        folder = self.repo("alpha")
        for date in ("2026-03-01T01:00:00Z", "2026-03-02T01:00:00Z", "2026-07-01T01:00:00Z"):
            self.commit(folder, date)
        self.run_main()
        self.assertEqual(self.data()["repos"][0]["months"], [0, 0, 2, 0, 0, 0, 1, 0, 0, 0, 0, 0])
        self.assertIn("3 commits in 1 repo. Busiest month: March.", self.read(self.html))

    def test_wrong_author_exits_2_and_names_it(self):
        self.commit(self.repo("alpha"), who=OTHER)
        code, _, err = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn(ME[1], err)
        self.assertIn(ME[0], err)
        code, _, err = self.run_main("--author", "nobody@example.net")
        self.assertEqual(code, 2)
        self.assertIn("nobody@example.net", err)
        self.assertFalse(os.path.exists(self.html))
        self.assertEqual(self.run_main("--author", "sam")[0], 0)

    def test_the_svg_cannot_overwrite_the_page(self):
        self.commit(self.repo("alpha"))
        code, _, err = self.run_main("--svg", os.path.join(self.root, ".", "out.html"))
        self.assertEqual(code, 2)
        self.assertIn("same file", err)
        self.assertFalse(os.path.exists(self.html))

    def test_no_repos_exits_2(self):
        code, _, err = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("no git repos", err)


if __name__ == "__main__":
    unittest.main()
