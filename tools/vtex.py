"""Decode Source 2 textures (.vtex_c) to PNG. Standard library only.

  python -I vtex.py info <file.vtex_c>...
  python -I vtex.py png  <file.vtex_c> <out.png>

Handles the formats Underlords uses for its 2D art (panorama images): BGRA8888 (28),
RGBA8888 (4), DXT1 (1), DXT5 (2), and PNG_RGBA8888 / PNG_DXT5 (16 / 18, which hold a PNG file).
Mip data may be LZ4-compressed (extra data block 4). Only the largest mip of the first face is read.
"""
import os, struct, sys, zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kv3 import lz4_decompress

FMT = {1: 'DXT1', 2: 'DXT5', 4: 'RGBA8888', 16: 'PNG_RGBA8888', 18: 'PNG_DXT5', 28: 'BGRA8888'}
EXTRA_FILL_POW2, EXTRA_COMPRESSED_MIPS = 3, 4


def _blocks(d):
    _size, _hv, _ver, boff, bcount = struct.unpack_from('<IHHII', d, 0)
    p, out = 8 + boff, {}
    for _ in range(bcount):
        tag = d[p:p + 4].decode('latin1')
        off, sz = struct.unpack_from('<II', d, p + 4)
        out[tag] = (p + 4 + off, sz)
        p += 12
    return out


def info(d):
    o, sz = _blocks(d)['DATA']
    ver, flags = struct.unpack_from('<HH', d, o)
    w, h, depth, fmt, mips = struct.unpack_from('<HHHBB', d, o + 20)
    ex_off, ex_n = struct.unpack_from('<II', d, o + 32)
    extra, extra_pos = {}, {}
    p = o + 32 + ex_off
    for _ in range(ex_n):
        typ, off, esz = struct.unpack_from('<III', d, p)
        extra[typ] = d[p + 4 + off:p + 4 + off + esz]
        extra_pos[typ] = p + 4 + off
        p += 12
    t = {'width': w, 'height': h, 'depth': depth, 'format': fmt, 'mips': mips, 'flags': flags,
         'extra': extra, 'data_start': o + sz, 'compressed_mips': None}
    if EXTRA_COMPRESSED_MIPS in extra_pos:
        # u32 compressed?, u32 offset to the sizes (from its own field), u32 count, then i32 sizes per mip
        q = extra_pos[EXTRA_COMPRESSED_MIPS]
        is_comp, rel, n = struct.unpack_from('<III', d, q)
        if is_comp == 1:
            t['compressed_mips'] = struct.unpack_from('<%di' % n, d, q + 4 + rel)
    return t


def _mip_bytes(fmt, w, h):
    if fmt == 1:
        return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * 8
    if fmt == 2:
        return max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * 16
    if fmt in (4, 28):
        return w * h * 4
    return None


def _largest_mip(d, t):
    """Bytes of mip 0. Mips are stored smallest first, so mip 0 is the last one."""
    data = d[t['data_start']:]
    fmt, mips = t['format'], t['mips']
    sizes = t['compressed_mips']
    if sizes:
        skip = sum(sizes[1:])
        raw = data[skip:skip + sizes[0]]
        want = _mip_bytes(fmt, t['width'], t['height'])
        if want is None or len(raw) != want:
            raw = lz4_decompress(raw)
        return raw
    want = _mip_bytes(fmt, t['width'], t['height'])
    if want is None:
        return data
    skip = sum(_mip_bytes(fmt, max(1, t['width'] >> i), max(1, t['height'] >> i)) for i in range(1, mips))
    return data[skip:skip + want]


def _c565(c):
    return ((c >> 11) & 31) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31


def _dxt(raw, w, h, alpha):
    out = bytearray(w * h * 4)
    bw, bh = (w + 3) // 4, (h + 3) // 4
    step = 16 if alpha else 8
    p = 0
    for by in range(bh):
        for bx in range(bw):
            if alpha:
                a0, a1 = raw[p], raw[p + 1]
                abits = int.from_bytes(raw[p + 2:p + 8], 'little')
                if a0 > a1:
                    av = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
                else:
                    av = [a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] + [0, 255]
                cp = p + 8
            else:
                cp = p
            c0, c1, bits = struct.unpack_from('<HHI', raw, cp)
            r0, g0, b0 = _c565(c0); r1, g1, b1 = _c565(c1)
            if c0 > c1 or alpha:
                cols = [(r0, g0, b0, 255), (r1, g1, b1, 255),
                        ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3, 255),
                        ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3, 255)]
            else:
                cols = [(r0, g0, b0, 255), (r1, g1, b1, 255),
                        ((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2, 255), (0, 0, 0, 0)]
            for py in range(4):
                y = by * 4 + py
                if y >= h:
                    break
                row = y * w
                for px in range(4):
                    x = bx * 4 + px
                    if x >= w:
                        continue
                    i = py * 4 + px
                    r, g, b, a = cols[(bits >> (2 * i)) & 3]
                    if alpha:
                        a = av[(abits >> (3 * i)) & 7]
                    q = (row + x) * 4
                    out[q:q + 4] = bytes((r, g, b, a))
            p += step
    return bytes(out)


def _ycocg(rgba):
    """Scaled YCoCg in DXT5 (R=Co, G=Cg, B=scale, A=Y) back to RGB; the image has no alpha."""
    out = bytearray(len(rgba))
    clamp = lambda v: 0 if v < 0 else 255 if v > 255 else int(v + 0.5)
    for q in range(0, len(rgba), 4):
        co_, cg_, sc, y = rgba[q], rgba[q + 1], rgba[q + 2], rgba[q + 3]
        s = (sc >> 3) + 1
        co, cg = (co_ - 128) / s, (cg_ - 128) / s
        out[q] = clamp(y + co - cg); out[q + 1] = clamp(y + cg); out[q + 2] = clamp(y - co - cg); out[q + 3] = 255
    return bytes(out)


def _png(w, h, rgba):
    rows = b''.join(b'\x00' + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))

    def chunk(tag, body):
        return struct.pack('>I', len(body)) + tag + body + struct.pack('>I', zlib.crc32(tag + body) & 0xFFFFFFFF)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows, 9)) + chunk(b'IEND', b''))


def _halve(w, h, rgba):
    """2x2 box filter (alpha-weighted colour)."""
    nw, nh = max(1, w // 2), max(1, h // 2)
    out = bytearray(nw * nh * 4)
    for y in range(nh):
        for x in range(nw):
            acc = [0, 0, 0, 0]
            for dy in (0, 1):
                for dx in (0, 1):
                    q = ((min(2 * y + dy, h - 1)) * w + min(2 * x + dx, w - 1)) * 4
                    a = rgba[q + 3]
                    acc[0] += rgba[q] * a; acc[1] += rgba[q + 1] * a; acc[2] += rgba[q + 2] * a; acc[3] += a
            o = (y * nw + x) * 4
            if acc[3]:
                out[o:o + 4] = bytes((acc[0] // acc[3], acc[1] // acc[3], acc[2] // acc[3], acc[3] // 4))
    return nw, nh, bytes(out)


def to_png(d, max_side=None):
    """PNG bytes for a .vtex_c file's contents. max_side halves the image until it fits
    (not for textures that already hold a PNG file)."""
    t = info(d)
    fmt, w, h = t['format'], t['width'], t['height']
    raw = _largest_mip(d, t)
    if fmt in (16, 18):
        i = raw.find(b'\x89PNG')
        if i < 0:
            raise ValueError('no PNG inside a PNG-format texture')
        return raw[i:]
    if fmt == 28:
        rgba = bytearray(raw[:w * h * 4]); rgba[0::4], rgba[2::4] = raw[2::4][:w * h], raw[0::4][:w * h]
        rgba = bytes(rgba)
    elif fmt == 4:
        rgba = bytes(raw[:w * h * 4])
    elif fmt in (1, 2):
        rgba = _dxt(raw, w, h, fmt == 2)
        if fmt == 2 and b'Image YCoCg Conversion' in d:
            rgba = _ycocg(rgba)
    else:
        raise ValueError('texture format %s not supported' % fmt)
    fill = t['extra'].get(EXTRA_FILL_POW2)
    if fill and len(fill) >= 6:
        _u, aw, ah = struct.unpack_from('<HHH', fill, 0)
        if 0 < aw <= w and 0 < ah <= h and (aw, ah) != (w, h):
            rgba = b''.join(rgba[y * w * 4:y * w * 4 + aw * 4] for y in range(ah))
            w, h = aw, ah
    while max_side and max(w, h) > max_side:
        w, h, rgba = _halve(w, h, rgba)
    return _png(w, h, rgba)


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == 'info':
        for f in a[1:]:
            t = info(open(f, 'rb').read())
            print(f, t['width'], t['height'], FMT.get(t['format'], t['format']), 'mips', t['mips'],
                  'flags', t['flags'], {k: v.hex() for k, v in t['extra'].items()})
    elif len(a) == 3 and a[0] == 'png':
        open(a[2], 'wb').write(to_png(open(a[1], 'rb').read()))
    else:
        print(__doc__)
