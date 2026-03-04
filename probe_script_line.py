#!/usr/bin/env python3
import argparse
import struct
import zlib
import subprocess

import pac_tool


def read_cstring(data: bytes, pos: int):
    end = data.find(b"\x00", pos)
    if end == -1:
        end = len(data)
    raw = data[pos:end]
    try:
        text = raw.decode("cp932")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="ignore")
    return text, end + 1


def load_index(pac_bytes: bytes):
    magic = pac_bytes[0:4]
    if magic not in (b"PAC\x00", b"PAC\x7F"):
        raise ValueError("Not a PAC file")
    file_count = struct.unpack("<I", pac_bytes[4:8])[0]
    mode = struct.unpack("<I", pac_bytes[8:12])[0]

    index_comp_size = struct.unpack("<I", pac_bytes[-4:])[0]
    index_comp = bytearray(pac_bytes[-4 - index_comp_size:-4])
    for i in range(len(index_comp)):
        index_comp[i] = (~index_comp[i]) & 0xFF

    index_raw_size = file_count * 76
    index_raw = pac_tool.huffman_decompress(bytes(index_comp), index_raw_size)

    entries = []
    for i in range(file_count):
        row = index_raw[i * 76:(i + 1) * 76]
        name = row[:64].split(b"\x00", 1)[0].decode("cp932", errors="ignore").replace("\\", "/")
        offset = struct.unpack("<I", row[64:68])[0]
        file_size = struct.unpack("<I", row[68:72])[0]
        comp_size = struct.unpack("<I", row[72:76])[0]
        entries.append((name, offset, file_size, comp_size))
    return mode, entries


def extract_member(pac_bytes: bytes, mode: int, entry):
    _, offset, file_size, comp_size = entry
    blob = pac_bytes[offset:offset + comp_size]
    if comp_size == file_size:
        return blob
    if mode == 4:
        return zlib.decompress(blob)
    if mode == 7:
        try:
            import zstandard as zstd
            return zstd.ZstdDecompressor().decompress(blob, max_output_size=file_size)
        except Exception:
            p = subprocess.Popen(["zstd", "-d"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            out, err = p.communicate(blob)
            if p.returncode != 0:
                raise RuntimeError(f"zstd decode failed: {err.decode(errors='ignore')}")
            return out
    raise RuntimeError(f"Unsupported PAC mode: {mode}")


def probe_01_01(bin_data: bytes, count: int):
    entry_count = struct.unpack("<I", bin_data[4:8])[0]
    str_offset = (entry_count << 1) * 4 + 8
    str_count = struct.unpack("<I", bin_data[str_offset:str_offset + 4])[0]
    pos = str_offset + 5

    lines = []
    for i in range(max(str_count - 1, 0)):
        line, pos = read_cstring(bin_data, pos)
        lines.append(line)
        if len(lines) >= count:
            break
    return lines


def main():
    parser = argparse.ArgumentParser(description="Probe first lines from 01_01.bin inside Script.pac")
    parser.add_argument("pac_file", help="Path to Script.pac")
    parser.add_argument("--lines", type=int, default=8, help="How many lines to print")
    args = parser.parse_args()

    with open(args.pac_file, "rb") as f:
        pac_bytes = f.read()

    mode, entries = load_index(pac_bytes)
    target = None
    for e in entries:
        if e[0].lower() == "01_01.bin":
            target = e
            break

    if target is None:
        raise RuntimeError("01_01.bin not found in PAC")

    bin_data = extract_member(pac_bytes, mode, target)
    lines = probe_01_01(bin_data, args.lines)

    print(f"PAC mode={mode}, 01_01 first {len(lines)} lines:")
    for idx, line in enumerate(lines):
        print(f"[{idx}] {line}")


if __name__ == "__main__":
    main()
