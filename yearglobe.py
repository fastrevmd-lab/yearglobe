"""yearglobe: your year in git, in a snow globe you can send."""

import fnmatch
import os
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

LANGUAGES = {
    ".rs": "Rust", ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".go": "Go", ".c": "C", ".h": "C", ".cpp": "C++",
    ".java": "Java", ".kt": "Kotlin", ".swift": "Swift", ".rb": "Ruby", ".php": "PHP",
    ".cs": "C#", ".sh": "Shell", ".html": "HTML", ".css": "CSS", ".lua": "Lua", ".nix": "Nix",
}


@dataclass
class Repo:
    """What the globe keeps about one project. Nothing else reaches the output."""

    name: str
    language: str
    total: int
    months: list
    dark: float


def note(message):
    """Print a warning to stderr."""
    print(f"yearglobe: {message}", file=sys.stderr)


def git(folder, *args):
    """Run a read-only git command in folder and return its output; raise if git fails."""
    # A repo's own config must not be able to run programs while we read it.
    command = ["git", "-C", folder, "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
               "-c", "log.showSignature=false", *args]
    env = {key: value for key, value in os.environ.items()
           if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    done = subprocess.run(command, env=env, capture_output=True, check=True, stdin=subprocess.DEVNULL)
    return done.stdout.decode("utf-8", "replace")


def git_or_empty(folder, *args):
    """Like git(), but an unset value or failed command is an empty string."""
    try:
        return git(folder, *args).strip()
    except subprocess.CalledProcessError:
        return ""


def find_repos(root, depth=3):
    """List repo folders at root or up to `depth` levels below it."""
    if os.path.exists(os.path.join(root, ".git")):
        return [root]
    if depth == 0:
        return []
    try:
        entries = sorted(os.scandir(root), key=lambda entry: entry.name)
    except OSError as error:
        note(f"skipped a folder I cannot read: {root} ({error.strerror})")
        return []
    found = []
    for entry in entries:
        if entry.name.startswith(".") or entry.name == "node_modules":
            continue
        if entry.is_dir(follow_symlinks=False):
            found += find_repos(entry.path, depth - 1)
    return found


def split_remote(url):
    """Split a remote URL into (host, path) with credentials, port, query and .git removed."""
    url = url.strip()
    scheme = re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", url)
    rest = url[scheme.end():] if scheme else url
    rest = re.split(r"[?#]", rest)[0]
    host, slash, path = rest.partition("/")
    host = host.rpartition("@")[2]
    if scheme:
        host = re.sub(r":\d*$", "", host)
    elif ":" in host:  # scp form, host:owner/repo
        host, _, first = host.partition(":")
        path = first + slash + path
    path = path.strip("/").removesuffix(".git").rstrip("/")
    return host, path


def read_repo(folder, year, authors, everyone):
    """Read one checkout. Returns None, with a note, when git cannot read it or it is empty."""
    try:
        common = git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
        head = git_or_empty(folder, "rev-parse", "--verify", "-q", "HEAD")
        revisions = ["--branches", "--remotes"] + (["HEAD"] if head else [])
        log = git(folder, "log", *revisions, "--no-merges", "-z",
                  "--format=%H%x1f%an%x1f%ae%x1f%aI", "--")
        if not log:
            note(f"skipped an empty repo: {folder}")
            return None
        files = git_or_empty(folder, "ls-files", "-z").split("\0")
    except (subprocess.CalledProcessError, OSError):
        note(f"skipped a repo git cannot read: {folder}")
        return None

    my_email = "" if authors or everyone else git_or_empty(folder, "config", "user.email")
    my_name = "" if authors or everyone else git_or_empty(folder, "config", "user.name")

    def is_wanted(name, email):
        if everyone:
            return True
        if authors:
            return any(text.lower() in name.lower() or text.lower() in email.lower() for text in authors)
        return bool(my_email and email.lower() == my_email.lower()) or bool(my_name and name == my_name)

    commits = {}
    for record in log.split("\0"):
        if not record:
            continue
        sha, name, email, date = record.split("\x1f")
        # %aI is already in the author's own time zone, so the text is the local date.
        if date.startswith(f"{year:04d}-") and is_wanted(name, email):
            commits[sha] = (int(date[5:7]), int(date[11:13]))

    host, path = split_remote(git_or_empty(folder, "config", "--get", "remote.origin.url"))
    return {
        "key": f"{host}/{path}".lower() if host or path else os.path.realpath(common),
        # Without a path the last part would be a hostname, so the folder name is used instead.
        "name": path.rpartition("/")[2],
        "folder": os.path.basename(os.path.abspath(folder)),
        "commits": commits,
        "files": files,
        "looked_for": [value for value in (my_email, my_name) if value],
    }


def main_language(files):
    """Name of the most common known source extension, or Other."""
    counts = Counter()
    for path in files:
        language = LANGUAGES.get(os.path.splitext(path)[1].lower())
        if language:
            counts[language] += 1
    return min(counts, key=lambda language: (-counts[language], language), default="Other")


def collect(paths, year, authors=(), everyone=False, excludes=()):
    """Read every repo under paths. Returns (repos biggest first, identities looked for, repos found)."""
    folders = list(dict.fromkeys(os.path.realpath(found) for root in paths for found in find_repos(root)))
    with ThreadPoolExecutor(max_workers=8) as pool:
        checkouts = [c for c in pool.map(lambda f: read_repo(f, year, authors, everyone), folders) if c]
    looked_for = sorted({value for checkout in checkouts for value in checkout["looked_for"]})

    groups = {}
    for checkout in checkouts:
        groups.setdefault(checkout["key"], []).append(checkout)

    merged = []
    for key, members in groups.items():
        members.sort(key=lambda member: (-len(member["commits"]), member["folder"]))
        name = members[0]["name"] or members[0]["folder"]
        labels = [name] + [member["folder"] for member in members]
        if any(fnmatch.fnmatchcase(label.lower(), glob.lower()) for label in labels for glob in excludes):
            continue
        commits = {}
        for member in members:
            commits.update(member["commits"])
        merged.append((key, name, commits, members[0]["files"]))

    merged.sort(key=lambda group: (-len(group[2]), min(group[2], default=""), group[0]))
    seen = set()
    repos = []
    for key, name, commits, files in merged:
        own = {sha: when for sha, when in commits.items() if sha not in seen}
        seen.update(own)
        if not own:
            continue
        months = [0] * 12
        for month, _ in own.values():
            months[month - 1] += 1
        dark = sum(1 for _, hour in own.values() if hour >= 18 or hour < 6) / len(own)
        first_sha = min(own)
        repos.append((-len(own), first_sha, Repo(name, main_language(files), len(own), months, dark)))
    repos.sort(key=lambda entry: entry[:2])
    return [entry[2] for entry in repos], looked_for, len(folders)
