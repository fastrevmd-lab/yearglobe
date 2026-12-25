"""Reading repos: what is counted and how checkouts become houses."""

import os
import unittest

import yearglobe
from helpers import ME, OTHER, GitCase


class CountingTest(GitCase):
    def collect(self, **kwargs):
        return yearglobe.collect([self.code], 2026, **kwargs)[0]

    def test_year_is_the_authors_own_local_date(self):
        folder = self.repo("alpha")
        self.commit(folder, "2026-01-01T00:30:00+14:00")  # still 2025 in UTC
        self.commit(folder, "2026-12-31T23:30:00-11:00")  # already 2027 in UTC
        self.commit(folder, "2025-12-31T23:30:00-11:00")  # 2026 in UTC, not for the author
        self.commit(folder, "2027-01-01T00:30:00+14:00")
        [repo] = self.collect()
        self.assertEqual(repo.total, 2)
        self.assertEqual((repo.months[0], repo.months[11]), (1, 1))

    def test_merges_and_stashes_are_not_counted(self):
        folder = self.repo("alpha")
        self.commit(folder)
        self.run_git(folder, "switch", "-q", "-c", "side")
        self.commit(folder)
        self.run_git(folder, "switch", "-q", "main")
        self.commit(folder)
        self.run_git(folder, "merge", "-q", "--no-ff", "-m", "merge", "side",
                     env={"GIT_AUTHOR_DATE": "2026-03-11T12:00:00+00:00"})
        with open(os.path.join(folder, "file1.py"), "w", encoding="utf-8") as handle:
            handle.write("dirty\n")
        self.run_git(folder, "stash", env={"GIT_AUTHOR_DATE": "2026-03-12T12:00:00+00:00"})
        self.assertEqual(self.collect()[0].total, 3)

    def test_default_author_matches_email_or_name(self):
        folder = self.repo("alpha")
        self.commit(folder, who=("Another Name", ME[1]))
        self.commit(folder, who=(ME[0], "other@example.net"))
        self.commit(folder, who=OTHER)
        self.assertEqual(self.collect()[0].total, 2)

    def test_author_and_everyone(self):
        folder = self.repo("alpha")
        self.commit(folder)
        self.commit(folder, who=OTHER)
        self.commit(folder, who=("Kit Test", "kit@example.net"))
        self.assertEqual(self.collect(authors=["SAM s"])[0].total, 1)
        self.assertEqual(self.collect(authors=["example.org", "kit@"])[0].total, 2)
        self.assertEqual(self.collect(everyone=True)[0].total, 3)

    def test_after_dark_share(self):
        folder = self.repo("alpha")
        for hour in ("05:59", "06:00", "17:59", "18:00"):
            self.commit(folder, f"2026-05-05T{hour}:00+09:00")
        self.assertEqual(self.collect()[0].dark, 0.5)

    def test_language_is_the_most_common_known_extension(self):
        folder = self.repo("alpha")
        for name in ("a.rs", "b.rs", "c.py", "d.md", "e.md", "f.md"):
            self.commit(folder, filename=name)
        self.assertEqual(self.collect()[0].language, "Rust")

    def test_clones_and_worktree_are_one_house(self):
        first = self.repo("first")
        self.commit(first)
        self.commit(first)
        second = os.path.join(self.code, "second")
        self.run_git(self.code, "clone", "-q", first, second)
        self.commit(second)
        self.run_git(first, "remote", "add", "origin", "git@git.example.com:Team/Lantern.git")
        self.run_git(second, "remote", "set-url", "origin",
                     "https://robin:s3cr3t-token@git.example.com/team/lantern")
        self.run_git(first, "worktree", "add", "-q", "-b", "side", os.path.join(self.code, "first-wt"))
        self.commit(os.path.join(self.code, "first-wt"))
        [repo] = self.collect()
        self.assertEqual(repo.total, 4)
        self.assertEqual(repo.name.lower(), "lantern")

    def test_a_hash_in_two_projects_counts_once(self):
        first = self.repo("first")
        self.commit(first)
        self.commit(first)
        fork = os.path.join(self.code, "fork")
        self.run_git(self.code, "clone", "-q", first, fork)
        self.run_git(fork, "remote", "set-url", "origin", "https://git.example.com/me/fork")
        self.commit(fork)
        self.assertEqual([repo.total for repo in self.collect()], [3])

    def test_exclude_and_depth_and_unreadable(self):
        self.commit(self.repo("kept"))
        self.commit(self.repo("secret-thing"))
        self.commit(self.repo("deep", os.path.join(self.code, "a", "b")))
        self.commit(self.repo("toodeep", os.path.join(self.code, "a", "b", "c")))
        self.commit(self.repo("hidden", os.path.join(self.code, ".cache")))
        self.commit(self.repo("dep", os.path.join(self.code, "node_modules")))
        self.repo("empty")
        broken = os.path.join(self.code, "broken")
        os.makedirs(os.path.join(broken, ".git"))
        names = sorted(repo.name for repo in self.collect(excludes=["SECRET-*"]))
        self.assertEqual(names, ["deep", "kept"])

    def test_control_characters_in_an_author_name_are_read(self):
        self.commit(self.repo("alpha"), who=("Robin\x1fExample", ME[1]))
        self.assertEqual(self.collect()[0].total, 1)

    def test_a_malformed_password_never_becomes_the_name(self):
        folder = self.repo("alpha")
        self.commit(folder)
        self.run_git(folder, "remote", "add", "origin", "https://robin:pass/w0rd@host.example")
        self.assertNotIn("w0rd", self.collect()[0].name)

    def test_remote_splitting(self):
        for url in ("git@host.example:a/b.git", "https://u:p@host.example/a/b/",
                    "ssh://git@host.example:2222/a/b.git", "https://host.example/a/b.git?token=x"):
            self.assertEqual(yearglobe.split_remote(url), ("host.example", "a/b"), url)


if __name__ == "__main__":
    unittest.main()
