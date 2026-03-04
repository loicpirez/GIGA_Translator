#!/usr/bin/env python3
import struct
import io
import os
import sys
import zlib
import fnmatch
import subprocess
from ctypes import c_uint32

# Try importing zstandard for Zstd support (Mode 7)
try:
    import zstandard as zstd
    HAS_ZSTD = True
except ImportError:
    HAS_ZSTD = False

class BitReader:
    def __init__(self, data):
        self.stream = data
        self.curbyte = 0
        self.curbits = 0
        self.cache = 0
        self.length = len(data)

    def get_bit(self):
        if self.curbits == 0:
            if self.curbyte >= self.length:
                return -1
            self.cache = self.stream[self.curbyte]
            self.curbyte += 1
            self.curbits = 8
        
        # Read from MSB
        bit = (self.cache >> (self.curbits - 1)) & 1
        self.curbits -= 1
        return bit

    def get_byte(self):
        if self.curbits == 0:
            if self.curbyte >= self.length:
                return -1
            byte = self.stream[self.curbyte]
            self.curbyte += 1
            return byte
        
        # Assemble byte bit by bit if not aligned (or just use get_bits logic)
        val = 0
        for _ in range(8):
            bit = self.get_bit()
            if bit == -1: return -1
            val = (val << 1) | bit
        return val

class BitWriter:
    def __init__(self):
        self.stream = bytearray()
        self.cache = 0
        self.curbits = 0

    def put_bit(self, bit):
        self.curbits += 1
        self.cache = (self.cache << 1) | (bit & 1)
        if self.curbits == 8:
            self.stream.append(self.cache)
            self.curbits = 0
            self.cache = 0

    def put_byte(self, byte):
        for i in range(7, -1, -1):
            self.put_bit((byte >> i) & 1)
            
    def flush(self):
        if self.curbits > 0:
            self.stream.append(self.cache << (8 - self.curbits))
            self.curbits = 0
            self.cache = 0
    
    def get_data(self):
        self.flush()
        return bytes(self.stream)

class HuffmanNode:
    def __init__(self, weight=0, value=None):
        self.weight = weight
        self.value = value
        self.left = None
        self.right = None
        self.code = 0
        self.code_len = 0

def build_huffman_tree_from_stream(reader):
    bit = reader.get_bit()
    if bit == -1: return None
    
    node = HuffmanNode()
    if bit == 1:
        # Internal node
        node.left = build_huffman_tree_from_stream(reader)
        node.right = build_huffman_tree_from_stream(reader)
        return node
    else:
        # Leaf node
        val = reader.get_byte()
        if val == -1: return None
        node.value = val
        return node

def huffman_decompress(data, uncompr_size):
    reader = BitReader(data)
    root = build_huffman_tree_from_stream(reader)
    if not root: return b""
    
    uncompr = bytearray()
    
    # Check simple case (root is leaf? C code handles it differently, check logic)
    # The C code checks `if (retval != 256) return -1` implying root MUST be internal?
    # Actually `huffman_tree_create` returns the leaf code in `retval`.
    # Wait, existing C logic:
    # `if (huffman_tree_create(&bits, children, &index, &retval))`
    # If the root is a leaf, `retval` holds the value (0-255).
    # If root is internal, `retval` is 256 (init value).
    # `if (retval != 256) return -1;` -> This fails if root is leaf!
    # So the PAC format requires at least 2 symbols?
    # Or maybe the check means "Root MUST be internal (at least 2 children)".
    # Let's assume standardized tree.

    curr = root
    while len(uncompr) < uncompr_size:
        bit = reader.get_bit()
        if bit == -1: break
        
        if bit == 1:
            curr = curr.right
        else:
            curr = curr.left
            
        if curr.value is not None:
             uncompr.append(curr.value)
             curr = root
             
    return bytes(uncompr)

def huffman_compress(data):
    if not data: return b""
    
    # 1. Count frequencies
    counts = {}
    for b in data:
        counts[b] = counts.get(b, 0) + 1
        
    nodes = [HuffmanNode(weight=count, value=byte) for byte, count in counts.items()]
    
    # 2. Build Tree
    # Ensure correct sort order (DESCENDING by weight as per C logic analysis)
    # Actually, simpler to just use heapq and pop smallest.
    # The serialization is what matters. If I serialize my tree, the decompressor will rebuild MY tree.
    # So any valid Huffman tree works.
    import heapq
    heap = []
    # Use (weight, value) as tiebreaker for deterministic output
    for n in nodes:
        heapq.heappush(heap, (n.weight, n.value, n))
        
    while len(heap) > 1:
        w1, v1, n1 = heapq.heappop(heap)
        w2, v2, n2 = heapq.heappop(heap)
        parent = HuffmanNode(weight=w1+w2)
        parent.left = n1
        parent.right = n2
        # Push back
        heapq.heappush(heap, (parent.weight, min(v1, v2), parent)) # Use dummy value for tiebreaker
        
    root = heap[0][2]
    
    # 3. Generate Codes
    codes = {}
    def generate_codes(node, code, length):
        if node.value is not None:
            codes[node.value] = (code, length)
            return
        generate_codes(node.left, code << 1, length + 1)
        generate_codes(node.right, (code << 1) | 1, length + 1)
        
    generate_codes(root, 0, 0)
    
    # 4. Serialize Tree and Data
    writer = BitWriter()
    
    def write_tree(node):
        if node.value is not None:
            writer.put_bit(0)
            writer.put_byte(node.value)
        else:
            writer.put_bit(1)
            write_tree(node.left)
            write_tree(node.right)
            
    write_tree(root)
    
    # Write Data
    for b in data:
        code, length = codes[b]
        # Write code bits (MSB first? No, codes constructed left shift. MSB corresponds to first step from root)
        # Yes, `code << 1` puts previous bits to higher significance.
        # But wait, `put_bit` writes sequentially.
        # If I traverse Left (0), Right (1).
        # Logic: `code = (code << 1) | bit`.
        # Example: Left -> 0. Right -> 1. Code `01` (binary 1).
        # We need to write 0 then 1.
        # `codes[b]` stores `(code, length)`.
        # We need to extract bits from MSB of `code`.
        # `length` tells us how many bits.
        for i in range(length - 1, -1, -1):
            writer.put_bit((code >> i) & 1)
            
    return writer.get_data()

class PacFile:
    def __init__(self):
        self.files = []
        self.mode = 4 # Default to Zlib
        
    def extract(self, pac_path, out_dir):
        with open(pac_path, 'rb') as f:
            magic = f.read(4)
            if magic not in [b'PAC\0', b'PAC\x7F']:
                print("Invalid Magic")
                return
            
            num_files = struct.unpack('<I', f.read(4))[0]
            mode = struct.unpack('<I', f.read(4))[0]
            print(f"Files: {num_files}, Mode: {mode}")
            
            # Read Index
            f.seek(-4, os.SEEK_END)
            com_size = struct.unpack('<I', f.read(4))[0]
            f.seek(-4 - com_size, os.SEEK_END)
            cdata = bytearray(f.read(com_size))
            
            # Decrypt Index
            for i in range(len(cdata)):
                cdata[i] = (~cdata[i]) & 0xFF
            
            index_size = num_files * 76
            index_data = huffman_decompress(cdata, index_size)
            
            if not os.path.exists(out_dir):
                os.makedirs(out_dir)

            for i in range(num_files):
                entry = index_data[i*76:(i+1)*76]
                name_bytes = entry[:64].rstrip(b'\0')
                try:
                    name = name_bytes.decode('shift_jis') # or 'cp932'
                except:
                    name = name_bytes.decode('utf-8', errors='ignore')
                    
                offset = struct.unpack('<I', entry[64:68])[0]
                file_size = struct.unpack('<I', entry[68:72])[0]
                com_size_entry = struct.unpack('<I', entry[72:76])[0]
                
                # Sanitize path
                name = name.replace('\\', '/')
                out_path = os.path.join(out_dir, name)
                
                # Check for subdirectories in name
                d = os.path.dirname(out_path)
                if not os.path.exists(d):
                    os.makedirs(d)
                
                f.seek(offset)
                raw = f.read(com_size_entry)
                
                if com_size_entry != file_size:
                    # Decompress
                    try:
                        if mode == 4:
                            data = zlib.decompress(raw)
                        elif mode == 7 or mode == 0: # Some modes use zstd
                            if HAS_ZSTD:
                                dctx = zstd.ZstdDecompressor()
                                data = dctx.decompress(raw, max_output_size=file_size)
                            else:
                                # Fallback to CLI
                                p = subprocess.Popen(['zstd', '-d'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                                data, err = p.communicate(input=raw)
                                if p.returncode != 0:
                                    print(f"Zstd error on {name}: {err}")
                                    data = raw # Fallback
                        else:
                            print(f"Unknown mode {mode} for {name}")
                            data = raw
                    except Exception as e:
                        print(f"Decompression failed for {name}: {e}")
                        data = raw
                else:
                    data = raw
                
                with open(out_path, 'wb') as out_f:
                    out_f.write(data)
                print(f"Extracted {name}")

    def pack(self, in_dir, pac_path, use_zstd=False):
        files = []
        # Collect files
        for root, dirs, filenames in os.walk(in_dir):
            for filename in filenames:
                path = os.path.join(root, filename)
                rel_path = os.path.relpath(path, in_dir)
                # Convert to Windows style backslashes for packing? Original uses backslashes in parsing C code (implicit).
                # But widely supported use forward slashes or as read. C code: MultiByteToWideChar with 932 works for both if not path separator driven.
                # Actually, standard is shift-jis bytes.
                # Let's ensure relative path.
                files.append((rel_path, path))
        
        files.sort(key=lambda x: x[0]) # Deterministic order
        
        # Prepare PAC
        # Mode 4 (Zlib) is safer for packing unless requested
        self.mode = 7 if use_zstd else 4
        magic = b'PAC\x7F' if self.mode == 7 else b'PAC\0'
        
        with open(pac_path, 'wb') as f:
            # Header
            f.write(magic)
            f.write(struct.pack('<I', len(files)))
            f.write(struct.pack('<I', self.mode))
            
            index_entries = []
            
            for rel_path, full_path in files:
                with open(full_path, 'rb') as in_f:
                    data = in_f.read()
                
                file_size = len(data)
                offset = f.tell()
                
                # Check if should compress
                # Original C code: checks "fnt" or "png" extension to skip compression?
                # "if (wcscmp(bname, L"fnt") == 0 || wcscmp(bname, L"png") == 0)"
                ext = os.path.splitext(rel_path)[1].lower()
                should_compress = ext not in ['.fnt', '.png']
                
                com_data = data
                if should_compress:
                    if self.mode == 4:
                        com_data = zlib.compress(data)
                    elif self.mode == 7:
                        if HAS_ZSTD:
                            cctx = zstd.ZstdCompressor()
                            com_data = cctx.compress(data)
                        else:
                            # Fallback CLI
                            p = subprocess.Popen(['zstd', '-z'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                            com_data, err = p.communicate(input=data)
                
                # Check if compression actually helped
                if len(com_data) >= len(data):
                    com_data = data
                    
                f.write(com_data)
                com_size = len(com_data)
                
                # Create Index Entry
                # Name 64 bytes Shift-JIS
                name_encoded = rel_path.replace('/', '\\').encode('shift_jis', errors='ignore')
                if len(name_encoded) > 64:
                    name_encoded = name_encoded[:64] # Truncate?
                name_field = name_encoded.ljust(64, b'\0')
                
                entry = bytearray()
                entry.extend(name_field)
                entry.extend(struct.pack('<I', offset))
                entry.extend(struct.pack('<I', file_size))
                entry.extend(struct.pack('<I', com_size))
                index_entries.append(entry)
                
                print(f"Packed {rel_path}")

            # Pack Index
            raw_index = b"".join(index_entries)
            compressed_index = huffman_compress(raw_index)
            
            # Bitwise NOT
            final_index = bytearray(compressed_index)
            for i in range(len(final_index)):
                final_index[i] = (~final_index[i]) & 0xFF
            
            f.write(final_index)
            f.write(struct.pack('<I', len(final_index)))

import argparse

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='NeXAS PAC Tool')
    subparsers = parser.add_subparsers(dest='command', required=True)
    
    parser_extract = subparsers.add_parser('extract', help='Extract PAC file')
    parser_extract.add_argument('pac_file', help='Path to .pac file')
    parser_extract.add_argument('out_dir', help='Output directory')
    
    parser_pack = subparsers.add_parser('pack', help='Pack directory to PAC file')
    parser_pack.add_argument('in_dir', help='Input directory')
    parser_pack.add_argument('pac_file', help='Output .pac file')
    parser_pack.add_argument('--zstd', action='store_true', help='Use Zstd (Mode 7) instead of Zlib (Mode 4)')
    
    args = parser.parse_args()
    
    tool = PacFile()
    if args.command == 'extract':
        tool.extract(args.pac_file, args.out_dir)
    elif args.command == 'pack':
        tool.pack(args.in_dir, args.pac_file, use_zstd=args.zstd)
