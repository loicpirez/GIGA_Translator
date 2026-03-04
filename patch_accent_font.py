import os
import struct
import zlib
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFont


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SYSTEM_SCAN = os.path.join(BASE_DIR, "tmp", "system_scan")
ACCENT_WORK = os.path.join(BASE_DIR, "tmp", "accent_font_work")
LOCAL_TBL = os.path.join(BASE_DIR, "tbl.txt")
ROOT_TBL = os.path.join(BASE_DIR, "..", "tbl.txt")

ACCENT_MAP = {
	"é": 0xE250,
	"è": 0xE253,
	"à": 0xE3C4,
	"ç": 0xE49D,
	"œ": 0xE746,
	"æ": 0xE785,
}

TARGET_FONTS = [
	"system12.fnt",
	"system14.fnt",
	"system16.fnt",
	"system16b.fnt",
	"system24b.fnt",
	"system32.fnt",
]

FALLBACK_TTF = [
	os.path.join(SYSTEM_SCAN, "genshingothic-monospace-normal.ttf"),
	os.path.join(SYSTEM_SCAN, "dfpoco7.ttc"),
]


@dataclass
class GlyphEntry:
	x: int
	y: int
	width: int
	height: int
	offset: int


def _load_tbl_lines(path):
	return open(path, "r", encoding="utf-16").read().splitlines()


def _build_code_to_index():
	lines = _load_tbl_lines(ROOT_TBL)
	code_to_index = {}
	for idx, line in enumerate(lines):
		if "=" not in line:
			continue
		left, _ = line.split("=", 1)
		left = left.strip().lower().replace("0x", "")
		if not left:
			continue
		try:
			code = int(left, 16)
		except ValueError:
			continue
		code_to_index[code] = idx
	return code_to_index


def _parse_simple_fnt(path):
	data = bytearray(open(path, "rb").read())
	if data[:4] != b"FNT\x00":
		raise ValueError(f"Bad FNT magic: {path}")

	width = struct.unpack_from("<I", data, 4)[0]
	height = struct.unpack_from("<I", data, 8)[0]
	decomp_size = struct.unpack_from("<I", data, 12)[0]
	comp_size = struct.unpack_from("<I", data, 16)[0]

	index_start = 20
	index_comp = bytes(data[index_start:index_start + comp_size])
	index_raw = bytearray(zlib.decompress(index_comp))
	if len(index_raw) != decomp_size:
		raise ValueError(f"Index size mismatch in {path}")
	if decomp_size % 12 != 0:
		raise ValueError(f"Unexpected index stride in {path}")

	glyph_count = decomp_size // 12
	entries = []
	for i in range(glyph_count):
		pos = i * 12
		x, y, w, h, off = struct.unpack_from("<hhHHI", index_raw, pos)
		entries.append(GlyphEntry(x, y, w, h, off))

	bitmap_start = index_start + comp_size
	bitmap_blob = data[bitmap_start:]
	return {
		"data": data,
		"width": width,
		"height": height,
		"decomp_size": decomp_size,
		"comp_size": comp_size,
		"index_start": index_start,
		"bitmap_start": bitmap_start,
		"index_raw": index_raw,
		"entries": entries,
		"bitmap_blob": bitmap_blob,
	}


def _choose_font(size_px):
	for p in FALLBACK_TTF:
		if os.path.exists(p):
			try:
				return ImageFont.truetype(p, size=max(10, size_px - 2))
			except Exception:
				continue
	return ImageFont.load_default()


def _render_glyph(ch, w, h):
	if w == 0 or h == 0:
		return b""
	image = Image.new("L", (w, h), 0)
	draw = ImageDraw.Draw(image)
	font = _choose_font(h)
	bbox = draw.textbbox((0, 0), ch, font=font)
	tw = max(1, bbox[2] - bbox[0])
	th = max(1, bbox[3] - bbox[1])
	x = max(0, (w - tw) // 2)
	y = max(0, (h - th) // 2)
	draw.text((x, y), ch, fill=255, font=font)
	pix = image.tobytes()
	out = bytearray(w * h * 2)
	for i, alpha in enumerate(pix):
		out[i * 2] = alpha
		out[i * 2 + 1] = alpha
	return bytes(out)


def _patch_font(font_path, code_to_index):
	fnt = _parse_simple_fnt(font_path)
	blob = bytearray(fnt["bitmap_blob"])
	entries = fnt["entries"]

	patched = 0
	for ch, code in ACCENT_MAP.items():
		if code not in code_to_index:
			continue
		idx = code_to_index[code]
		if idx >= len(entries):
			continue

		entry = entries[idx]
		size = entry.width * entry.height * 2
		if size <= 0:
			continue
		start = entry.offset
		end = start + size
		if end > len(blob):
			continue

		glyph = _render_glyph(ch, entry.width, entry.height)
		if len(glyph) != size:
			continue
		blob[start:end] = glyph
		patched += 1

	if patched == 0:
		return None

	out_data = bytearray(fnt["data"])
	out_data[fnt["bitmap_start"]:] = blob
	return bytes(out_data), patched


def _write_local_tbl_override():
	lines = []
	for ch, code in ACCENT_MAP.items():
		lines.append(f"{code:04X}={ch}")
	content = "\n".join(lines) + "\n"
	with open(LOCAL_TBL, "w", encoding="utf-16") as f:
		f.write(content)


def main():
	os.makedirs(ACCENT_WORK, exist_ok=True)
	code_to_index = _build_code_to_index()

	total = 0
	for name in TARGET_FONTS:
		src = os.path.join(SYSTEM_SCAN, name)
		if not os.path.exists(src):
			continue
		result = _patch_font(src, code_to_index)
		if result is None:
			print(f"skip {name}: no patched glyph")
			continue
		out_bytes, count = result
		dst = os.path.join(ACCENT_WORK, name)
		with open(dst, "wb") as f:
			f.write(out_bytes)
		print(f"patched {name}: {count} glyphs")
		total += count

	_write_local_tbl_override()
	print(f"local tbl override written: {LOCAL_TBL}")
	print(f"total patched glyph writes: {total}")


if __name__ == "__main__":
	main()

