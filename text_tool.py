import struct
import json
import os
import argparse
import sys

def extract_text(bin_path, json_path):
    footer_data = b''
    strings = []
    
    with open(bin_path, 'rb') as f:
        # Read Header
        header = f.read(8)
        if len(header) < 8:
            print("Invalid header")
            return
            
        entry_count = struct.unpack('<I', header[4:8])[0]
        
        # Calculate offset
        table_offset = (entry_count * 8) + 8
        f.seek(table_offset)
        
        # Read String Count
        str_count_bytes = f.read(4)
        if not str_count_bytes:
            print(f"Error: {bin_path} seems truncated or invalid.")
            return
            
        str_count = struct.unpack('<I', str_count_bytes)[0]
        
        for i in range(str_count):
            raw = b''
            while True:
                c = f.read(1)
                if not c or c == b'\x00':
                    break
                raw += c
            try:
                s = raw.decode('shift_jis')
            except UnicodeDecodeError:
                s = raw.decode('utf-8', errors='ignore') # Fallback
            strings.append(s)
            
        final_pos = f.tell()
        print(f"Finished reading strings at {final_pos}")
        
        # Check for trailing data
        remaining = f.read()
        if remaining:
            print(f"Found {len(remaining)} bytes of extra data after strings.")
            footer_data = remaining
            
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(strings, f, indent=2, ensure_ascii=False)
    print(f"Extracted {len(strings)} strings to {json_path}")
    
    if footer_data:
        footer_path = json_path + '.footer'
        with open(footer_path, 'wb') as f:
            f.write(footer_data)
        print(f"Saved footer to {footer_path}")

def repack_text(original_bin, json_path, new_bin):
    data_block = b''
    
    with open(original_bin, 'rb') as f:
        # Read Header & Entries
        header = f.read(8)
        entry_count = struct.unpack('<I', header[4:8])[0]
        table_offset = (entry_count * 8) + 8
        
        f.seek(0)
        data_block = f.read(table_offset)
        
    with open(json_path, 'r', encoding='utf-8') as f:
        strings = json.load(f)
        
    footer_path = json_path + '.footer'
    footer_data = b''
    if os.path.exists(footer_path):
        with open(footer_path, 'rb') as f:
            footer_data = f.read()
            print(f"Loaded {len(footer_data)} bytes of footer data")
        
    with open(new_bin, 'wb') as f:
        f.write(data_block)
        
        # Write String Count
        f.write(struct.pack('<I', len(strings)))
        
        # Write Strings
        for s in strings:
            # Encode back to Shift-JIS (or compatible cp932)
            try:
                b = s.encode('shift_jis')
            except UnicodeEncodeError:
                b = s.encode('shift_jis', errors='replace')
            
            f.write(b)
            f.write(b'\x00') # Null terminator
            
        # Append Footer
        if footer_data:
            f.write(footer_data)
            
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
