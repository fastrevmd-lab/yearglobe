"""yearglobe: your year in git, in a snow globe you can send."""

import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from html import escape
from random import Random
from xml.sax.saxutils import quoteattr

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
                  "--format=%H%x00%an%x00%ae%x00%aI", "--")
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
    # NUL is the one character git never allows in a name, so the fields come in fours.
    fields = iter(log.split("\0"))
    for sha, name, email, date in zip(fields, fields, fields, fields):
        # %aI is already in the author's own time zone, so the text is the local date.
        if date.startswith(f"{year:04d}-") and is_wanted(name, email):
            commits[sha] = (int(date[5:7]), int(date[11:13]))

    url = git_or_empty(folder, "config", "--get", "remote.origin.url")
    if url.startswith("."):  # a relative path means something different in every folder
        url = os.path.normpath(os.path.join(folder, url))
    host, path = split_remote(url)
    return {
        "key": f"{host}/{path}".lower() if host or path else os.path.realpath(common),
        # Without a path the last part would be a hostname, so the folder name is used instead.
        # The cut at "@" keeps half a malformed password from ever becoming a name.
        "name": path.rpartition("/")[2].rpartition("@")[2],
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
    """Read every repo under paths. Returns (repos biggest first, identities looked for, found, readable)."""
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
    return [entry[2] for entry in repos], looked_for, len(folders), len(checkouts)


# ---------------------------------------------------------------------------
# The drawing. Light comes from the upper left, where the moon is.

WIDTH, HEIGHT = 600, 660
CENTRE_X, CENTRE_Y, RADIUS = 300, 292, 270
COLLAR_Y = 526  # the base hides the glass below this line
ROWS = (354, 426, 500)  # ground line of the back, middle and front rows
CROWDED_ROWS = (388, 446, 500)  # lower, to leave room for the ridge of pines
RIDGE = 292
ROW_CAPACITY = (8, 7, 6)
MAX_HOUSES = sum(ROW_CAPACITY)
PINE = 20  # width of the shared pine shape before scaling
SEED = 2026
WALLS = {
    "Rust": "#B4583F", "Python": "#44729F", "JavaScript": "#A98743", "TypeScript": "#33809A",
    "Go": "#2E8F8B", "C": "#66748C", "C++": "#8E5C5C", "C#": "#4E7A66", "Java": "#94633F",
    "Kotlin": "#A05A6E", "Swift": "#C06B4A", "Ruby": "#9C3E4C", "PHP": "#5F6A9C", "Shell": "#52805F",
    "HTML": "#AD5470", "CSS": "#4C69A8", "Lua": "#3C5A8E", "Nix": "#5A86A8", "Other": "#77808F",
}


@dataclass
class Spot:
    """Where one repo stands: ground-centre point and size. Trees have kind 'tree'."""

    kind: str
    x: float
    y: float
    width: float
    height: float


def number(value):
    """Short, stable text for a coordinate."""
    return f"{value:.1f}".rstrip("0").rstrip(".")


def village_plan(count, crowded):
    """For this many houses: (width, tallest wall, gap between centres, houses per row, row ground lines)."""
    if count == 1:
        return 124, 128, 0, (0, 1, 0), (0, 468, 0)
    if count <= 4:
        return 76, 120, 100, (0, count, 0), (0, 466, 0)
    if count <= 9:
        return 56, 108, 80, ((count + 1) // 2, count // 2, 0), (386, 488, 0)
    back, _, front = (round(count * capacity / MAX_HOUSES) for capacity in ROW_CAPACITY)
    rows = CROWDED_ROWS if crowded else ROWS
    width, tallest, gap = (46, 90, 64) if count <= 15 else (41, 82, 55)
    return width, tallest, gap, (back, count - back - front, front), rows


def ground(row_y, x):
    """Height of the snow at x: each row sits on a gentle dome."""
    return row_y + 16 * ((x - CENTRE_X) / 240) ** 2


def tree_spots(count):
    """Small pines on their own ridge behind the village, filled from the outside in."""
    if not count:
        return []
    rng = Random(SEED + 2)
    for size in (21, 18, 15, 13, 11, 9, 7, 5, 4):
        spots = []
        for line, line_y in enumerate((RIDGE, RIDGE - size, RIDGE - size * 2)):
            steps = int(RADIUS / size)
            offsets = [(step + (0.5 if line % 2 else 0)) * size for step in range(-steps, steps + 1)]
            for offset in sorted(offsets, key=lambda offset: (-abs(offset), offset)):
                x = CENTRE_X + offset + rng.uniform(-0.15, 0.15) * size
                y = ground(line_y, x) + rng.uniform(-0.3, 0.3) * size
                if all((abs(px - CENTRE_X) ** 2 + (py - CENTRE_Y) ** 2) <= (RADIUS - 6) ** 2
                       for px, py in ((x - size / 2, y), (x + size / 2, y), (x, y - size * 1.5))):
                    spots.append((x, y, size * rng.uniform(0.82, 1)))
        if len(spots) >= count:
            break
    # shortcut: past about 500 repos the pines overlap, add a second globe if anyone gets there
    return [Spot("tree", x, y, wide, wide * 1.5) for x, y, wide in (spots[index % len(spots)] for index in range(count))]


def layout(totals):
    """Place one spot per repo, given commit totals sorted biggest first."""
    count = min(len(totals), MAX_HOUSES)
    width, tallest, gap, per_row, row_lines = village_plan(count, len(totals) > MAX_HOUSES)
    houses = []
    for row, in_row in enumerate(per_row):
        # The biggest of the row goes in the middle, the rest alternate outwards.
        slots = sorted(range(in_row), key=lambda slot: (abs(slot - (in_row - 1) / 2), slot))
        for slot in slots:
            index = len(houses)
            x = CENTRE_X + (slot - (in_row - 1) / 2) * gap
            wide = width * (1, 0.93, 1.06)[index % 3]
            height = width * 0.62 + (tallest - width * 0.62) * (totals[index] / totals[0]) ** 0.5
            houses.append(Spot("house", x, ground(row_lines[row], x), wide, height))
    return houses + tree_spots(len(totals) - count)


def snow_cap(left, right, eave, apex, middle):
    """Thick snow lying on a gable, with a soft lumpy lower edge."""
    span = right - left
    rise = eave - apex
    points = [
        f"M{number(left - 2)},{number(eave + 1)}",
        f"Q{number(left - 3)},{number(eave - 6)} {number(left + 5)},{number(eave - 9)}",
        f"L{number(middle - 4)},{number(apex - 4)}",
        f"Q{number(middle)},{number(apex - 8)} {number(middle + 4)},{number(apex - 4)}",
        f"L{number(right - 5)},{number(eave - 9)}",
        f"Q{number(right + 3)},{number(eave - 6)} {number(right + 2)},{number(eave + 1)}",
        f"Q{number(right - span * 0.08)},{number(eave + 6)} {number(right - span * 0.16)},{number(eave - 2)}",
        f"L{number(middle)},{number(apex + rise * 0.22)}",
        f"L{number(left + span * 0.16)},{number(eave - 2)}",
        f"Q{number(left + span * 0.08)},{number(eave + 7)} {number(left - 2)},{number(eave + 1)}Z",
    ]
    return f'<path d="{" ".join(points)}" fill="url(#snow)"/>'


def house_art(spot, language, dark, index):
    """One house drawn around (0, 0), the middle of its doorstep."""
    wall = WALLS.get(language, WALLS["Other"])
    half = spot.width / 2
    top = -spot.height
    eave_half = half + spot.width * 0.13
    rise = spot.width * (0.56, 0.66, 0.5)[index % 3]
    apex = top - rise
    art = []
    if index % 3 != 2:  # chimney, behind the roof
        cx, cw = half * 0.42, spot.width * 0.15
        cy = apex + rise * 0.14
        art.append(f'<rect x="{number(cx)}" y="{number(cy)}" width="{number(cw)}" height="{number(rise * 0.75)}" fill="#6D4A4A"/>'
                   f'<rect x="{number(cx - 1.5)}" y="{number(cy - 3)}" width="{number(cw + 3)}" height="4.5" rx="2" fill="#EFF5FD"/>')
        if index % 2 == 0:
            for puff in range(3):
                art.append(f'<circle class="puff p{puff}" cx="{number(cx + cw / 2 + puff * 3.5)}" cy="{number(cy - 9 - puff * 10)}" '
                           f'r="{number(3.5 + puff * 2)}" fill="#DCE8F8" opacity="{(0.34, 0.22, 0.12)[puff]}"/>')
    body = f'M{number(-half)},0 L{number(-half)},{number(top)} L0,{number(apex + 5)} L{number(half)},{number(top)} L{number(half)},0Z'
    art.append(f'<path d="{body}" fill="{wall}"/>')
    art.append(f'<path d="M{number(half * 0.45)},0 L{number(half * 0.45)},{number(top - rise * 0.5)} '
               f'L{number(half)},{number(top)} L{number(half)},0Z" fill="#0A1226" opacity=".24"/>')

    door_w, door_h = spot.width * 0.2, min(spot.width * 0.34, spot.height * 0.55)
    columns = 3 if spot.width >= 100 else 2
    pane_w = spot.width * (0.17 if columns == 3 else 0.22)
    pane_h = pane_w * 1.12
    room = spot.height - door_h - 5
    rows = max(1, int(room // (pane_h * 1.5)))
    panes = []
    for row in range(rows):
        for column in range(columns):
            x = (column - (columns - 1) / 2) * spot.width * (0.29 if columns == 3 else 0.42)
            y = top + 4 + row * (room / rows) + (room / rows - pane_h) / 2
            panes.append((x, y))
    lit_count = round(dark * len(panes))
    if 0 < dark < 1:
        lit_count = min(len(panes) - 1, max(1, lit_count))
    lit = set(Random(SEED + index).sample(range(len(panes)), lit_count))
    for pane, (x, y) in enumerate(panes):
        frame = f'x="{number(x - pane_w / 2)}" y="{number(y)}" width="{number(pane_w)}" height="{number(pane_h)}" rx="1.5"'
        if pane in lit:
            art.append(f'<circle cx="{number(x)}" cy="{number(y + pane_h / 2)}" r="{number(pane_w * 1.35)}" fill="url(#glow)"/>'
                       f'<rect {frame} fill="url(#warm)"/>')
        else:
            art.append(f'<rect {frame} fill="#1B2846"/>'
                       f'<path d="M{number(x - pane_w / 2 + 1)},{number(y + pane_h * 0.6)} L{number(x + pane_w * 0.2)},{number(y + 1)}" '
                       f'stroke="#8FB4E0" stroke-width="1" opacity=".35"/>')
        art.append(f'<path d="M{number(x)},{number(y)} L{number(x)},{number(y + pane_h)} M{number(x - pane_w / 2)},{number(y + pane_h / 2)} '
                   f'L{number(x + pane_w / 2)},{number(y + pane_h / 2)}" stroke="#3A2A2E" stroke-width="{number(spot.width * 0.022)}"/>'
                   f'<rect x="{number(x - pane_w / 2 - 1.5)}" y="{number(y + pane_h)}" width="{number(pane_w + 3)}" height="2.5" rx="1.2" fill="#EFF5FD"/>')
    art.append(f'<path d="M{number(-door_w / 2)},0 L{number(-door_w / 2)},{number(-door_h + door_w / 2)} '
               f'Q0,{number(-door_h - door_w / 3)} {number(door_w / 2)},{number(-door_h + door_w / 2)} L{number(door_w / 2)},0Z" fill="#33222B"/>'
               f'<circle cx="{number(door_w * 0.22)}" cy="{number(-door_h * 0.4)}" r="{number(max(0.8, spot.width * 0.017))}" fill="#E9D3A0"/>')
    if spot.height > spot.width * 0.9:  # round attic window stays dark: it is trim, not data
        art.append(f'<circle cx="0" cy="{number(top - rise * 0.28)}" r="{number(spot.width * 0.07)}" fill="#1B2846" stroke="#EFF5FD" stroke-width="1.5"/>')
    art.append(f'<path d="M{number(-eave_half)},{number(top + 3)} L0,{number(apex)} L{number(eave_half)},{number(top + 3)}" '
               f'fill="none" stroke="#2B2036" stroke-width="{number(spot.width * 0.09)}" stroke-linejoin="round"/>')
    art.append(snow_cap(-eave_half, eave_half, top + 1, apex - 1, 0))
    art.append(f'<path d="M1,{number(apex - 6)} L{number(eave_half)},{number(top - 5)} L{number(eave_half + 1)},{number(top + 1)} '
               f'L1,{number(apex + rise * 0.2)}Z" fill="#7F9CC8" opacity=".35"/>')
    art.append(f'<ellipse cx="{number(-half * 0.6)}" cy="0" rx="{number(half * 0.6)}" ry="3.5" fill="#F4F8FE"/>'
               f'<ellipse cx="{number(half * 0.7)}" cy="0.5" rx="{number(half * 0.5)}" ry="3" fill="#DCE8F8"/>')
    return "".join(art)


def pine(x, y, size):
    """A use of the shared pine shape, standing at (x, y), `size` wide."""
    return f'<use href="#pine" transform="translate({number(x)},{number(y)}) scale({number(size / PINE)})"/>'


def pine_shape(name, fill, snow):
    """A three-tier pine drawn once, PINE wide, standing at (0, 0)."""
    size = PINE
    x = y = 0
    tall = size * 1.5
    art = []
    for tier, (width, base, peak) in enumerate(((1, 0.1, 0.62), (0.8, 0.36, 0.82), (0.58, 0.6, 1))):
        half = size * width / 2
        art.append(f'<path d="M{number(x - half)},{number(y - tall * base)} L{number(x)},{number(y - tall * peak)} '
                   f'L{number(x + half)},{number(y - tall * base)} Q{number(x)},{number(y - tall * base + size * 0.14)} '
                   f'{number(x - half)},{number(y - tall * base)}Z" fill="{fill}"/>')
        if snow:
            art.append(f'<path d="M{number(x - half * 0.55)},{number(y - tall * (peak - (peak - base) * 0.55))} '
                       f'L{number(x)},{number(y - tall * peak)} L{number(x + half * 0.3)},{number(y - tall * (peak - (peak - base) * 0.3))} '
                       f'Q{number(x)},{number(y - tall * (peak - (peak - base) * 0.55))} '
                       f'{number(x - half * 0.55)},{number(y - tall * (peak - (peak - base) * 0.55))}Z" fill="#E7F0FB" opacity="{0.95 - tier * 0.05}"/>')
    return f'<g id="{name}">{"".join(art)}</g>'



def hill(row_y, lift, fill, wobble):
    """One snow dome from side to side, its crest following the row's ground line."""
    points = []
    for step in range(13):
        x = step * 50
        points.append((x, ground(row_y, x) - lift + wobble[step % len(wobble)]))
    path = f"M0,{number(points[0][1])}"
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        path += f" Q{number(x0 + 25)},{number((y0 + y1) / 2 - 2)} {number(x1)},{number(y1)}"
    return f'<path d="{path} L600,600 L0,600Z" fill="{fill}"/>'


def defs():
    """Gradients and the glass clip."""
    def gradient(name, stops, kind="linearGradient", extra='x1="0" y1="0" x2="0" y2="1"'):
        inner = "".join(f'<stop offset="{offset}" stop-color="{colour}" stop-opacity="{alpha}"/>'
                        for offset, colour, alpha in stops)
        return f'<{kind} id="{name}" {extra}>{inner}</{kind}>'

    return (
        f'<defs><clipPath id="glass"><circle cx="{CENTRE_X}" cy="{CENTRE_Y}" r="{RADIUS}"/></clipPath>'
        + gradient("sky", ((0, "#070D22", 1), (0.45, "#132A52", 1), (0.75, "#256077", 1), (1, "#3E8C93", 1)))
        + gradient("snow", ((0, "#FFFFFF", 1), (1, "#D5E4F7", 1)))
        + gradient("hill-ridge", ((0, "#6E90BC", 1), (0.3, "#35588A", 1)))
        + gradient("hill-back", ((0, "#8FAED3", 1), (0.4, "#48679A", 1)))
        + gradient("hill-mid", ((0, "#C4D8F0", 1), (0.35, "#7C9AC6", 1)))
        + gradient("hill-front", ((0, "#F7FAFF", 1), (0.5, "#C3D5EE", 1)))
        + gradient("warm", ((0, "#FFF0C4", 1), (1, "#FFC978", 1)))
        + gradient("glow", ((0, "#FFD58E", 0.55), (1, "#FFD58E", 0)), "radialGradient", "")
        + gradient("halo", ((0, "#DCEBFF", 0.55), (0.35, "#9FC2F0", 0.16), (1, "#9FC2F0", 0)), "radialGradient", "")
        + gradient("aurora", ((0, "#5EE6A0", 0.3), (1, "#5EE6A0", 0)), "radialGradient", "")
        + gradient("depth", ((0, "#0A1430", 0), (0.82, "#0A1430", 0), (1, "#040818", 0.45)), "radialGradient",
                   'cx=".48" cy=".52" r=".55"')
        + gradient("rim", ((0, "#F6F3EB", 0.95), (0.5, "#BCBAB2", 0.45), (1, "#F6F3EB", 0.8)),
                   extra='x1="0" y1="0" x2="1" y2="1"')
        + gradient("base", ((0, "#B8420F", 1), (0.28, "#FF6429", 1), (0.6, "#CF4A14", 1), (1, "#5C1F08", 1)),
                   extra='x1="0" y1="0" x2="1" y2="0"')
        + pine_shape("pine", "#1D5B5C", True) + pine_shape("far-pine", "#183A5E", False)
        + "</defs>"
    )


def sky(wood=True):
    """Night sky, stars, moon and the far ridge."""
    rng = Random(SEED)
    art = [f'<rect width="600" height="600" fill="url(#sky)"/>',
           '<ellipse cx="390" cy="200" rx="260" ry="70" fill="url(#aurora)" transform="rotate(-14 390 200)"/>']
    for index in range(70):
        art.append(f'<circle class="star s{index % 4}" cx="{number(rng.uniform(40, 560))}" cy="{number(rng.uniform(30, 290))}" '
                   f'r="{number(rng.choice((0.6, 0.8, 1, 1.4)))}" fill="#EAF2FF" opacity="{number(rng.uniform(0.35, 0.9))}"/>')
    art.append('<circle cx="166" cy="122" r="74" fill="url(#halo)"/><circle cx="166" cy="122" r="27" fill="#F3F7FF"/>'
               '<circle cx="175" cy="114" r="5" fill="#D9E4F5"/><circle cx="158" cy="132" r="3.5" fill="#D9E4F5"/>'
               '<circle cx="171" cy="136" r="2" fill="#D9E4F5"/>')
    art.append('<circle cx="398" cy="96" r="20" fill="url(#halo)"/>'
               '<path class="star s1" d="M398,76 Q400,94 418,96 Q400,98 398,116 Q396,98 378,96 Q396,94 398,76Z" fill="#FFFFFF"/>')
    art.append('<path d="M0,340 Q70,268 140,312 Q200,250 290,304 Q370,246 450,300 Q520,266 600,318 L600,600 L0,600Z" fill="#23456E"/>')
    for index in range(46 if wood else 0):  # a distant wood: too small and dim to be read as repos
        x = 20 + index * 12.5 + rng.uniform(-4, 4)
        far = pine(x, ground(ROWS[0], x) - 18 + rng.uniform(-6, 6), rng.uniform(8, 14))
        art.append(far.replace("#pine", "#far-pine"))
    return "".join(art)


def scenery(count):
    """Path, lamp posts and a snowman. No windows here, so nothing reads as data."""
    if count > 4:
        path = ("M262,540 Q306,512 292,490 Q280,470 300,452 Q312,440 303,428 L309,428 Q324,442 314,456 "
                "Q300,472 320,490 Q344,512 334,540Z")
        lamps = ((270, 522), (322, 500), (288, 474))
    else:  # ends at the doorstep of the lone middle row
        path = "M252,540 Q300,520 292,500 Q286,484 295,470 L305,470 Q302,484 314,496 Q340,518 346,540Z"
        lamps = ((264, 522), (322, 504))
    art = [f'<path d="{path}" fill="#9FB6DA" opacity=".55"/>']
    for x, y in lamps:
        art.append(f'<circle cx="{x}" cy="{y}" r="2.2" fill="#FFF0C4"/><circle cx="{x}" cy="{y}" r="9" fill="url(#glow)"/>')
    if count > 9:
        return "".join(art)
    art.append('<ellipse cx="129" cy="491" rx="20" ry="4" fill="#5C79A8" opacity=".35"/>'
               '<circle cx="126" cy="478" r="13" fill="url(#snow)"/><circle cx="126" cy="458" r="9" fill="url(#snow)"/>'
               '<circle cx="123" cy="456" r="1.3" fill="#1B2846"/><circle cx="129" cy="456" r="1.3" fill="#1B2846"/>'
               '<path d="M126,459 L136,461 L126,462Z" fill="#E0743A"/><path d="M117,465 Q126,470 135,465" fill="none" stroke="#B4483C" stroke-width="3.5"/>'
               '<rect x="119" y="440" width="14" height="10" fill="#2B2036"/><rect x="115" y="448" width="22" height="3" rx="1" fill="#2B2036"/>')
    art.append('<rect x="470" y="432" width="3.5" height="60" fill="#22304E"/><circle cx="472" cy="430" r="24" fill="url(#glow)"/>'
               '<path d="M465,424 L479,424 L476,438 L468,438Z" fill="url(#warm)"/><path d="M463,425 L472,416 L481,425Z" fill="#EFF5FD"/>')
    art.append(pine(96, 468, 30) + pine(505, 476, 38) + pine(486, 500, 22))
    return "".join(art)


def snow_layers(animated):
    """Falling flakes. Animated: CSS loops for the SVG file. Otherwise plain circles for the script."""
    rng = Random(SEED + 1)

    def flake(radius_low, radius_high):
        return (f'<circle cx="{number(rng.uniform(40, 560))}" cy="{number(rng.uniform(0, 540))}" '
                f'r="{number(rng.uniform(radius_low, radius_high))}" fill="#FFFFFF" opacity="{number(rng.uniform(0.5, 0.95))}"/>')

    if not animated:
        return '<g id="flakes" pointer-events="none">' + "".join(flake(1, 3.2) for _ in range(120)) + "</g>"
    layers = []
    for layer, (amount, low, high) in enumerate(((60, 0.8, 1.6), (38, 1.5, 2.4), (18, 2.4, 3.4))):
        flakes = "".join(flake(low, high) for _ in range(amount))
        # Each layer is drawn twice, one glass-height apart, so the loop has no seam.
        layers.append(f'<g class="fall f{layer}"><g id="flakes{layer}">{flakes}</g>'
                      f'<use href="#flakes{layer}" y="-540"/></g>')
    return "".join(layers)


def base(title):
    """The orange plinth with the title on it."""
    title = title[:40]
    squeeze = ' textLength="244" lengthAdjust="spacingAndGlyphs"' if len(title) > 15 else ""
    return (
        '<ellipse cx="300" cy="641" rx="222" ry="14" fill="#000" opacity=".35"/>'
        '<path d="M156,522 Q300,556 444,522 Q452,556 486,612 Q494,632 470,636 Q300,660 130,636 Q106,632 114,612 Q148,556 156,522Z" fill="url(#base)"/>'
        '<path d="M156,522 Q300,556 444,522 L447,534 Q300,570 153,534Z" fill="#FFBC71" opacity=".75"/>'
        '<path d="M116,610 Q300,640 484,610" fill="none" stroke="#FFBC71" stroke-width="3" opacity=".5"/>'
        '<rect x="164" y="568" width="272" height="46" rx="23" fill="#111110" stroke="#FFBC71" stroke-width="1.5"/>'
        f'<text x="300" y="601" text-anchor="middle" font-family="Geist, system-ui, sans-serif" font-size="30" '
        f'font-weight="700" letter-spacing="1" fill="#F6F3EB"{squeeze}>{escape(title)}</text>'
    )


def clean(text):
    """Replace characters that XML and UTF-8 cannot hold."""
    return re.sub("[^\t\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "?", text)


def plural(count, word):
    """'1 commit', '2,000 commits'."""
    return f"{count:,} {word}{'' if count == 1 else 's'}"


def scene(repos, title, standalone):
    """The whole globe as SVG. Standalone has CSS animation and no per-repo labels."""
    spots = layout([repo.total for repo in repos])
    houses = [(spot, index) for index, spot in enumerate(spots) if spot.kind == "house"]
    count = len(houses)

    def figure(spot, index):
        repo = repos[index]
        if standalone and spot.kind == "tree":
            return pine(spot.x, spot.y, spot.width)
        if spot.kind == "house":
            art = house_art(spot, repo.language, repo.dark, index)
        else:
            art = pine(0, 0, spot.width)
        attributes = f'transform="translate({number(spot.x)},{number(spot.y)})"'
        if not standalone:
            label = f"{repo.name}: {plural(repo.total, 'commit')}, {repo.language}"
            stop = "0" if spot.kind == "house" or index == count else "-1"
            attributes += (f' class="{spot.kind}" data-i="{index}" role="button" tabindex="{stop}" '
                           f'aria-label={quoteattr(label)}')
        return f'<g {attributes}><g class="grow">{art}</g></g>'

    crowded = len(repos) > count
    body = [sky(wood=not crowded)]

    def figures(members):
        drawn_art = set()
        for _, _, index in sorted((spots[index].y, spots[index].x, index) for index in members):
            spot = spots[index]
            if spot.kind == "house":
                body.append(f'<ellipse cx="{number(spot.x + spot.width * 0.16)}" cy="{number(spot.y + 1)}" rx="{number(spot.width * 0.72)}" '
                        f'ry="{number(spot.width * 0.12)}" fill="#27406B" opacity=".28" class="shade" id="shade{index}"/>')
            art = figure(spot, index)
            if not (standalone and art in drawn_art):
                drawn_art.add(art)
                body.append(art)

    if crowded:
        body.append(hill(RIDGE - 4, 8, "url(#hill-ridge)", (1, -2, 2)))
        figures(range(count, len(repos)))
    _, _, _, per_row, row_lines = village_plan(count, crowded)
    drawn = 0
    for row, (fill, wobble) in enumerate((("url(#hill-back)", (0, -3, 1, 3)), ("url(#hill-mid)", (2, -2, -4, 1, 3)),
                                          ("url(#hill-front)", (-2, 2, 0)))):
        # An empty row keeps its hill, so a small village still has depth.
        body.append(hill(row_lines[row] or ROWS[row], 8, fill, wobble))
        if row == 2:
            body.append(scenery(count))
        figures(range(drawn, drawn + per_row[row]))
        drawn += per_row[row]

    stats = f"{title}: {plural(sum(repo.total for repo in repos), 'commit')} in {plural(len(repos), 'repo')}"
    size = f' width="{WIDTH}" height="{HEIGHT}"' if standalone else ' id="globe"'
    role = 'role="img"' if standalone else f'role="group" aria-label={quoteattr(stats)}'
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}"{size} {role}>'
        + (f"<title>{escape(stats)}</title><style>{MOTION_CSS}</style>" if standalone else "")
        + defs()
        + f'<g clip-path="url(#glass)">{"".join(body)}{snow_layers(standalone)}</g>'
        + f'<circle cx="{CENTRE_X}" cy="{CENTRE_Y}" r="{RADIUS}" fill="url(#depth)" pointer-events="none"/>'
        + f'<circle cx="{CENTRE_X}" cy="{CENTRE_Y}" r="{RADIUS}" fill="none" stroke="url(#rim)" stroke-width="4"/>'
        + '<g fill="none" stroke="#FFFFFF" stroke-linecap="round" pointer-events="none">'
          '<path d="M53,252 Q62,135 160,66" stroke-width="13" opacity=".2"/>'
          '<path d="M183,53 Q196,46 208,43" stroke-width="11" opacity=".3"/>'
          '<path d="M548,330 Q540,430 478,484" stroke-width="5" opacity=".18"/></g>'
        + base(title)
        + "</svg>"
    )

MOTION_CSS = (
    ".fall{animation:fall linear infinite}.f0{animation-duration:26s}.f1{animation-duration:18s}.f2{animation-duration:12s}"
    "@keyframes fall{from{transform:translateY(0)}to{transform:translateY(540px)}}"
    ".puff{animation:puff 4.5s ease-in-out infinite;transform-box:fill-box;transform-origin:center}"
    ".p1{animation-delay:-1.5s}.p2{animation-delay:-3s}"
    "@keyframes puff{0%,100%{transform:translate(0,3px) scale(.85)}50%{transform:translate(4px,-5px) scale(1.2)}}"
    ".star{animation:twinkle 5s ease-in-out infinite}.s1{animation-delay:-1.3s}.s2{animation-delay:-2.6s}.s3{animation-delay:-3.9s}"
    "@keyframes twinkle{50%{opacity:.25}}"
    "@media (prefers-reduced-motion:reduce){.fall,.puff,.star{animation:none}}"
)


# ---------------------------------------------------------------------------
# The page and the command line.

MONTHS = ("January", "February", "March", "April", "May", "June",
          "July", "August", "September", "October", "November", "December")

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__: a year in git</title>
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;background:#111110 radial-gradient(ellipse at 50% 28%,#282724 0,#111110 70%) no-repeat;color:#f6f3eb;
  font:16px/1.5 Geist,Inter,system-ui,sans-serif;display:flex;justify-content:center;align-items:center}
main{width:100%;max-width:640px;padding:12px 16px 24px;text-align:center}
h1{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
#globe{display:block;margin:0 auto;width:100%;max-width:max(320px,min(600px,calc((100vh - 215px) * .909)));height:auto;
  touch-action:pan-y;user-select:none;-webkit-user-select:none;cursor:grab}
#globe:active{cursor:grabbing}
#line{min-height:3em;margin:8px 0;display:flex;align-items:center;justify-content:center;overflow-wrap:anywhere;font-size:18px}
.controls{display:flex;flex-wrap:wrap;gap:8px 12px;justify-content:center;align-items:center}
button{min-height:44px;min-width:92px;padding:0 20px;border-radius:22px;border:1px solid #ff803f;background:transparent;color:#ff803f;font:inherit;font-weight:600;cursor:pointer}
#play{background:#ff6429;border-color:#ff6429;color:#111110}
.months{display:flex;align-items:center;gap:10px;flex:1 1 260px}
input{flex:1;min-width:0;height:44px;margin:0;accent-color:#ff6429;cursor:pointer}
output{width:6.2em;text-align:left;color:#bcbab2}
#stats{margin:14px 0 0;color:#bcbab2;font-size:14px}
button:focus-visible,input:focus-visible{outline:3px solid #ff803f;outline-offset:2px}
[data-i]{cursor:pointer}
[data-i]:hover,[data-i]:focus{filter:brightness(1.22);outline:none}
[data-i]:focus-visible{outline:2px solid #ff803f;outline-offset:3px}
.grow{transition:transform .5s cubic-bezier(.3,1.35,.5,1)}
__MOTION__
.paused *{animation-play-state:paused!important}
@media (prefers-reduced-motion:reduce){.grow{transition:none}}
</style>
</head>
<body>
<main>
<h1>__TITLE__: a year in git, in a snow globe</h1>
__SCENE__
<p id="line" role="status" aria-live="polite">Point at a house to see which repo it is. Drag the globe to shake it.</p>
<div class="controls">
<button type="button" id="shake">Shake</button>
<button type="button" id="play">Play</button>
<label class="months"><input type="range" id="month" min="1" max="12" value="12" aria-label="Month" aria-valuetext="December"><output id="name">December</output></label>
</div>
<p id="stats">__STATS__</p>
</main>
<script type="application/json" id="year">__DATA__</script>
<script>
(() => {
  const data = JSON.parse(document.getElementById('year').textContent);
  const byId = (id) => document.getElementById(id);
  const globe = byId('globe');
  const line = byId('line');
  const slider = byId('month');
  const playButton = byId('play');
  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  const figures = [];
  for (const figure of globe.querySelectorAll('[data-i]')) figures[figure.dataset.i] = figure;
  const trees = figures.filter((figure) => figure.classList.contains('tree'));
  let month = 12;
  let timer = 0;

  if (matchMedia('(pointer: coarse)').matches) line.textContent = line.textContent.replace('Point at', 'Tap');

  const commits = (count) => `${count.toLocaleString('en-US')} commit${count === 1 ? '' : 's'}`;
  const soFar = (repo) => repo.months.slice(0, month).reduce((sum, count) => sum + count, 0);
  const describe = (index) => {
    const repo = data.repos[index];
    const when = month === 12 ? '' : ` by ${data.monthNames[Math.max(month, 1) - 1]}`;
    return `${repo.name}: ${commits(soFar(repo))}${when}, ${repo.language}`;
  };

  const showMonth = (value) => {
    month = value;
    slider.value = Math.max(month, 1);
    const monthName = data.monthNames[Math.max(month, 1) - 1];
    byId('name').textContent = monthName;
    slider.setAttribute('aria-valuetext', monthName);
    figures.forEach((figure, index) => {
      const repo = data.repos[index];
      const count = soFar(repo);
      const scale = count ? 0.2 + (0.8 * count) / repo.total : 0;
      figure.querySelector('.grow').style.transform = `scale(${scale})`;
      figure.setAttribute('aria-label', describe(index));
      const shade = byId(`shade${index}`);
      if (shade) shade.style.opacity = 0.28 * scale;
    });
    const total = data.repos.reduce((sum, repo) => sum + (month ? repo.months[month - 1] : 0), 0);
    line.textContent = month ? `${monthName}: ${commits(total)}.` : 'A fresh year, all snow.';
  };

  const stop = () => {
    clearInterval(timer);
    timer = 0;
    playButton.textContent = 'Play';
  };
  const play = () => {
    if (timer) return stop();
    if (month === 12) showMonth(0);
    playButton.textContent = 'Pause';
    timer = setInterval(() => {
      showMonth(month + 1);
      if (month === 12) stop();
    }, 700);
  };
  playButton.addEventListener('click', play);
  slider.addEventListener('input', () => {
    stop();
    showMonth(Number(slider.value));
  });

  const tell = (event) => {
    const figure = event.target.closest('[data-i]');
    if (figure) line.textContent = describe(Number(figure.dataset.i));
  };
  for (const kind of ['pointerover', 'click', 'focusin']) globe.addEventListener(kind, tell);
  globe.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      return tell(event);
    }
    const at = trees.indexOf(event.target);
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (at < 0 || !step) return;
    event.preventDefault();
    const next = trees[(at + step + trees.length) % trees.length];
    event.target.setAttribute('tabindex', '-1');
    next.setAttribute('tabindex', '0');
    next.focus();
  });

  const between = (low, high) => low + Math.random() * (high - low);
  const flakes = [...byId('flakes').children].map((element) => {
    const radius = Number(element.getAttribute('r'));
    return {
      element, x: Number(element.getAttribute('cx')), y: Number(element.getAttribute('cy')),
      drift: 0, speed: 0, fall: 0.2 + radius * 0.22, phase: between(0, 7),
    };
  });
  const place = (flake) => {
    flake.element.setAttribute('cx', flake.x.toFixed(1));
    flake.element.setAttribute('cy', flake.y.toFixed(1));
  };
  let frame = 0;
  const tick = (now) => {
    for (const flake of flakes) {
      flake.drift *= 0.97;
      flake.speed += (flake.fall - flake.speed) * 0.025;
      flake.x += flake.drift + Math.sin(now / 900 + flake.phase) * 0.18;
      flake.y += flake.speed;
      if (flake.y > 540) {
        flake.y = 24;
        flake.x = between(60, 540);
      }
      const across = flake.x - 300;
      const down = flake.y - 292;
      const far = Math.hypot(across, down);
      if (far > 265) {
        flake.x = 300 + (across * 265) / far;
        flake.y = 292 + (down * 265) / far;
        flake.drift *= -0.5;
        flake.speed *= 0.5;
      }
      place(flake);
    }
    frame = requestAnimationFrame(tick);
  };
  const snow = () => {
    cancelAnimationFrame(frame);
    if (!calm.matches && !document.hidden) frame = requestAnimationFrame(tick);
  };

  const scatter = () => {
    for (const flake of flakes) {
      flake.x = between(90, 510);
      flake.y = between(70, 500);
      place(flake);
    }
  };
  const shake = () => {
    if (calm.matches) return scatter();
    for (const flake of flakes) {
      flake.drift += (292 - flake.y) * 0.03 + between(-4, 4);
      flake.speed += (flake.x - 300) * 0.03 - between(1, 9);
    }
    globe.animate(
      [0, -3, 2.5, -1.8, 1, 0].map((angle) => ({ transform: `rotate(${angle}deg)` })),
      { duration: 700, easing: 'ease-out' },
    );
  };
  byId('shake').addEventListener('click', shake);

  let last = null;
  let dragged = false;
  globe.addEventListener('pointerdown', (event) => {
    last = [event.clientX, event.clientY];
    dragged = false;
  });
  addEventListener('pointermove', (event) => {
    if (!last) return;
    const across = event.clientX - last[0];
    const down = event.clientY - last[1];
    if (Math.abs(across) + Math.abs(down) < 4) return;
    last = [event.clientX, event.clientY];
    dragged = true;
    if (calm.matches) return;
    for (const flake of flakes) {
      flake.drift += across * between(0.02, 0.14);
      flake.speed += down * between(0.02, 0.14) - Math.abs(across) * between(0, 0.07);
    }
  });
  const release = () => {
    if (last && dragged && calm.matches) scatter();
    last = null;
  };
  addEventListener('pointerup', release);
  addEventListener('pointercancel', release);

  document.addEventListener('visibilitychange', () => {
    document.body.classList.toggle('paused', document.hidden);
    if (document.hidden) stop();
    snow();
  });
  calm.addEventListener('change', snow);
  snow();
})();
</script>
</body>
</html>
"""


def page(repos, title):
    """The self-contained HTML file."""
    months = [sum(repo.months[index] for repo in repos) for index in range(12)]
    stats = (f"{plural(sum(months), 'commit')} in {plural(len(repos), 'repo')}. "
             f"Busiest month: {MONTHS[months.index(max(months))]}.")
    data = {"monthNames": MONTHS,
            "repos": [{"name": repo.name, "language": repo.language, "total": repo.total, "months": repo.months}
                      for repo in repos]}
    fill = {
        "TITLE": escape(title),
        "MOTION": MOTION_CSS,
        "SCENE": scene(repos, title, False),
        "STATS": stats,
        "DATA": json.dumps(data, separators=(",", ":")).replace("<", "\\u003c"),
    }
    # One pass, so a name that looks like a placeholder is left alone.
    return re.sub("__(TITLE|MOTION|SCENE|STATS|DATA)__", lambda match: fill[match.group(1)], PAGE)


def parse_arguments(argv):
    """The command line."""
    parser = argparse.ArgumentParser(prog="yearglobe", description="Your year in git, in a snow globe you can send.")
    parser.add_argument("paths", nargs="*", default=["."], metavar="PATH",
                        help="folders to search for git repos, 3 levels deep (default: here)")
    parser.add_argument("-o", "--output", default="globe.html", help="HTML file to write (default: globe.html)")
    parser.add_argument("--svg", help="also write a still-standing SVG with falling snow")
    parser.add_argument("--year", type=int, default=date.today().year, help="year to draw (default: this year)")
    parser.add_argument("--author", action="append", default=[], metavar="TEXT",
                        help="count authors whose name or email contains TEXT (repeatable)")
    parser.add_argument("--everyone", action="store_true", help="count every author")
    parser.add_argument("--exclude", action="append", default=[], metavar="GLOB",
                        help="leave out repos whose name or folder matches (repeatable)")
    parser.add_argument("--hide-names", action="store_true", help='call the repos "House 1", "House 2", ...')
    parser.add_argument("--title", help="text on the base (default: the year)")
    return parser.parse_args(argv)


def fail(reason):
    """Print why there is no globe and exit 2."""
    note(reason)
    sys.exit(2)


def main(argv=None):
    """Read the repos, draw the globe, write the files."""
    options = parse_arguments(argv)
    for path in options.paths:
        if not os.path.isdir(path):
            fail(f"not a folder: {path}")
    if options.svg and os.path.realpath(options.svg) == os.path.realpath(options.output):
        fail(f"-o and --svg are the same file: {options.output}")
    if not shutil.which("git"):
        fail("git is not installed")
    repos, looked_for, found, readable = collect(options.paths, options.year, options.author,
                                                 options.everyone, options.exclude)
    where = ", ".join(os.path.abspath(path) for path in options.paths)
    if not found:
        fail(f"no git repos under {where} (searched 3 levels down)")
    if not readable:
        fail(f"found {plural(found, 'repo')} under {where}, but none with commits git can read")
    if not repos:
        if options.everyone:
            who = "anyone"
        elif options.author:
            who = "author matching " + " or ".join(repr(text) for text in options.author)
        else:
            who = " or ".join(looked_for) or "you (git config user.email and user.name are not set)"
        excluded = " after --exclude" if options.exclude else ""
        fail(f"no commits in {options.year} by {who} in {plural(readable, 'repo')}{excluded}. "
             "Try --author, --everyone or --year.")

    for index, repo in enumerate(repos):
        repo.name = f"House {index + 1}" if options.hide_names else clean(repo.name)
    title = clean(options.title if options.title is not None else str(options.year))
    outputs = [(options.output, page(repos, title))]
    if options.svg:
        outputs.append((options.svg, scene(repos, title, True)))
    written = []
    for path, text in outputs:
        data = text.encode("utf-8")
        try:
            with open(path, "wb") as handle:
                handle.write(data)
        except OSError as error:
            fail(f"cannot write {path}: {error.strerror}")
        written.append(f"{path} ({max(1, round(len(data) / 1000))} KB)")
    print(f"{plural(len(repos), 'repo')}, {plural(sum(repo.total for repo in repos), 'commit')}: {', '.join(written)}")
    if not options.hide_names:
        print(f"This file names {plural(len(repos), 'repo')}. Use --hide-names if some are private.")


if __name__ == "__main__":
    main()
