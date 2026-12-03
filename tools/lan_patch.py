"""LAN host patch for the final game (buildid 12606359): server.dll and client.dll on the HOST only.
Joining players need no changes.

server.dll:
  1. Local match start (CDACGameRules::StartNewGameForListenServer): the first N bot seats are
     created as human seats instead of bots (N = "seats", stored in the patch). Seat k gets name
     table entry k: the friend's Steam account ID (the game then matches them when they connect,
     as with a Valve lobby) and name. Account 0 = an open seat.
  2. The host's own seat gets the host's name (name table entry 0).
  3. Network accept (DAC network server, AddConnection), fallback: a connecting player whose Steam
     account matches no seat takes the first open seat (account 0) and gets the name the table
     gives for their account. Unpatched, they only watch.
  4. Handoff (CLocalGame::SendHandoffAndFullStateToPlayer): the "offline game" flag is sent only
     to the host's own player (account 123456, the offline stand-in). With the flag a client
     thinks it is account 123456; without it a friend uses their real account = their seat's.
  Seat names go into CDACPlayerState::m_strPersonaName (+0x350) with the game's own
  CUtlString::Set; the server copies it into each seat's public state (persona_name), which every
  client shows.
client.dll:
  5. The seat-name function (dac_player_slot_persona) shows "Local Player" for every human in an
     offline game; patched, the host's client shows the seats' names like an online client.

The new code and data live in an added section ".lan" at the end of server.dll. Its Authenticode
signature (already invalid once patched) is dropped. The originals are backed up first and put
back by `restore`.

usage:
  lan_patch.py status  [--dll PATH]
  lan_patch.py apply   [--dll PATH] [--seats N] [--host-name NAME] [--name ACCOUNT=NAME ...]
  lan_patch.py seats N [--dll PATH]
  lan_patch.py names   [--dll PATH] [--host-name NAME] [--name ACCOUNT=NAME ...]
  lan_patch.py restore [--dll PATH]
  lan_patch.py verify  [--dll PATH]      disassemble the patch (needs capstone)

--dll is server.dll (default: <game>/game/dac/bin/win64/server.dll, game from ue_paths); client.dll
is taken from the same folder. Backups: <originals>/original_bin/{server,client}.dll.
"""
import argparse, hashlib, os, shutil, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ue_paths

FINAL_SERVER_DLL = '49903210439fab3cca1c10b2d14ccee090157778e8b2fa01d41899a8b35738e3'
FINAL_CLIENT_DLL = 'c9c3c87c24586711e907f902cfa343a23b6892e1e0a8900d58a75d6787859fd5'

# server.dll RVAs (final build)
RVA_CREATE_PLAYER = 0x1CC160        # CDACGameRules::CreatePlayer(this, slot, index, bHuman, botData)
RVA_HOST_CALL = 0x1CCB94            # call CreatePlayer for the host's human seat
RVA_BOT_CALL = 0x1CCEFF             # call CreatePlayer in the bot loop
RVA_ADD_SLOT_CALL = 0x2AA5E3        # call SetSlotSteamID(net, steamid, slot, 1) in AddConnection
RVA_SET_SLOT_STEAMID = 0x2AE100
RVA_HANDOFF_FLAG = 0x2AAA0B         # movzx eax, byte [rcx+0xb74] in SendHandoffAndFullStateToPlayer
RVA_STRING_SET = 0xBDC7B0           # CUtlString::Set(this, const char*)
RVA_GAMERULES_PTR = 0x12B5FC0       # global CDACGameRules*
HANDOFF_STEAMID = 0x98              # [rbp+0x98] = target CSteamID in the handoff function
OFFLINE_FLAG = 0xB74                # CDACGameRules: started with -dac_offline
OFFLINE_ACCOUNT = 123456            # the offline stand-in account
PLAYERS_COUNT, PLAYERS_ARRAY = 0x3A8, 0x3B0      # CUtlVector<CDACPlayerState*> in CDACGameRules
PLAYER_IS_HUMAN, PLAYER_ACCOUNT, PLAYER_NAME = 0x1E8, 0x2F8, 0x350

# client.dll: in the seat-name function, `je` (not offline -> real names) becomes `jmp`
CL_NAME_JUMP = 0xE6D54
CL_NAME_JUMP_OLD = bytes.fromhex('0f8497000000')
CL_NAME_JUMP_NEW = bytes.fromhex('e99800000090')

# the added section
SEC_NAME = b'.lan\0\0\0\0'
SEC_RVA = 0x1464000                 # = SizeOfImage of the original file
SEC_SIZE = 0x1000
MAGIC = b'ULLAN4\0\0'               # SEC+0 (patch version; an older one is replaced on apply)
SEATS = SEC_RVA + 8                 # dword
NAMES = SEC_RVA + 0x100             # 8 entries x 64 bytes: u32 account, UTF-8 name (max 59 bytes) + NUL
NAME_ENTRY, NAME_COUNT, NAME_MAX = 64, 8, 59
CODE = SEC_RVA + 0x300


# ------------------------------------------------------------------ tiny assembler
class Asm:
    """Bytes with labels: jcc8/jmp8 to labels, rel32 calls/jumps and rip-relative operands to RVAs."""
    def __init__(self, at):
        self.at, self.b, self.labels, self.fix = at, bytearray(), {}, []

    def raw(self, h):
        self.b += bytes.fromhex(h) if isinstance(h, str) else h
        return self

    def label(self, n):
        self.labels[n] = len(self.b)
        return self

    def j8(self, opcode, label):          # 74 je, 75 jne, 73 jae, 77 ja, eb jmp
        self.b += bytes([opcode, 0])
        self.fix.append((len(self.b) - 1, label))
        return self

    def j32(self, opcode_hex, label):     # 0f85 jne / 0f84 je / 0f83 jae / e9 jmp, to a label
        self.raw(opcode_hex)
        self.b += b'\0\0\0\0'
        self.fix.append((len(self.b) - 4, label, 4))
        return self

    def rel32(self, opcode_hex, target):  # e8 call / e9 jmp
        self.raw(opcode_hex)
        self.b += struct.pack('<i', target - (self.at + len(self.b) + 4))
        return self

    def rip(self, prefix_hex, target, tail_hex=''):   # instruction with [rip+disp32] (+ immediate tail)
        self.raw(prefix_hex)
        tail = bytes.fromhex(tail_hex)
        self.b += struct.pack('<i', target - (self.at + len(self.b) + 4 + len(tail)))
        self.b += tail
        return self

    def done(self):
        for f in self.fix:
            pos, lab = f[0], f[1]
            if len(f) == 3:
                struct.pack_into('<i', self.b, pos, self.labels[lab] - (pos + 4))
                continue
            d = self.labels[lab] - (pos + 1)
            assert -128 <= d <= 127, lab
            self.b[pos] = d & 0xFF
        return bytes(self.b)


def cave_a(at):
    """Bot-seat CreatePlayer wrapper: index k <= seats -> human seat for name table entry k
    (its account, so the game matches the friend when they connect, and its name); account 0 = open."""
    a = Asm(at)
    a.raw('53').raw('56').raw('4883ec28')                              # push rbx; push rsi; sub rsp,28
    a.raw('488b442460').raw('31db').raw('4489c6')                      # mov rax,[rsp+60]; xor ebx,ebx; mov esi,r8d
    a.rip('443b05', SEATS)                                             # cmp r8d,[seats]
    a.j8(0x77, 'bot')                                                  # ja .bot
    a.raw('b301').raw('41b101').raw('31c0')                            # mov bl,1; mov r9b,1; xor eax,eax
    a.label('bot').raw('4889442420')                                   # mov [rsp+20],rax
    a.rel32('e8', RVA_CREATE_PLAYER)
    a.raw('84db').j8(0x74, 'done')                                     # test bl,bl; jz .done
    a.raw('4889c3')                                                    # mov rbx,rax
    a.rip('488d15', NAMES)                                             # lea rdx,[names]
    a.raw('c1e606').raw('4801f2')                                      # shl esi,6; add rdx,rsi   (entry k)
    a.raw('8b0a').raw('898b' + struct.pack('<I', PLAYER_ACCOUNT).hex())   # mov ecx,[rdx]; mov [rbx+acct],ecx
    a.raw('4883c204').raw('803a00').j8(0x74, 'noname')                 # add rdx,4; cmp byte [rdx],0; je .noname
    a.raw('488d8b' + struct.pack('<I', PLAYER_NAME).hex())             # lea rcx,[rbx+name]
    a.rel32('e8', RVA_STRING_SET)
    a.label('noname').raw('4889d8')                                    # mov rax,rbx
    a.label('done').raw('4883c428').raw('5e').raw('5b').raw('c3')
    return a.done()


def cave_d(at):
    """Host-seat CreatePlayer wrapper: name the seat from name table entry 0."""
    a = Asm(at)
    a.raw('53').raw('4883ec30').raw('488b442460').raw('4889442420')    # push rbx; sub; mov rax,[rsp+60]; mov [rsp+20],rax
    a.rel32('e8', RVA_CREATE_PLAYER)
    a.raw('4889c3')                                                    # mov rbx,rax
    a.rip('488d15', NAMES + 4)                                         # lea rdx,[name0]
    a.raw('803a00').j8(0x74, 'skip')                                   # cmp byte [rdx],0; je .skip
    a.raw('488d8b' + struct.pack('<I', PLAYER_NAME).hex())             # lea rcx,[rbx+name]
    a.rel32('e8', RVA_STRING_SET)
    a.label('skip').raw('4889d8').raw('4883c430').raw('5b').raw('c3')  # mov rax,rbx; add rsp,30; pop rbx; ret
    return a.done()


def cave_b(at):
    """Before SetSlotSteamID: no seat found (slot 0) -> claim the first open human seat and name it."""
    a = Asm(at)
    a.raw('4584c0').j32('0f85', 'go')                                  # test r8b,r8b; jnz .go
    a.rip('4c8b15', RVA_GAMERULES_PTR)                                 # mov r10,[gamerules]
    a.raw('4d85d2').j32('0f84', 'go')                                  # test r10,r10; jz .go
    a.raw('496382' + struct.pack('<I', PLAYERS_COUNT).hex())           # movsxd rax,[r10+count]
    a.raw('4d8b92' + struct.pack('<I', PLAYERS_ARRAY).hex())           # mov r10,[r10+array]
    a.raw('4d8d1cc2')                                                  # lea r11,[r10+rax*8]
    a.label('loop').raw('4d39da').j32('0f83', 'go')                    # cmp r10,r11; jae .go
    a.raw('498b02')                                                    # mov rax,[r10]
    a.raw('80b8' + struct.pack('<I', PLAYER_IS_HUMAN).hex() + '00').j8(0x74, 'next')
    a.raw('83b8' + struct.pack('<I', PLAYER_ACCOUNT).hex() + '00').j8(0x75, 'next')
    a.raw('8990' + struct.pack('<I', PLAYER_ACCOUNT).hex())            # mov [rax+acct],edx
    a.raw('440fb600')                                                  # movzx r8d,byte [rax]   (slot)
    # name the seat: look up edx in name entries 1..7
    a.raw('51').raw('52').raw('4150').raw('4151').raw('4883ec28')      # push rcx,rdx,r8,r9; sub rsp,28
    a.raw('4989c3')                                                    # mov r11,rax
    a.rip('4c8d0d', NAMES + NAME_ENTRY)                                # lea r9,[entry1]
    a.rip('4c8d15', NAMES + NAME_ENTRY * NAME_COUNT)                   # lea r10,[end]
    a.label('find').raw('4d39d1').j8(0x73, 'noname')                   # cmp r9,r10; jae .noname
    a.raw('413911').j8(0x74, 'found')                                  # cmp [r9],edx; je .found
    a.raw('4983c1' + '%02x' % NAME_ENTRY).j8(0xEB, 'find')             # add r9,64; jmp .find
    a.label('found').raw('498d5104')                                   # lea rdx,[r9+4]
    a.raw('803a00').j8(0x74, 'noname')                                 # cmp byte [rdx],0; je .noname
    a.raw('498d8b' + struct.pack('<I', PLAYER_NAME).hex())             # lea rcx,[r11+name]
    a.rel32('e8', RVA_STRING_SET)
    a.label('noname').raw('4883c428').raw('4159').raw('4158').raw('5a').raw('59')
    a.j8(0xEB, 'go')
    a.label('next').raw('4983c208').j8(0xEB, 'loop')                   # add r10,8; jmp .loop
    a.label('go').rel32('e9', RVA_SET_SLOT_STEAMID)
    return a.done()


def cave_c(at):
    """eax = offline flag, but only for the host's own player (account 123456)."""
    a = Asm(at)
    a.raw('31c0')
    a.raw('81bd' + struct.pack('<I', HANDOFF_STEAMID).hex() + struct.pack('<I', OFFLINE_ACCOUNT).hex())
    a.j8(0x75, 'ret')
    a.raw('0fb681' + struct.pack('<I', OFFLINE_FLAG).hex())
    a.label('ret').raw('c3')
    return a.done()


def layout():
    caves, at = [], CODE
    for name, fn in (('A', cave_a), ('B', cave_b), ('C', cave_c), ('D', cave_d)):
        code = fn(at)
        caves.append((name, at, code))
        at = (at + len(code) + 15) & ~15
    assert at <= SEC_RVA + SEC_SIZE
    return {n: (rva, code) for n, rva, code in caves}


# ------------------------------------------------------------------ PE helpers
class Pe:
    def __init__(self, path):
        self.path = path
        self.data = bytearray(open(path, 'rb').read())
        d = self.data
        self.pe = struct.unpack_from('<I', d, 0x3c)[0]
        self.nsec_off = self.pe + 6
        optsz = struct.unpack_from('<H', d, self.pe + 20)[0]
        self.opt = self.pe + 24
        self.sec_table = self.opt + optsz

    def sections(self):
        d, out = self.data, []
        n = struct.unpack_from('<H', d, self.nsec_off)[0]
        for i in range(n):
            o = self.sec_table + 40 * i
            vsize, va, rsize, raw = struct.unpack_from('<IIII', d, o + 8)
            out.append(dict(name=bytes(d[o:o + 8]), hdr=o, vsize=vsize, va=va, rsize=rsize, raw=raw))
        return out

    def off(self, rva):
        for s in self.sections():
            if s['va'] <= rva < s['va'] + max(s['vsize'], s['rsize']):
                return s['raw'] + rva - s['va']
        raise ValueError(hex(rva))

    def get(self, rva, n):
        o = self.off(rva)
        return bytes(self.data[o:o + n])

    def put(self, rva, b):
        o = self.off(rva)
        self.data[o:o + len(b)] = b

    def has_lan(self):
        return any(s['name'] == SEC_NAME for s in self.sections())

    def add_section(self):
        d = self.data
        secs = self.sections()
        last = secs[-1]
        end_raw = last['raw'] + last['rsize']
        # drop the Authenticode certificate (it sits after the last section)
        sec_dir = self.opt + 112 + 8 * 4
        cert_off, cert_len = struct.unpack_from('<II', d, sec_dir)
        if cert_off:
            assert cert_off >= end_raw, 'certificate not at the end'
            struct.pack_into('<II', d, sec_dir, 0, 0)
        del d[end_raw:]
        n = len(secs)
        hdr = self.sec_table + 40 * n
        assert bytes(d[hdr:hdr + 40]) == b'\0' * 40, 'no room for a section header'
        size_of_image = struct.unpack_from('<I', d, self.opt + 56)[0]
        assert size_of_image == SEC_RVA, hex(size_of_image)
        d[hdr:hdr + 40] = SEC_NAME + struct.pack('<IIIIIIHHI', SEC_SIZE, SEC_RVA, SEC_SIZE, end_raw, 0, 0, 0, 0, 0x60000020)
        struct.pack_into('<H', d, self.nsec_off, n + 1)
        struct.pack_into('<I', d, self.opt + 56, SEC_RVA + SEC_SIZE)
        d += b'\0' * SEC_SIZE

    def save(self):
        tmp = self.path + '.lan-tmp'
        open(tmp, 'wb').write(self.data)
        os.replace(tmp, self.path)


def sha(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()


def default_dll():
    return os.path.join(ue_paths.get()['game'], 'game', 'dac', 'bin', 'win64', 'server.dll')


def client_of(server):
    return os.path.join(os.path.dirname(server), 'client.dll')


def backup_dir():
    return os.path.join(ue_paths.get()['originals'], 'original_bin')


def backup(path, good):
    bk = os.path.join(backup_dir(), os.path.basename(path))
    if not os.path.exists(bk) or sha(bk) != good:
        os.makedirs(backup_dir(), exist_ok=True)
        shutil.copy2(path, bk)


# ------------------------------------------------------------------ name table
def encode_name(s):
    b = (s or '').strip().encode('utf-8')[:NAME_MAX]
    while b:
        try:
            b.decode('utf-8'); break
        except UnicodeDecodeError:
            b = b[:-1]
    return b


def write_names(p, host_name, names):
    """names: list of (account, name) for friends, up to 7."""
    table = bytearray(NAME_ENTRY * NAME_COUNT)
    entries = [(0, host_name)] + list(names)[:NAME_COUNT - 1]
    for i, (acct, name) in enumerate(entries):
        e = encode_name(name)
        struct.pack_into('<I', table, i * NAME_ENTRY, acct & 0xFFFFFFFF)
        table[i * NAME_ENTRY + 4:i * NAME_ENTRY + 4 + len(e)] = e
    p.put(NAMES, bytes(table))


def read_names(p):
    out = []
    for i in range(NAME_COUNT):
        e = p.get(NAMES + i * NAME_ENTRY, NAME_ENTRY)
        acct = struct.unpack_from('<I', e)[0]
        name = e[4:].split(b'\0')[0].decode('utf-8', 'replace')
        if i == 0 or acct:
            out.append((acct, name))
    return out


def parse_names(items):
    res = []
    for it in items or []:
        acct, _, name = it.partition('=')
        res.append((int(acct), name))
    return res


# ------------------------------------------------------------------ commands
def apply(path, seats, host_name, names):
    if not os.path.exists(path):
        sys.exit('not found: ' + path)
    cpath = client_of(path)
    p = Pe(path)
    if p.has_lan() and p.get(SEC_RVA, 8) == MAGIC:
        set_values(path, seats, host_name, names)
        return
    if p.has_lan():                          # an older version of this patch: start from the originals
        restore(path)
        p = Pe(path)
    if p.get(0xC4B0F8, 4) == b'ULLA':        # an older version of this patch (code in .text): start from the original
        restore(path)
        p = Pe(path)
    h = sha(path)
    if h != FINAL_SERVER_DLL:
        sys.exit('server.dll is not the final game\'s (sha256 %s); LAN needs the final build (era F).' % h)
    ch = sha(cpath)
    if ch != FINAL_CLIENT_DLL:
        sys.exit('client.dll is not the final game\'s (sha256 %s); LAN needs the final build (era F).' % ch)
    exp = {RVA_BOT_CALL: b'\xe8' + struct.pack('<i', RVA_CREATE_PLAYER - RVA_BOT_CALL - 5),
           RVA_HOST_CALL: b'\xe8' + struct.pack('<i', RVA_CREATE_PLAYER - RVA_HOST_CALL - 5),
           RVA_ADD_SLOT_CALL: b'\xe8' + struct.pack('<i', RVA_SET_SLOT_STEAMID - RVA_ADD_SLOT_CALL - 5),
           RVA_HANDOFF_FLAG: b'\x0f\xb6\x81' + struct.pack('<I', OFFLINE_FLAG)}
    for rva, b in exp.items():
        if p.get(rva, len(b)) != b:
            sys.exit('hook point %x does not match; unexpected file' % rva)
    c = Pe(cpath)
    if c.get(CL_NAME_JUMP, 6) != CL_NAME_JUMP_OLD:
        sys.exit('client.dll hook point does not match; unexpected file')
    backup(path, FINAL_SERVER_DLL)
    backup(cpath, FINAL_CLIENT_DLL)

    p.add_section()
    cav = layout()
    p.put(SEC_RVA, MAGIC)
    p.put(SEATS, struct.pack('<I', seats))
    write_names(p, host_name, names)
    for rva, code in cav.values():
        p.put(rva, code)

    def call_to(src, dst):
        return b'\xe8' + struct.pack('<i', dst - src - 5)
    p.put(RVA_BOT_CALL, call_to(RVA_BOT_CALL, cav['A'][0]))
    p.put(RVA_HOST_CALL, call_to(RVA_HOST_CALL, cav['D'][0]))
    p.put(RVA_ADD_SLOT_CALL, call_to(RVA_ADD_SLOT_CALL, cav['B'][0]))
    p.put(RVA_HANDOFF_FLAG, call_to(RVA_HANDOFF_FLAG, cav['C'][0]) + b'\x66\x90')
    p.save()
    c.put(CL_NAME_JUMP, CL_NAME_JUMP_NEW)
    c.save()
    print('patched %s and client.dll (%d open seat%s)' % (path, seats, '' if seats == 1 else 's'))
    print_names(p)


def print_names(p):
    for i, (acct, name) in enumerate(read_names(p)):
        print('  %s: %s' % ('host' if i == 0 else 'account %d' % acct, name or '(no name)'))


def set_values(path, seats, host_name, names):
    p = Pe(path)
    if not p.has_lan():
        sys.exit('not patched: ' + path)
    if seats is not None:
        p.put(SEATS, struct.pack('<I', seats))
    if host_name is not None or names:
        old = read_names(p)
        write_names(p, host_name if host_name is not None else old[0][1], names if names else old[1:])
    p.save()
    print('open seats: %d' % struct.unpack('<I', p.get(SEATS, 4))[0])
    print_names(p)


def restore(path):
    ok = True
    for f, good in ((path, FINAL_SERVER_DLL), (client_of(path), FINAL_CLIENT_DLL)):
        bk = os.path.join(backup_dir(), os.path.basename(f))
        if os.path.exists(f) and sha(f) == good:
            continue
        if not os.path.exists(bk) or sha(bk) != good:
            print('no good backup at ' + bk); ok = False; continue
        shutil.copy2(bk, f)
        print('restored ' + f)
    if not ok:
        sys.exit(1)


def status(path):
    if not os.path.exists(path):
        print('missing: ' + path); return
    p = Pe(path)
    cl = client_of(path)
    if p.has_lan():
        print('LAN patch: ON, open seats = %d, client.dll %s' % (
            struct.unpack('<I', p.get(SEATS, 4))[0],
            'patched' if Pe(cl).get(CL_NAME_JUMP, 6) == CL_NAME_JUMP_NEW else 'NOT patched'))
        print_names(p)
    elif sha(path) == FINAL_SERVER_DLL:
        print('LAN patch: off (original final server.dll; client.dll %s)' % ('original' if sha(cl) == FINAL_CLIENT_DLL else 'changed'))
    else:
        print('LAN patch: off (server.dll is not the final build: %s)' % sha(path))


def verify(path):
    import capstone
    p = Pe(path)
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    for name, rva in (('host call', RVA_HOST_CALL), ('bot call', RVA_BOT_CALL), ('add-slot call', RVA_ADD_SLOT_CALL), ('handoff flag', RVA_HANDOFF_FLAG)):
        ins = next(md.disasm(p.get(rva, 16), rva))
        print('-- %-14s %08x  %s %s' % (name, ins.address, ins.mnemonic, ins.op_str))
    for name, (rva, code) in sorted(layout().items(), key=lambda kv: kv[1][0]):
        print('-- cave %s' % name)
        for ins in md.disasm(p.get(rva, len(code)), rva):
            print('  %08x  %-7s %s' % (ins.address, ins.mnemonic, ins.op_str))
    c = Pe(client_of(path))
    ins = next(md.disasm(c.get(CL_NAME_JUMP, 6), CL_NAME_JUMP))
    print('-- client.dll   %08x  %s %s' % (ins.address, ins.mnemonic, ins.op_str))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['status', 'apply', 'seats', 'names', 'restore', 'verify'])
    ap.add_argument('n', nargs='?', type=int)
    ap.add_argument('--dll', default=None)
    ap.add_argument('--seats', type=int, default=None)
    ap.add_argument('--host-name', default=None)
    ap.add_argument('--name', action='append', help='ACCOUNT=NAME (a friend\'s Steam account ID and name)')
    a = ap.parse_args()
    path = a.dll or default_dll()
    if a.cmd == 'status':
        status(path)
    elif a.cmd == 'apply':
        apply(path, a.seats if a.seats is not None else (a.n or 0), a.host_name or '', parse_names(a.name))
    elif a.cmd == 'seats':
        set_values(path, a.n or 0, None, None)
    elif a.cmd == 'names':
        set_values(path, None, a.host_name, parse_names(a.name))
    elif a.cmd == 'restore':
        restore(path)
    else:
        verify(path)
