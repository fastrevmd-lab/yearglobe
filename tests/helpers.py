"""Temp git repos with fixed dates and identities."""

import os
import subprocess
import tempfile
import unittest

ME = ("Robin Example", "robin@example.com")
OTHER = ("Sam Sample", "sam@example.org")


class GitCase(unittest.TestCase):
    """A temp folder with a private git config, so the real one is never read."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = os.path.realpath(temp.name)
        config = os.path.join(self.root, "gitconfig")
        with open(config, "w", encoding="utf-8") as handle:
            handle.write(f"[user]\n\tname = {ME[0]}\n\temail = {ME[1]}\n[init]\n\tdefaultBranch = main\n"
                         "[commit]\n\tgpgsign = false\n")
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        os.environ.update(GIT_CONFIG_GLOBAL=config, GIT_CONFIG_NOSYSTEM="1")
        self.code = os.path.join(self.root, "code")
        os.mkdir(self.code)
        self.tick = 0

    def run_git(self, folder, *args, env=None):
        subprocess.run(["git", "-C", folder, *args], check=True, capture_output=True,
                       env={**os.environ, **(env or {})})

    def repo(self, name, parent=None):
        folder = os.path.join(parent or self.code, name)
        os.makedirs(folder)
        self.run_git(folder, "init", "-q")
        return folder

    def commit(self, folder, date="2026-03-10T12:00:00+00:00", who=ME, filename=None):
        """Add one commit with a fixed author date and identity."""
        self.tick += 1
        with open(os.path.join(folder, filename or f"file{self.tick}.py"), "w", encoding="utf-8") as handle:
            handle.write(f"{self.tick}\n")
        self.run_git(folder, "add", "-A")
        self.run_git(folder, "commit", "-q", "-m", f"change {self.tick}", env={
            "GIT_AUTHOR_NAME": who[0], "GIT_AUTHOR_EMAIL": who[1], "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_DATE": date})
