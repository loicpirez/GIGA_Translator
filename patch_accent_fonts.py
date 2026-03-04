#!/usr/bin/env python3
import argparse
import os
import struct
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ACCENT_GLYPH_MAP = {
    0x7B: "é",
    0x7C: "è",
    0x7D: "à",
    0x7E: "ç",
    0x60: "œ",
    0x5E: "æ",
    0x5B: "É",
    0x5D: "È",
    0x7F: "À",
    0x5C: "Ç",
    0x7A: "Œ",
    0x79: "Æ",
}


def parse_systemascii_fnt(data: bytes):
    if data[:4] != b"FNT\x00":
        raise ValueError("Invalid FNT magic")

    width, height, decomp_size, comp_size = struct.unpack_from("<IIII", data, 4)
    index_comp_off = 20
    data_off = index_comp_off + comp_size

    import zlib

    index_raw = zlib.decompress(data[index_comp_off:data_off])
    if len(index_raw) != decomp_size:
        raise ValueError(f"Index size mismatch: {len(index_raw)} vs {decomp_size}")
    if decomp_size % 12 != 0:
        raise ValueError("Unexpected index entry size (expected 12-byte records)")

    entries = []
    for i in range(decomp_size // 12):
        x, y, w, h, off = struct.unpack_from("<hhHHI", index_raw, i * 12)
        entries.append((x, y, w, h, off))

    return {
        "width": width,
        "height": height,
        "comp_size": comp_size,
        "index_comp_off": index_comp_off,
        "data_off": data_off,
        "entries": entries,
    }


def render_glyph(ch: str, width: int, height: int, font_path: str):
    if width == 0 or height == 0:
        return b""

    canvas = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(canvas)

    size = max(8, int(height * 0.95))
    font = None
    while size >= 6:
        try:
            font = ImageFont.truetype(font_path, size)
        except Exception:
            font = None
            break

        bbox = draw.textbbox((0, 0), ch, font=font)
        gw = bbox[2] - bbox[0]
        gh = bbox[3] - bbox[1]
        if gw <= width and gh <= height:
            break
        size -= 1

    if font is None:
        font = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), ch, font=font)
    gw = bbox[2] - bbox[0]
    gh = bbox[3] - bbox[1]
    x = (width - gw) // 2 - bbox[0]
    y = (height - gh) // 2 - bbox[1]

    draw.text((x, y), ch, fill=255, font=font)

    raw = bytearray()
    px = canvas.load()
    for yy in range(height):
        for xx in range(width):
            a = px[xx, yy]
            raw.append(a)
            raw.append(a)
    return bytes(raw)


def patch_font_file(src: Path, dst: Path, font_path: str):
    data = bytearray(src.read_bytes())
    meta = parse_systemascii_fnt(bytes(data))
    entries = meta["entries"]
    data_off = meta["data_off"]

    patched = 0
    for code, ch in ACCENT_GLYPH_MAP.items():
        index = code - 0x20
        if index < 0 or index >= len(entries):
            continue
        _, _, w, h, off = entries[index]
        if w == 0 or h == 0:
            continue

        glyph = render_glyph(ch, w, h, font_path)
        start = data_off + off
        end = start + (w * h * 2)
        if end > len(data):
            continue

        data[start:end] = glyph
        patched += 1

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    return patched


def main():
    parser = argparse.ArgumentParser(description="Patch systemascii FNT files with accented glyphs")
    parser.add_argument("--src-dir", required=True, help="Directory containing extracted .fnt files")
    parser.add_argument("--out-dir", required=True, help="Output directory for patched .fnt files")
    parser.add_argument("--font", required=False, help="TTF/TTC path used to render accents")
    args = parser.parse_args()

    src_dir = Path(args.src_dir)
    out_dir = Path(args.out_dir)

    if args.font:
        font_path = args.font
    else:
        candidates = [
            src_dir / "genshingothic-monospace-normal.ttf",
            src_dir / "dfpoco7.ttc",
        ]
        font_path = None
        for c in candidates:
            if c.exists():
                font_path = str(c)
                break
        if font_path is None:
            raise SystemExit("No font renderer source found (provide --font)")

    targets = sorted(src_dir.glob("systemascii*.fnt"))
    if not targets:
        raise SystemExit("No systemascii*.fnt files found")

    total = 0
    for src in targets:
        dst = out_dir / src.name
        count = patch_font_file(src, dst, font_path)
        total += count
        print(f"Patched {src.name}: {count} glyph slots")

    print(f"Done. Total patched slots: {total}")


if __name__ == "__main__":
    main()
