<div align="center">

# 🧹 arrumei

**Tidy up messy folders (like Downloads) in seconds, with dry runs, undo and duplicate detection.**

[![CI](https://github.com/martinovskidaniel04-dotcom/Arrumei/actions/workflows/ci.yml/badge.svg)](https://github.com/martinovskidaniel04-dotcom/Arrumei/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![mypy: strict](https://img.shields.io/badge/mypy-strict-2a6db2.svg)](https://mypy-lang.org/)

[Português](README.md) · **English**

<img src="docs/demo.gif" alt="arrumei demo: dry run, organize and undo" width="760">

</div>

---

*"Arrumei"* is Portuguese for *"I tidied up"*. `arrumei` takes a chaotic folder
and moves each file into a category subfolder (**Imagens, Documentos, Vídeos,
Áudio, Compactados, Código, Outros**, meaning Images, Documents, Videos, Audio,
Archives, Code and Other), optionally split by **year/month**. It is **safe by
default**: it only simulates until you pass `--apply`, never overwrites anything,
and every run can be reverted with `arrumei undo`.

> The command-line messages and default folder names are in Brazilian
> Portuguese. Folder names are fully configurable (see the Configuration section below).

## ✨ Highlights

- 🔍 **Dry run by default.** See exactly what will happen before anything changes.
- ↩️ **Undo.** Every run writes a JSON log; `arrumei undo` restores everything, and you can undo repeatedly to walk back through history.
- 🧬 **SHA-256 duplicates.** Finds identical copies even when their names differ, and can set them aside in `_Duplicados`.
- 🛡️ **Does no harm.** It never overwrites, never leaves the target folder, never follows links, and skips hidden, system and in-use files.
- 🗓️ **By date.** `--by-date` creates `Imagens/2024/03/...` from the modification time.
- ⚙️ **YAML rules.** Add categories, remap extensions, ignore glob patterns.
- 💻 **Cross-platform.** Linux, macOS and Windows, tested in CI on Python 3.10 to 3.14.
- 📦 **Lightweight.** Only the standard library plus PyYAML.

## 📦 Installation

Requires **Python 3.10+**.

```bash
# Recommended for command-line tools: pipx (isolated environment)
pipx install git+https://github.com/martinovskidaniel04-dotcom/Arrumei.git

# Or with pip
pip install git+https://github.com/martinovskidaniel04-dotcom/Arrumei.git

# Or from source
git clone https://github.com/martinovskidaniel04-dotcom/Arrumei.git
cd Arrumei
pip install .
```

Then run `arrumei --version` (or `python -m arrumei --version`).

## 🚀 Quick start

```bash
arrumei ~/Downloads                     # 1. preview the plan (nothing moves)
arrumei ~/Downloads --apply             # 2. actually organize
arrumei undo ~/Downloads                # 3. changed your mind? undo it
```

On Windows (PowerShell): `arrumei "$env:USERPROFILE\Downloads"`.

### Before and after

```text
Downloads/                              Downloads/
├── IMG_2041.jpg                        ├── Imagens/IMG_2041.jpg
├── IMG_2041 (1).jpg   ← identical copy ├── Documentos/contrato-aluguel.pdf
├── contrato-aluguel.pdf                ├── Vídeos/aula-01.mp4
├── aula-01.mp4                         ├── Áudio/podcast-ep12.mp3
├── podcast-ep12.mp3                    ├── Compactados/fotos-viagem.zip
├── fotos-viagem.zip                    ├── Outros/instalador.exe
├── instalador.exe                      ├── _Duplicados/IMG_2041 (1).jpg
├── filme.mkv.part     ← downloading    ├── filme.mkv.part   ← untouched
└── .DS_Store          ← system file    ├── .DS_Store        ← untouched
                                        └── .arrumei/history/<id>.json  ← undo log
```

*(result of `arrumei ~/Downloads --apply --move-duplicates`)*

## 🧰 Commands and options

| Command | Description |
| --- | --- |
| `arrumei FOLDER [options]` | Organize the folder (shortcut for `arrumei organize FOLDER`). |
| `arrumei undo FOLDER [--dry-run]` | Undo the most recent run that has not been undone yet. |
| `arrumei config [-o FILE]` | Print (or save as UTF-8) the default rules as YAML. |

| Option | What it does |
| --- | --- |
| `--dry-run` | **Default.** Show the plan without moving anything. |
| `--apply` | Perform the moves. |
| `--by-date` | Year/month subfolders from the modification time: `Imagens/2024/03/photo.jpg`. |
| `-r`, `--recursive` | Include files from subfolders (flattens the structure). Existing category folders are not reorganized. |
| `-i`, `--ignore PATTERN` | Glob pattern to skip (repeatable). Matched case-insensitively against the name and the relative path. E.g. `--ignore "*.iso" --ignore "projects/"`. |
| `-d`, `--move-duplicates` | Move identical copies (same SHA-256) to `_Duplicados`. |
| `-c`, `--config FILE` | Use rules from a YAML file. |
| `-v`, `--verbose` | Show details: skipped files and why, sizes, which rules were used. |
| `--no-color` | Disable colors (the [`NO_COLOR`](https://no-color.org) convention is honored too). |

### More examples

```bash
# Split photos and documents by year/month
arrumei ~/Downloads --by-date --apply

# Include subfolders, but skip ISO images and the "projects" folder
arrumei ~/Downloads -r --ignore "*.iso" --ignore "projects/" --apply

# Set duplicates aside for later review (nothing is deleted)
arrumei ~/Downloads --move-duplicates --apply

# Preview the undo, then really undo
arrumei undo ~/Downloads --dry-run
arrumei undo ~/Downloads

# See everything that was skipped, and why
arrumei ~/Downloads -v
```

**Exit codes:** `0` success · `1` error or some move failed · `2` usage error · `130` interrupted (Ctrl+C).

## ⚙️ Configuration (YAML)

Default rules are built in. To customize them:

```bash
arrumei config -o my-rules.yaml          # export the default rules
arrumei ~/Downloads --config my-rules.yaml
```

A **`.arrumei.yaml` file inside the target folder** is picked up automatically.
Precedence: `--config` → `.arrumei.yaml` in the folder → built-in defaults.

```yaml
# my-rules.yaml
extend_defaults: true        # merge with the defaults (false = only yours)

fallback: Other              # where unknown extensions go
duplicates_folder: Duplicates

ignore:                      # glob patterns that are never moved
  - "*.torrent"
  - "work/*"

categories:
  Images: [jpg, jpeg, png, gif, webp, heic]   # replaces "Imagens" for these extensions
  Spreadsheets: [xlsx, xls, ods, csv]         # "csv" leaves "Documentos"
  Installers: [exe, msi, dmg, deb, rpm, appimage]
  Código: []                                  # disable: .py, .js... go to the fallback
```

Merge rules with `extend_defaults: true`:

- A category's list **replaces** that category's default list.
- An extension belongs **only** to the category where you list it.
- Compound extensions work: `tar.gz` wins over `gz`.
- Category names are validated (no `/`, `..`, Windows reserved names, etc.).

> Tip: with `extend_defaults: false` you can define an English-only set of
> folders (`Images`, `Documents`, `Videos`...).

<details>
<summary><b>Default categories</b></summary>

| Category | Extensions (summary) |
| --- | --- |
| Imagens (Images) | jpg, jpeg, png, gif, webp, heic, svg, raw, psd… |
| Documentos (Documents) | pdf, doc(x), odt, txt, md, xls(x), csv, ppt(x), epub… |
| Vídeos (Videos) | mp4, mkv, avi, mov, webm, m4v… |
| Áudio (Audio) | mp3, wav, flac, aac, ogg, m4a, opus… |
| Compactados (Archives) | zip, rar, 7z, tar, gz, tar.gz, iso, dmg… |
| Código (Code) | py, js, ts, java, c, cpp, go, rs, html, css, json, yaml, sql… |
| Outros (Other) | everything else |

Full list: `arrumei config`.

</details>

## 🛡️ Safety guarantees

- **Never overwrites.** The destination name is reserved atomically; conflicts become `name (1).ext`, `name (2).ext`... (case-insensitive, so it is safe on Windows and macOS).
- **Never leaves the target folder.** Symbolic links and junctions are neither followed nor moved, and every destination is checked after resolving its path.
- **Leaves alone:** hidden files (`.dotfiles`, the Windows hidden attribute, the macOS hidden flag), system files (`desktop.ini`, `Thumbs.db`, `.DS_Store`...), unfinished downloads (`.part`, `.crdownload`, `.download`...), Office lock files, and files **open in other programs** (Linux via `/proc`; Windows via file locks).
- **Re-checks before moving.** A file that changed between the scan and the move is skipped.
- **Protected folders.** It refuses to organize the filesystem root or your whole home folder.
- **Reliable undo.** The log is written atomically, even if you interrupt with Ctrl+C.
- **Duplicates are never deleted.** They are only set aside for you to review.

### How duplicates are detected

1. Files are grouped by size; only files sharing a size are read, so it stays fast on large folders.
2. SHA-256 confirms identical content.
3. The **already organized** file is kept (e.g. `Imagens/photo.jpg` from a previous run); otherwise the **oldest** one. The other copies are the duplicates.
4. Empty files are ignored.

## 🗺️ Roadmap

- [ ] Publish to PyPI (`pip install arrumei`)
- [ ] English messages (i18n)
- [ ] `watch` mode: organize automatically when new files arrive
- [ ] Rules by name, size and age (e.g. `invoice*.pdf` → `Finance`)
- [ ] In-use file detection on macOS
- [ ] `arrumei history` to list previous runs
- [ ] Progress bar for very large folders
- [ ] Option to send duplicates to the system trash

## 🤝 Contributing

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) (it has an
English summary) for the dev setup, tests/lint and commit conventions. Notable
changes are listed in [CHANGELOG.md](CHANGELOG.md).

## 📄 License

[MIT](LICENSE)
