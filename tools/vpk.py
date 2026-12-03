"""Minimal Valve VPK (v1/v2) reader for Source 2 pak01 archives, and a writer for small
single-file VPKs (all data inside the _dir file).

  python -I vpk.py list <pak01_dir.vpk> [regex]
  python -I vpk.py extract <pak01_dir.vpk> <out dir> <regex>
  python -I vpk.py pack <folder> <out pak01_dir.vpk>

Archives (pak01_NNN.vpk) are looked up next to the _dir file.
"""
import os, re, struct, sys, zlib


def read_dir(path):
    """Returns {full_path: (crc, preload bytes, archive_index, offset, length)}."""
    d = open(path, 'rb').read()
    sig, ver, tree = struct.unpack_from('<III', d, 0)
    if sig != 0x55AA1234: raise ValueError('not a VPK')
    p = 28 if ver == 2 else 12
    start = p
    entries = {}

    def rs():
        nonlocal p
        e = d.index(b'\0', p); s = d[p:e].decode('utf-8', 'replace'); p = e + 1; return s

    while True:
        ext = rs()
        if not ext: break
        while True:
            folder = rs()
            if not folder: break
            while True:
                name = rs()
                if not name: break
                crc, pre, arc, off, ln, term = struct.unpack_from('<IHHIIH', d, p); p += 18
                preload = d[p:p + pre]; p += pre
                folder_s = '' if folder == ' ' else folder + '/'
                ext_s = '' if ext == ' ' else '.' + ext
                entries[folder_s + name + ext_s] = (crc, preload, arc, off, ln)
    entries['__data_offset__'] = start + tree
    return entries


def extract(dir_path, out_dir, pattern):
    ents = read_dir(dir_path)
    data_off = ents.pop('__data_offset__')
    base = dir_path[:-len('_dir.vpk')]
    rx = re.compile(pattern)
    done, missing_arcs = [], set()
    handles = {}
    for name, (crc, pre, arc, off, ln) in sorted(ents.items()):
        if not rx.search(name): continue
        body = b''
        if ln:
            if arc == 0x7FFF:
                f = open(dir_path, 'rb'); f.seek(data_off + off); body = f.read(ln); f.close()
            else:
                ap = '%s_%03d.vpk' % (base, arc)
                if not os.path.exists(ap):
                    missing_arcs.add(arc); continue
                f = handles.get(ap) or handles.setdefault(ap, open(ap, 'rb'))
                f.seek(off); body = f.read(ln)
        data = pre + body
        if zlib.crc32(data) & 0xFFFFFFFF != crc:
            raise ValueError('CRC mismatch for ' + name)
        out = os.path.join(out_dir, *name.split('/'))
        os.makedirs(os.path.dirname(out), exist_ok=True)
        open(out, 'wb').write(data)
        done.append(name)
    for f in handles.values(): f.close()
    return done, sorted(missing_arcs)


def write_dir(files, out_path, version=1):
    """files: {relative path with / : bytes}. Writes a VPK _dir file with every file's data
    inside it (archive index 0x7FFF). Version 1 (default) has no checksum sections; version 2
    is written with empty MD5/signature sections."""
    tree = {}
    for name, data in files.items():
        folder, base = (name.rsplit('/', 1) if '/' in name else (' ', name))
        stem, ext = (base.rsplit('.', 1) if '.' in base else (base, ' '))
        tree.setdefault(ext, {}).setdefault(folder, []).append((stem, data))
    t, body = bytearray(), bytearray()
    for ext in sorted(tree):
        t += ext.encode() + b'\0'
        for folder in sorted(tree[ext]):
            t += folder.encode() + b'\0'
            for stem, data in sorted(tree[ext][folder]):
                t += stem.encode() + b'\0'
                t += struct.pack('<IHHIIH', zlib.crc32(data) & 0xFFFFFFFF, 0, 0x7FFF, len(body), len(data), 0xFFFF)
                body += data
            t += b'\0'
        t += b'\0'
    t += b'\0'
    if version == 1:
        header = struct.pack('<III', 0x55AA1234, 1, len(t))
    else:
        header = struct.pack('<IIIIIII', 0x55AA1234, 2, len(t), len(body), 0, 0, 0)
    with open(out_path, 'wb') as f:
        f.write(header + bytes(t) + bytes(body))


def pack(folder, out_path):
    files = {}
    for root, _, names in os.walk(folder):
        for n in names:
            full = os.path.join(root, n)
            rel = os.path.relpath(full, folder).replace(os.sep, '/')
            files[rel] = open(full, 'rb').read()
    write_dir(files, out_path)
    return sorted(files)


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'list':
        ents = read_dir(sys.argv[2]); ents.pop('__data_offset__')
        rx = re.compile(sys.argv[3] if len(sys.argv) > 3 else '.')
        for n, (crc, pre, arc, off, ln) in sorted(ents.items()):
            if rx.search(n): print(f'{arc:5} {len(pre) + ln:10} {n}')
    elif cmd == 'extract':
        done, miss = extract(sys.argv[2], sys.argv[3], sys.argv[4])
        print(f'extracted {len(done)} files' + (f'; missing archives: {miss}' if miss else ''))
    elif cmd == 'pack':
        names = pack(sys.argv[2], sys.argv[3])
        print(f'packed {len(names)} files into {sys.argv[3]}')
    else:
        print(__doc__)
