import argparse
import json
import os
import struct
import tempfile
import unicodedata


_CHAR_TABLE = None
_ENABLE_X0213 = os.environ.get("NEXAS_ENABLE_X0213", "0") == "1"
_ENABLE_ACCENT_FONT_PATCH = os.environ.get("NEXAS_ACCENT_FONT_PATCH", "0") == "1"

_ACCENT_RESERVED_BYTES = {
    "é": b"\x7b",
    "è": b"\x7c",
    "à": b"\x7d",
    "ç": b"\x7e",
    "œ": b"\x60",
    "æ": b"\x5e",
    "É": b"\x5b",
    "È": b"\x5d",
    "À": b"\x7f",
    "Ç": b"\x5c",
    "Œ": b"\x7a",
    "Æ": b"\x79",
}

_ACCENT_FALLBACKS = {
    "œ": "oe",
    "Œ": "OE",
    "æ": "ae",
    "Æ": "AE",
    "ß": "ss",
    "ç": "c",
    "Ç": "C",
}


def _is_latin_extended(ch):
    if len(ch) != 1:
        return False
    if ord(ch) < 0x80:
        return False
    name = unicodedata.name(ch, "")
    return "LATIN" in name


def _safe_latin_fallback(ch):
    if ch in _ACCENT_FALLBACKS:
        return _ACCENT_FALLBACKS[ch]

    normalized = unicodedata.normalize("NFKD", ch)
    ascii_safe = "".join(c for c in normalized if not unicodedata.combining(c))
    ascii_safe = ascii_safe.replace("’", "'").replace("“", '"').replace("”", '"')
    if not ascii_safe:
        return "?"
    return ascii_safe


def _read_cstring(src):
    raw = b""
    while True:
        byte = src.read(1)
        if not byte or byte == b"\x00":
            break
        raw += byte
    try:
        return raw.decode("cp932")
    except UnicodeDecodeError:
        try:
            return raw.decode("shift_jisx0213")
        except UnicodeDecodeError:
            return raw.decode("utf-8", errors="ignore")


def _read_cstring_raw(src):
    raw = b""
    while True:
        byte = src.read(1)
        if not byte or byte == b"\x00":
            break
        raw += byte
    return raw


def _skip_cstrings(src, count):
    for _ in range(count):
        while True:
            byte = src.read(1)
            if not byte or byte == b"\x00":
                break


def _load_tbl_mapping():
    candidates = [
        os.path.join(os.path.dirname(__file__), "tbl.txt"),
        os.path.join(os.path.dirname(__file__), "..", "tbl.txt"),
    ]

    mapping = {}
    encodings = ["utf-16", "utf-8-sig", "utf-8", "cp932", "latin1"]

    for path in candidates:
        if not os.path.exists(path):
            continue

        loaded = False
        for enc in encodings:
            try:
                with open(path, "r", encoding=enc) as f:
                    for raw_line in f:
                        line = raw_line.strip()
                        if not line or line.startswith("#") or "=" not in line:
                            continue

                        left, right = line.split("=", 1)
                        left = left.strip().lower().replace("0x", "")
                        right = right.strip()
                        if not left:
                            continue

                        try:
                            code = int(left, 16)
                        except ValueError:
                            continue

                        if right == r"\n":
                            key = "\n"
                        elif right == r"\r":
                            key = "\r"
                        elif right == r"\t":
                            key = "\t"
                        elif right == "":
                            key = "="
                        else:
                            key = right[0]

                        if code > 0xFF:
                            val = struct.pack(">H", code)
                        else:
                            val = struct.pack("B", code)

                        if key not in mapping:
                            mapping[key] = val

                loaded = True
                break
            except Exception:
                continue

        if not loaded:
            continue
    return mapping


def _encode_game_text(text):
    global _CHAR_TABLE
    if _CHAR_TABLE is None:
        _CHAR_TABLE = _load_tbl_mapping()

    out = bytearray()
    for ch in text:
        if not _ENABLE_ACCENT_FONT_PATCH and _is_latin_extended(ch):
            out.extend(_safe_latin_fallback(ch).encode("cp932", errors="replace"))
            continue

        if _ENABLE_ACCENT_FONT_PATCH and ch in _ACCENT_RESERVED_BYTES:
            out.extend(_ACCENT_RESERVED_BYTES[ch])
            continue

        if ch in _CHAR_TABLE:
            out.extend(_CHAR_TABLE[ch])
            continue

        try:
            out.extend(ch.encode("cp932"))
            continue
        except UnicodeEncodeError:
            pass

        if _ENABLE_X0213:
            try:
                out.extend(ch.encode("shift_jisx0213"))
                continue
            except UnicodeEncodeError:
                pass

        if ch in _ACCENT_FALLBACKS:
            out.extend(_ACCENT_FALLBACKS[ch].encode("cp932", errors="replace"))
            continue

        out.extend(_safe_latin_fallback(ch).encode("cp932", errors="replace"))
    return bytes(out)


def extract_text(bin_path, json_path):
    with open(bin_path, "rb") as src:
        src.seek(4)
        entry_count = struct.unpack("<I", src.read(4))[0]
        str_offset = (entry_count << 1) * 4 + 8
        src.seek(str_offset)
        str_count = struct.unpack("<I", src.read(4))[0]

        src.seek(src.tell() + 1)
        editable_count = max(str_count - 1, 0)
        strings = [_read_cstring(src) for _ in range(editable_count)]

    payload = {
        "editable_count": editable_count,
        "strings": strings,
    }
    with open(json_path, "w", encoding="utf-8") as dst:
        json.dump(payload, dst, ensure_ascii=False, indent=2)
    print(f"Extracted {editable_count} editable strings -> {json_path}")


def repack_text(original_bin, json_path, new_bin):
    with open(json_path, "r", encoding="utf-8") as src_json:
        payload = json.load(src_json)

    if isinstance(payload, list):
        strings = payload
        expected_count = None
    else:
        strings = payload.get("strings", [])
        expected_count = payload.get("editable_count")

    same_path = os.path.abspath(original_bin) == os.path.abspath(new_bin)
    tmp_output = None
    if same_path:
        tmp_fd, tmp_output = tempfile.mkstemp(prefix="nexas_repack_", suffix=".bin", dir=os.path.dirname(new_bin) or ".")
        os.close(tmp_fd)
        output_path = tmp_output
    else:
        output_path = new_bin

    try:
        with open(original_bin, "rb") as src, open(output_path, "wb") as dst:
            src.seek(4)
            entry_count = struct.unpack("<I", src.read(4))[0]
            str_offset = (entry_count << 1) * 4 + 8

            src.seek(str_offset)
            str_count = struct.unpack("<I", src.read(4))[0]
            editable_count = max(str_count - 1, 0)

            if expected_count is None and len(strings) == editable_count + 1:
                strings = strings[1:]

            if expected_count is not None and expected_count != editable_count:
                raise ValueError(f"JSON editable_count={expected_count}, but BIN expects {editable_count}")
            if len(strings) != editable_count:
                raise ValueError(
                    f"JSON has {len(strings)} strings, but BIN expects exactly {editable_count}. "
                    "Do not add/remove lines; only edit text content."
                )

            src.seek(str_offset)
            _ = struct.unpack("<I", src.read(4))[0]
            src.seek(src.tell() + 1)
            original_raw = []
            original_decoded = []
            for _ in range(editable_count):
                raw = _read_cstring_raw(src)
                original_raw.append(raw)
                try:
                    original_decoded.append(raw.decode("cp932"))
                except UnicodeDecodeError:
                    try:
                        original_decoded.append(raw.decode("shift_jisx0213"))
                    except UnicodeDecodeError:
                        original_decoded.append(raw.decode("utf-8", errors="ignore"))
            tail_data = src.read()

            src.seek(0)
            dst.write(src.read(str_offset + 5))

            for i, line in enumerate(strings):
                if line == original_decoded[i]:
                    dst.write(original_raw[i])
                else:
                    dst.write(_encode_game_text(line))
                dst.write(b"\x00")
            dst.write(tail_data)

        if same_path:
            os.replace(output_path, new_bin)
    finally:
        if same_path and tmp_output and os.path.exists(tmp_output):
            os.remove(tmp_output)

    print(f"Repacked {new_bin}")

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='NeXAS Bin Text Tool')
    subparsers = parser.add_subparsers(dest='command', required=True)
    
    p_extract = subparsers.add_parser('extract', help='Extract strings to JSON')
    p_extract.add_argument('bin_file', help='Input .bin file')
    p_extract.add_argument('json_file', help='Output .json file')
    
    p_repack = subparsers.add_parser('repack', help='Repack strings into binary')
    p_repack.add_argument('original_bin', help='Original .bin file (reference)')
    p_repack.add_argument('json_file', help='Input .json file with edited text')
    p_repack.add_argument('new_bin', help='Output .bin file')
    
    args = parser.parse_args()
    
    if args.command == 'extract':
        extract_text(args.bin_file, args.json_file)
    elif args.command == 'repack':
        repack_text(args.original_bin, args.json_file, args.new_bin)
