"""Read and write Dota Underlords .vdacdefs_c data files (Source 2 resource, KV3 binary v1, LZ4).

Command line:
  python -I kv3.py decode <file.vdacdefs_c> <out.json>
  python -I kv3.py encode <in.json> <template.vdacdefs_c> <out.vdacdefs_c>
      The template is the original game file; its header and REDI block are kept
      and only the DATA block is replaced.
  python -I kv3.py decode-all <scripts dir> <json dir>
  python -I kv3.py encode-all <json dir> <template scripts dir> <out dir>

JSON conventions: whole numbers are ints, numbers written with a decimal point
(1.0, 0.5) are doubles. Keep that distinction when editing (cost 3, not 3.0).
"""
import json, struct, sys

MAGIC = b'\x013VK'
TRAILER = b'\x00\xdd\xee\xff'

# KV3 type codes
T_NULL, T_INT64, T_DOUBLE, T_STRING = 1, 3, 5, 6
T_ARRAY, T_OBJECT, T_TYPED_ARRAY, T_INT32 = 8, 9, 10, 11
T_TRUE, T_FALSE, T_INT64_ZERO, T_INT64_ONE, T_DOUBLE_ZERO, T_DOUBLE_ONE = 13, 14, 15, 16, 17, 18
INT_TYPES = {T_INT64_ZERO, T_INT64_ONE, T_INT32, T_INT64}
DOUBLE_TYPES = {T_DOUBLE_ZERO, T_DOUBLE_ONE, T_DOUBLE}


# ---------------------------------------------------------------- LZ4 block
def lz4_decompress(src):
    out = bytearray(); i = 0; n = len(src)
    while i < n:
        t = src[i]; i += 1; l = t >> 4
        if l == 15:
            while True:
                b = src[i]; i += 1; l += b
                if b != 255: break
        out += src[i:i + l]; i += l
        if i >= n: break
        off = src[i] | src[i + 1] << 8; i += 2
        m = t & 15
        if m == 15:
            while True:
                b = src[i]; i += 1; m += b
                if b != 255: break
        m += 4
        start = len(out) - off
        if off >= m:
            out += out[start:start + m]
        else:
            for k in range(m): out.append(out[start + k])
    return bytes(out)


def lz4_compress(src):
    """Greedy LZ4 block compressor (valid LZ4 block format)."""
    n = len(src); out = bytearray(); table = {}
    anchor = 0; i = 0
    MFLIMIT = 12; LAST_LITERALS = 5

    def put_len(x):
        while x >= 255:
            out.append(255); x -= 255
        out.append(x)

    while i + MFLIMIT < n:
        key = src[i:i + 4]
        cand = table.get(key); table[key] = i
        if cand is None or i - cand > 0xFFFF:
            i += 1; continue
        m = 4
        while i + m < n - LAST_LITERALS and src[cand + m] == src[i + m]:
            m += 1
        lit = i - anchor
        tok_l = min(lit, 15); tok_m = min(m - 4, 15)
        out.append(tok_l << 4 | tok_m)
        if lit >= 15: put_len(lit - 15)
        out += src[anchor:i]
        out += struct.pack('<H', i - cand)
        if m - 4 >= 15: put_len(m - 4 - 15)
        for k in range(i + 1, min(i + m, n - 4)):
            table[src[k:k + 4]] = k
        i += m; anchor = i
    lit = n - anchor
    out.append(min(lit, 15) << 4)
    if lit >= 15: put_len(lit - 15)
    out += src[anchor:]
    return bytes(out)


# ---------------------------------------------------------------- container
def _data_block(d):
    for k in range(struct.unpack_from('<I', d, 12)[0]):
        o = 16 + k * 12
        if d[o:o + 4] == b'DATA':
            rel, size = struct.unpack_from('<II', d, o + 4)
            return o, o + 4 + rel, size
    raise ValueError('no DATA block')


def read_buffer(path):
    """Returns (raw KV3 buffer, header info)."""
    d = open(path, 'rb').read()
    _, base, size = _data_block(d)
    if d[base:base + 4] != MAGIC:
        raise ValueError('unsupported KV3 magic %r' % d[base:base + 4])
    guid = d[base + 4:base + 20]
    comp, nB, nI, nE, usz = struct.unpack_from('<5I', d, base + 20)
    raw = d[base + 40:base + size]
    b = lz4_decompress(raw) if comp == 1 else raw
    if len(b) != usz: raise ValueError('size mismatch')
    return b, dict(guid=guid, nB=nB, nI=nI, nE=nE)


# ---------------------------------------------------------------- decode
def decode_buffer(b, nB, nI, nE):
    byts = b[:nB]; p = (nB + 3) & ~3
    ints = struct.unpack_from('<%di' % nI, b, p); p += nI * 4; p = (p + 7) & ~7
    eight = b[p:p + nE * 8]; p += nE * 8
    strs = []
    for _ in range(ints[0]):
        e = b.index(b'\0', p); strs.append(b[p:e].decode('utf-8')); p = e + 1
    types = b[p:]
    st = {'i': 1, 'e': 0, 't': 0, 'b': 0}

    def ri():
        v = ints[st['i']]; st['i'] += 1; return v

    def r8(f):
        v = struct.unpack_from(f, eight, st['e'] * 8)[0]; st['e'] += 1; return v

    def rt():
        t = types[st['t']]; st['t'] += 1
        if t & 0x80:
            raise ValueError('type flags not supported')
        return t

    def val(t):
        if t == T_NULL: return None
        if t == 2: v = byts[st['b']]; st['b'] += 1; return bool(v)
        if t == T_INT64: return r8('<q')
        if t == 4: return r8('<Q')
        if t == T_DOUBLE: return r8('<d')
        if t == T_STRING:
            i = ri(); return strs[i] if i >= 0 else ''
        if t == T_ARRAY: return [val(rt()) for _ in range(ri())]
        if t == T_OBJECT:
            o = {}
            for _ in range(ri()):
                k = strs[ri()]; o[k] = val(rt())
            return o
        if t == T_TYPED_ARRAY:
            n = ri(); s = rt(); return [val(s) for _ in range(n)]
        if t in (T_INT32, 12): return ri()
        if t == T_TRUE: return True
        if t == T_FALSE: return False
        if t == T_INT64_ZERO: return 0
        if t == T_INT64_ONE: return 1
        if t == T_DOUBLE_ZERO: return 0.0
        if t == T_DOUBLE_ONE: return 1.0
        raise ValueError('unknown KV3 type %d' % t)

    root = val(rt())
    if types[st['t']:] != TRAILER: raise ValueError('bad trailer')
    return root


def load(path):
    b, h = read_buffer(path)
    return decode_buffer(b, h['nB'], h['nI'], h['nE'])


# ---------------------------------------------------------------- encode
def _ctype(v):
    if v is None: return T_NULL
    if v is True: return T_TRUE
    if v is False: return T_FALSE
    if isinstance(v, int):
        if v == 0: return T_INT64_ZERO
        if v == 1: return T_INT64_ONE
        return T_INT32 if -2**31 <= v < 2**31 else T_INT64
    if isinstance(v, float):
        if v == 0.0: return T_DOUBLE_ZERO
        if v == 1.0: return T_DOUBLE_ONE
        return T_DOUBLE
    if isinstance(v, str): return T_STRING
    if isinstance(v, dict): return T_OBJECT
    if isinstance(v, list): return _array_kind(v)[0]
    raise TypeError('cannot encode %r' % (v,))


def _array_kind(lst):
    """(T_TYPED_ARRAY, subtype) or (T_ARRAY, None)."""
    if not lst: return T_ARRAY, None
    ts = {_ctype(x) for x in lst}
    if len(ts) == 1: return T_TYPED_ARRAY, ts.pop()
    if ts <= INT_TYPES: return T_TYPED_ARRAY, T_INT64
    if ts <= DOUBLE_TYPES: return T_TYPED_ARRAY, T_DOUBLE
    return T_ARRAY, None


def encode_buffer(root):
    ints = [0]; eight = bytearray(); types = bytearray()
    strs = []; sidx = {}

    def s_index(s):
        if s not in sidx:
            sidx[s] = len(strs); strs.append(s)
        return sidx[s]

    def put(v, t):
        """Write value v as type t (type byte already written by caller)."""
        if t in (T_NULL, T_TRUE, T_FALSE, T_INT64_ZERO, T_INT64_ONE, T_DOUBLE_ZERO, T_DOUBLE_ONE):
            return
        if t == T_INT32: ints.append(int(v)); return
        if t == T_INT64: eight.extend(struct.pack('<q', int(v))); return
        if t == T_DOUBLE: eight.extend(struct.pack('<d', float(v))); return
        if t == T_STRING: ints.append(s_index(v) if v != '' else -1); return
        if t == T_OBJECT:
            ints.append(len(v))
            for k, x in v.items():
                ints.append(s_index(k)); item(x)
            return
        if t == T_ARRAY:
            ints.append(len(v))
            for x in v: item(x)
            return
        if t == T_TYPED_ARRAY:
            _, sub = _array_kind(v)
            ints.append(len(v)); types.append(sub)
            for x in v: put(x, sub)
            return
        raise ValueError(t)

    def item(v):
        t = _ctype(v); types.append(t); put(v, t)

    item(root)
    ints[0] = len(strs)
    nI = len(ints); nE = len(eight) // 8
    buf = bytearray(struct.pack('<%di' % nI, *ints))
    while len(buf) % 8: buf.append(0)
    buf += eight
    for s in strs: buf += s.encode('utf-8') + b'\0'
    buf += types + TRAILER
    return bytes(buf), dict(nB=0, nI=nI, nE=nE)


def save(root, template_path, out_path):
    d = open(template_path, 'rb').read()
    entry, base, size = _data_block(d)
    if base + size != len(d): raise ValueError('DATA is not the last block')
    old_guid = d[base + 4:base + 20]
    buf, h = encode_buffer(root)
    data = MAGIC + old_guid + struct.pack('<5I', 1, 0, h['nI'], h['nE'], len(buf)) + lz4_compress(buf)
    out = bytearray(d[:base]) + data
    struct.pack_into('<I', out, 0, len(out))
    struct.pack_into('<I', out, entry + 8, len(data))
    open(out_path, 'wb').write(out)


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'decode':
        json.dump(load(sys.argv[2]), open(sys.argv[3], 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    elif cmd == 'encode':
        save(json.load(open(sys.argv[2], encoding='utf-8')), sys.argv[3], sys.argv[4])
    elif cmd == 'decode-all':
        import glob, os
        os.makedirs(sys.argv[3], exist_ok=True)
        for f in sorted(glob.glob(os.path.join(sys.argv[2], '*.vdacdefs_c'))):
            name = os.path.basename(f)[:-len('.vdacdefs_c')]
            json.dump(load(f), open(os.path.join(sys.argv[3], name + '.json'), 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
            print('decoded', name)
    elif cmd == 'encode-all':
        import glob, os
        os.makedirs(sys.argv[4], exist_ok=True)
        for j in sorted(glob.glob(os.path.join(sys.argv[2], '*.json'))):
            name = os.path.basename(j)[:-len('.json')]
            tpl = os.path.join(sys.argv[3], name + '.vdacdefs_c')
            if not os.path.exists(tpl): print('skipped', name, '(no template)'); continue
            save(json.load(open(j, encoding='utf-8')), tpl, os.path.join(sys.argv[4], name + '.vdacdefs_c'))
            print('encoded', name)
    else:
        print(__doc__)
