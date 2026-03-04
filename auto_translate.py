import os
import shutil
import glob
import sys
import json
import tempfile
import pac_tool
import text_tool

# Directories
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INPUT_DIR = os.path.join(BASE_DIR, 'input')
OUTPUT_DIR = os.path.join(BASE_DIR, 'output')
TMP_DIR = os.path.join(BASE_DIR, 'tmp')

JSON_DIR = os.path.join(OUTPUT_DIR, 'json')
NEW_PAC_DIR = os.path.join(OUTPUT_DIR, 'packed')
UNPACKED_DIR = os.path.join(TMP_DIR, 'unpacked')
OVERRIDE_WORK_DIR = os.path.join(TMP_DIR, 'override_work')

def setup_dirs():
    for d in [INPUT_DIR, OUTPUT_DIR, TMP_DIR, JSON_DIR, NEW_PAC_DIR, UNPACKED_DIR, OVERRIDE_WORK_DIR]:
        os.makedirs(d, exist_ok=True)


def _load_json_strings(json_path):
    with open(json_path, "r", encoding="utf-8") as src_json:
        payload = json.load(src_json)
    if isinstance(payload, list):
        return payload
    return payload.get("strings", [])


def _json_differs_from_bin(bin_path, json_path):
    fd, tmp_json = tempfile.mkstemp(prefix="nexas_cmp_", suffix=".json", dir=TMP_DIR)
    os.close(fd)
    try:
        text_tool.extract_text(bin_path, tmp_json)
        original_strings = _load_json_strings(tmp_json)
        edited_strings = _load_json_strings(json_path)
        return original_strings != edited_strings
    finally:
        if os.path.exists(tmp_json):
            os.remove(tmp_json)

def unpack_all():
    pac_files = glob.glob(os.path.join(INPUT_DIR, '*.pac'))
    if not pac_files:
        print("No .pac files found in input/")
        return

    for pac_path in pac_files:
        print(f"Processing {pac_path}...")
        pac_name = os.path.splitext(os.path.basename(pac_path))[0]
        extract_dir = os.path.join(UNPACKED_DIR, pac_name)
        
        # 1. Extract PAC
        print(f"Extracting to {extract_dir}...")
        if os.path.exists(extract_dir):
            shutil.rmtree(extract_dir)
        
        tool = pac_tool.PacFile()
        tool.extract(pac_path, extract_dir)
        
        # 2. Extract Text from BINs
        json_out_dir = os.path.join(JSON_DIR, pac_name)
        os.makedirs(json_out_dir, exist_ok=True)
        
        bin_files = []
        for root, dirs, files in os.walk(extract_dir):
            for file in files:
                if file.endswith('.bin'):
                    bin_files.append(os.path.join(root, file))
        
        print(f"Found {len(bin_files)} .bin files. Extracting text...")
        
        for bin_path in bin_files:
            rel_path = os.path.relpath(bin_path, extract_dir)
            json_name = rel_path.replace('.bin', '.json').replace(os.sep, '_')
            json_path = os.path.join(json_out_dir, json_name)
            
            try:
                # We use the logic from text_tool directly
                text_tool.extract_text(bin_path, json_path)
            except Exception as e:
                print(f"Failed to extract text from {rel_path}: {e}")

    print("\nDone! Translate the JSON files in output/json/")

def pack_all():
    # Identify unpacked folders in tmp
    pac_names = [d for d in os.listdir(UNPACKED_DIR) if os.path.isdir(os.path.join(UNPACKED_DIR, d))]
    
    if not pac_names:
        print("No unpacked data found in tmp/unpacked/. Run unpacking first.")
        return

    for pac_name in pac_names:
        print(f"Repacking {pac_name}...")
        extract_dir = os.path.join(UNPACKED_DIR, pac_name)
        json_dir = os.path.join(JSON_DIR, pac_name)
        
        if not os.path.exists(json_dir):
            print(f"No JSON directory found for {pac_name}, skipping text injection.")
            continue
            
        # 1. Inject Text
        # Iterate over original BINs
        for root, dirs, files in os.walk(extract_dir):
            for file in files:
                if file.endswith('.bin'):
                    bin_path = os.path.join(root, file)
                    rel_path = os.path.relpath(bin_path, extract_dir)
                    
                    # Construct expected JSON path
                    # Since we flattened it in unpack:
                    json_name = rel_path.replace('.bin', '.json').replace(os.sep, '_')
                    json_path = os.path.join(json_dir, json_name)
                    
                    if os.path.exists(json_path):
                        # print(f"Injecting {json_name}...")
                        try:
                            # We write back directly to the tmp/unpacked bin file
                            text_tool.repack_text(bin_path, json_path, bin_path)
                        except Exception as e:
                            print(f"Error injecting {json_name}: {e}")
        
        # 2. Pack PAC
        out_pac_path = os.path.join(NEW_PAC_DIR, f"{pac_name}.new.pac")
        print(f"Packing to {out_pac_path}...")
        
        tool = pac_tool.PacFile()
        # Default to Mode 4 (Zlib) for compatibility, unless user asks (but simplicity is key here)
        # Using Zstd if available is better for Mode 7 matching.
        use_zstd = False
        try:
            import zstandard
            use_zstd = True
        except ImportError:
            pass
            
        tool.pack(extract_dir, out_pac_path, use_zstd=use_zstd)
        print(f"Created {out_pac_path}")


def pack_update8(source_pac_name="Script", out_name="Update8.pac"):
    extract_dir = os.path.join(UNPACKED_DIR, source_pac_name)
    json_dir = os.path.join(JSON_DIR, source_pac_name)

    if not os.path.isdir(extract_dir):
        print(f"Missing unpacked source: {extract_dir}")
        print("Run: python3 auto_translate.py unpack")
        return
    if not os.path.isdir(json_dir):
        print(f"Missing JSON source: {json_dir}")
        print("Run: python3 auto_translate.py unpack")
        return

    if os.path.exists(OVERRIDE_WORK_DIR):
        shutil.rmtree(OVERRIDE_WORK_DIR)
    os.makedirs(OVERRIDE_WORK_DIR, exist_ok=True)

    changed_count = 0
    scanned_count = 0

    for root, dirs, files in os.walk(extract_dir):
        for file in files:
            if not file.endswith('.bin'):
                continue

            bin_path = os.path.join(root, file)
            rel_path = os.path.relpath(bin_path, extract_dir)
            json_name = rel_path.replace('.bin', '.json').replace(os.sep, '_')
            json_path = os.path.join(json_dir, json_name)
            if not os.path.exists(json_path):
                continue

            scanned_count += 1
            try:
                if not _json_differs_from_bin(bin_path, json_path):
                    continue
            except Exception as e:
                print(f"Skip compare failed for {rel_path}: {e}")
                continue

            out_bin = os.path.join(OVERRIDE_WORK_DIR, rel_path)
            os.makedirs(os.path.dirname(out_bin), exist_ok=True)

            try:
                text_tool.repack_text(bin_path, json_path, out_bin)
                changed_count += 1
                print(f"Override add: {rel_path}")
            except Exception as e:
                print(f"Failed repack {rel_path}: {e}")

    if changed_count == 0:
        print(f"No changed .bin detected (scanned {scanned_count}).")
        print("Nothing to pack into Update8.")
        return

    out_pac_path = os.path.join(NEW_PAC_DIR, out_name)
    tool = pac_tool.PacFile()
    tool.pack(OVERRIDE_WORK_DIR, out_pac_path, use_zstd=True)
    print(f"Created safe override: {out_pac_path} (files: {changed_count})")

if __name__ == "__main__":
    setup_dirs()
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python3 auto_translate.py unpack   # Extract .pac from input/ -> json in output/")
        print("  python3 auto_translate.py pack     # Inject json from output/ -> .pac in output/packed/")
        print("  python3 auto_translate.py pack-update8 [SourcePacName] [OutPacName]")
        print("                                   # Build minimal override PAC (default: Script -> Update8.pac)")
        sys.exit(1)
        
    cmd = sys.argv[1]
    if cmd == "unpack":
        unpack_all()
    elif cmd == "pack":
        pack_all()
    elif cmd == "pack-update8":
        source_name = sys.argv[2] if len(sys.argv) >= 3 else "Script"
        out_name = sys.argv[3] if len(sys.argv) >= 4 else "Update8.pac"
        pack_update8(source_name, out_name)
    else:
        print(f"Unknown command: {cmd}")
