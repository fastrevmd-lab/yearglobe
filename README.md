<p align="center"><img src="mechub-mark.svg" width="64" alt="mechub mark"></p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="core-axiom.svg">
    <img src="core-axiom-light.svg" width="604" alt="Core axiom: Deterministic decides. The model explains. A human approves.">
  </picture>
</p>

# yearglobe

> a mechub project — your year in git, in a snow globe you can send.

<p align="center"><img src="docs/globe.svg" width="420" alt="A snow globe holding a village of 21 houses at night"></p>

yearglobe reads the git repos on your disk and writes one HTML file. Inside is a
snow globe with a house for each repo. Send the file to someone. It needs no
server and loads nothing from the network. The picture above uses made-up repos.

## Install

Needs Python 3.11 or later and git.

```sh
uvx --from git+https://github.com/fastrevmd-lab/yearglobe yearglobe ~/code
```

## Usage

```
yearglobe [PATH...] [-o globe.html] [--svg globe.svg] [--year 2026]
          [--author TEXT] [--everyone] [--exclude GLOB] [--hide-names] [--title TEXT]
```

```
$ yearglobe code --author robin --svg globe.svg
21 repos, 2,651 commits: globe.html (86 KB), globe.svg (73 KB)
This file names 21 repos. Use --hide-names if some are private.
```

If nothing matches, it says who it looked for and exits with code 2:

```
$ yearglobe code
yearglobe: no commits in 2026 by Alex Example or alex@example.com in 21 repos. Try --author, --everyone or --year.
```

- `PATH`: folders to search, 3 levels deep. Default: the current folder.
- `--author TEXT`: part of a name or email. Repeat it for more. By default you are
  whoever `git config user.email` and `user.name` say you are in each repo.
- `--everyone`: count all authors.
- `--exclude GLOB`: leave out repos by name or folder name, for example `'client-*'`.
- `--hide-names`: repos become "House 1", "House 2" and so on.
- `--svg FILE`: also write a picture with falling snow, for a README or a web page.
- `--title TEXT`: the words on the base. Default: the year.

## How to read the globe

- One house is one project. Clones and worktrees of it count once.
- A taller house has more commits. Height grows with the square root, so one very
  busy repo does not flatten the others.
- The wall colour is the most common language. Point at a house to see its name.
- Lit windows show the share of commits made from 18:00 to 06:00, in the author's
  own time. A house has only a few windows, so the share is rounded.
- The 21 busiest repos are houses. The rest are pine trees on the ridge behind.
- **Play** grows the village month by month. **Shake**, or drag the globe.

The pines, snowman, lamps and smoke behind and between are decoration.
In a small village the pines at the sides are decoration too.

Keyboard: Tab moves from house to house. The repo pines are one Tab stop; the arrow
keys move among them.

## Privacy

The files never contain emails, folder paths or remote URLs. The HTML contains repo
names (from the remote URL, else the folder name) unless you use `--hide-names`.
The SVG contains no repo names. Both still show your commit counts, languages and
working hours.

`--hide-names` does not change `--title`. Read your file before you send it.

## Limits

- Counts commits on local and remote-tracking branches and `HEAD`, without merges.
  Stashes and tags are not counted. Fetch first if you want the latest.
- Shallow clones only count the history they have.
- Bare repos and submodules inside a repo are not searched.
- With several hundred repos the pines overlap and are hard to point at.

## Development

```sh
python3 -m unittest discover -s tests
```

Everything is in `yearglobe.py`, page template included. No dependencies.

Licensed under [MIT](LICENSE).
