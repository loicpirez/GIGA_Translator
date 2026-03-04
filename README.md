# GIGA Translator

A simplified, automated toolset for extracting, translating, and repacking NeXAS game scripts (`.pac` files).

## Recommended Safe Method (latest games)

For latest games, keep base archives untouched and use an override pack:

- Keep original `Update.pac` / `Script.pac` in place.
- Build a small `Update8.pac` with only changed `.bin` files.

This avoids crash-prone full archive replacement and follows game load priority.

## Setup

1. Place source PAC file(s) into `input/` (usually `Script.pac`, optionally `Update.pac`).
2. Ensure Python 3 is installed.
3. (Optional) Install `zstandard`:

```bash
pip install zstandard
```

## Usage

### 1. Extract to JSON

```bash
python3 auto_translate.py unpack
```

This unpacks PAC files from `input/` and writes editable JSON files to `output/json/`.

### 2. Translate

Edit JSON files in `output/json/`.

### 3. Build `Update8.pac` Override (safe)

```bash
python3 auto_translate.py pack-update8
```

Optional arguments:

```bash
python3 auto_translate.py pack-update8 Script Update8.pac
```

What it does:
- Compares edited JSON with original `.bin` strings.
- Rebuilds only changed `.bin` files.
- Packs only changed files into `output/packed/Update8.pac` (zstd/mode 7).

Copy `output/packed/Update8.pac` to your game folder.

### 4. Full Repack (legacy)

```bash
python3 auto_translate.py pack
```

This rebuilds full archives and is less safe for Aikiss than the override method.

## Encoding Note

NeXAS script text is CP932/Shift-JIS. Unsupported characters are normalized unless mapped by table.

`text_tool.py` now handles accent cases better:
- robust fallback for common Latin chars (`œ/æ/ç/ß`, etc.)
- transliteration for unsupported accents when no table mapping exists

By default, packing uses safe CP932-compatible output and transliterates accented Latin letters
(for example `é -> e`, `ç -> c`) to avoid CJK-looking glyph substitutions in-game.
If you explicitly want x0213 byte output, run with:

```bash
NEXAS_ENABLE_X0213=1 python3 auto_translate.py pack-update8
```

### Accent support with `tbl.txt`

`text_tool.py` auto-loads mappings from:
- `Translation_Kit/tbl.txt`
- `../tbl.txt`

Supported table encodings: UTF-16, UTF-8 (with/without BOM), CP932, Latin-1.

UTF-16 table example:

```text
E000=é
E001=è
E002=à
```

## Folders

- **input/**: Place original `.pac` files here.
- **output/json/**: Extracted text JSON for editing.
- **output/packed/**: Built PAC outputs.
- **tmp/**: Temporary working files.

