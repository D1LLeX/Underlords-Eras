"""LAN host patch: server.dll and client.dll of the HOST's game. Joining players need no changes.
Works on every build that has a profile below (the final game, and the eras' own old builds);
profiles come from tools/lan_find.py and are recognised by the server.dll checksum.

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
  Seat names go into CDACPlayerState::m_strPersonaName with the game's own CUtlString::Set; the
  server copies it into each seat's public state (persona_name), which every client shows.
client.dll:
  5. The seat-name function (dac_player_slot_persona) shows "Local Player" for every human in an
     offline game; patched, the host's client shows the seats' names like an online client.

The new code and data live in an added section ".lan" at the end of server.dll. Its Authenticode
signature (already invalid once patched) is dropped. The originals are backed up first (per build)
and put back by `restore`.

usage:
  lan_patch.py status  [--dll PATH]
  lan_patch.py apply   [--dll PATH] [--seats N] [--host-name NAME] [--name ACCOUNT=NAME ...] [--bots 0-3]
  lan_patch.py seats N [--dll PATH]
  lan_patch.py names   [--dll PATH] [--host-name NAME] [--name ACCOUNT=NAME ...]
  lan_patch.py restore [--dll PATH]
  lan_patch.py verify  [--dll PATH]      disassemble the patch (needs capstone)
  lan_patch.py builds                    list the supported builds

--dll is server.dll (default: <game>/game/dac/bin/win64/server.dll, game from ue_paths); client.dll
is taken from the same folder. Backups: <originals>/original_bin/<build>/{server,client}.dll.
"""
import argparse, hashlib, os, shutil, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ue_paths

# ------------------------------------------------------------------ builds (from lan_find.py)
PROFILES = {
    'F': dict(  # the final game (buildid 12606359), the Steam install
        server_sha256='49903210439fab3cca1c10b2d14ccee090157778e8b2fa01d41899a8b35738e3',
        client_sha256='c9c3c87c24586711e907f902cfa343a23b6892e1e0a8900d58a75d6787859fd5',
        create_player=0x1CC160, host_call=0x1CCB94, bot_call=0x1CCEFF,
        add_slot_call=0x2AA5E3, set_slot_steamid=0x2AE100,
        handoff_flag=0x2AAA0B, handoff_flag_bytes='0fb681740b0000', handoff_steamid=0x98,
        string_set=0xBDC7B0, gamerules_ptr=0x12B5FC0, offline_flag=0xB74, offline_account=0x1E240,
        players_count=0x3A8, players_array=0x3B0,
        player_is_human=0x1E8, player_account=0x2F8, player_name=0x350,
        size_of_image=0x1464000, status_hook=0x31C76F,
        single_human_off=0xB68,
        item_choice_patch=(0x1A74D0, '0f9ec0', '30c090'),
        bot_difficulty_off=0xBE0,
        order_off_patches=[(0x1CB170, 'e7a21c00', '99b01c00'), (0x1CB174, '99a31c00', '99b01c00'), (0x1CB180, '64a91c00', '99b01c00')],
        cl_name_jump=0xE6D54, cl_name_jump_old='0f8497000000', cl_name_jump_new='e99800000090',
        cl_hide_pause=[(0x1531D3, 'eb11', 'eb0e'), (0x153211, '440fb6c0', '4531c090')],
        net=None),
    'D': dict(  # era D: the 2019-12-06 build (Spirit Brothers)
        server_sha256='8770847f74870b63e27ae6315108797c16c7f69592eee747d27654905392f00c',
        client_sha256='ef4e2a61f1b1a726495128d306f0a5e5e0e2de9ae21d7598750ca695f81d212b',
        create_player=0x135740, host_call=0x135BC6, bot_call=0x135CB7,
        add_slot_call=0x1C34F5, set_slot_steamid=0x1C5E60,
        handoff_flag=0x1C3A07, handoff_flag_bytes='0fb6827c080000', handoff_steamid=0x6F,
        string_set=0x8C08B0, gamerules_ptr=0xEEE780, offline_flag=0x87C, offline_account=0x1E240,
        players_count=0x700, players_array=0x708,
        player_is_human=0x194, player_account=0x280, player_name=0x2D8,
        size_of_image=0x1077000, status_hook=0x1F970F,
        single_human_off=0x870,
        item_choice_patch=(0x11AD63, '0f9ec0', '30c090'),
        bot_difficulty_off=0x8E8,
        order_off_patches=[(0x13295C, 'b4251300', '9e281300'), (0x132960, 'c4251300', '9e281300'), (0x13296C, '46271300', '9e281300')],
        msg_hook=0x1C61F5, msg_hook_bytes='837b10107506488b4318eb03498bc5',
        cl_name_jump=0xC4874, cl_name_jump_old='0f8491000000', cl_name_jump_new='e99200000090',
        cl_hide_pause=[(0xFEEBD, 'eb03', 'eb00'), (0xFEF37, 'eb03', 'eb00')],
        # 2019 builds use their own networking library, which can't sign in to today's Steam: friends
        # connect without a Steam certificate. Host and friends: accept a certificate whose app list
        # doesn't name Underlords (the "not in list" branch of the cert app-ID check returns OK).
        net=dict(file='steamnetworkingsockets.dll',
                 sha256='b314e6275cf1ad591e94f494f4810c56353c1cf8ff76891df97a43c704ea8b11',
                 patches=[(0xE5CF0, '458b09', 'ebd009'),
                          (0xECEEC, '4c8d8dd0000000baa3', '488db3f0330000eb14')])),
    'A': dict(  # era A: the 2019-07-24 build (Launch); CreatePlayer(this, slot, bHuman = r8b, botData = r9)
        server_sha256='5340f0ad147927c03cc7004588be8ac39220954e08630c07ac8dd216c339651b',
        client_sha256='158decd2face76ae9d4c3fdd8fc5d0854fb1493f6145bb74290b16c85e16ef76',
        cp_conv='r8',
        create_player=0xE9B10, host_call=0xE9D43, bot_call=0xE9DF5,
        add_slot_call=0x126115, set_slot_steamid=0x1288F0,
        handoff_flag=0x126603, handoff_flag_bytes='0fb681e9050000', handoff_steamid=0x48,
        string_set=0x79B330, gamerules_ptr=0xCAF5B0, offline_flag=0x5E9, offline_account=0x1E240,
        players_count=0x4B0, players_array=0x4B8,
        player_is_human=0x90, player_account=0x130, player_name=0x178,
        size_of_image=0xDD0000, status_hook=0x14A1EF,
        item_choice_patch=(0xE6B6C, 'c687b905000001', '90909090909090'),
        order_off_patches=[(0xE822C, 'e6800e00', 'b2810e00'), (0xE8230, 'f3800e00', 'b2810e00'), (0xE823C, '88810e00', 'b2810e00')],
        msg_hook=0x128C25, msg_hook_bytes='837b10107506488b4318eb03498bc5',
        cl_name_jump=0x9EB52, cl_name_jump_old='743d', cl_name_jump_new='eb3d',
        cl_hide_pause=[(0xC62BC, 'eb03', 'eb00'), (0xC6320, 'eb03', 'eb00')],
        net=dict(file='steamnetworkingsockets.dll',
                 sha256='68965339b6b06091a25689580a92ec065b0c9fd48de2933b7adbb04147aca084',
                 patches=[(0xE2800, '458b09', 'ebd009'),
                          (0xE897A, '4c8d', 'eb1e')])),
    'B': dict(  # era B: the 2019-10-11 build (Alliance Rework)
        server_sha256='27f6e037c0520705c20759d8895a27e39110fd3f7b40e451e9bf8423004d42a9',
        client_sha256='46ee67336924146efb4b86a3130f7b13ce27adfe692b709d5f5068372be4184d',
        create_player=0xFD5E0, host_call=0xFD895, bot_call=0xFD94D,
        add_slot_call=0x140515, set_slot_steamid=0x142CF0,
        handoff_flag=0x140A03, handoff_flag_bytes='0fb68186060000', handoff_steamid=0x48,
        string_set=0x7C3A80, gamerules_ptr=0xCFC288, offline_flag=0x686, offline_account=0x1E240,
        players_count=0x550, players_array=0x558,
        player_is_human=0x90, player_account=0x148, player_name=0x190,
        size_of_image=0xE45000, status_hook=0x17769F,
        item_choice_patch=(0xF9B4C, 'c6875906000001', '90909090909090'),
        order_off_patches=[(0xFB554, 'e6b30f00', 'd9b40f00'), (0xFB558, 'f3b30f00', 'd9b40f00'), (0xFB564, '92b40f00', 'd9b40f00')],
        msg_hook=0x143025, msg_hook_bytes='837b10107506488b4318eb03498bc5',
        cp_send_call=0xFD770, send_state=0xF01E0,   # CreatePlayer sends the seat's first state itself (cave F)
        cl_name_jump=0xA6F62, cl_name_jump_old='743d', cl_name_jump_new='eb3d',
        cl_hide_pause=[(0xCFF63, 'eb03', 'eb00'), (0xCFFC7, 'eb03', 'eb00')],
        net=dict(file='steamnetworkingsockets.dll',
                 sha256='68965339b6b06091a25689580a92ec065b0c9fd48de2933b7adbb04147aca084',
                 patches=[(0xE2800, '458b09', 'ebd009'),
                          (0xE897A, '4c8d', 'eb1e')])),
    'C': dict(  # era C: the 2019-11-23 build (Underlords update)
        server_sha256='5c406474dab1854be839901bb99f0c2c51970bae78bfab61891fd5546eda188a',
        client_sha256='14606a95ae7a27aaea0067a299f982699ccdce4fd336810621d152eeb98405b4',
        create_player=0x124E70, host_call=0x125297, bot_call=0x125377,
        add_slot_call=0x1A6D15, set_slot_steamid=0x1A9680,
        handoff_flag=0x1A7227, handoff_flag_bytes='0fb6828c070000', handoff_steamid=0x6F,
        string_set=0x88D990, gamerules_ptr=0xE98A30, offline_flag=0x78C, offline_account=0x1E240,
        players_count=0x610, players_array=0x618,
        player_is_human=0xA8, player_account=0x198, player_name=0x1F0,
        size_of_image=0x1018000, status_hook=0x1E2A1F,
        single_human_off=0x780,
        item_choice_patch=(0x10B641, '0f9ec0', '30c090'),
        bot_difficulty_off=0x7F0,
        order_off_patches=[(0x1222D0, 'd41f1200', '4c221200'), (0x1222D4, 'e41f1200', '4c221200'), (0x1222E0, '32211200', '4c221200')],
        msg_hook=0x1A9A15, msg_hook_bytes='837b10107506488b4318eb03498bc5',
        cl_name_jump=0xB71C4, cl_name_jump_old='743d', cl_name_jump_new='eb3d',
        cl_hide_pause=[(0xF71CC, 'eb03', 'eb00'), (0xF7242, 'eb03', 'eb00')],
        net=dict(file='steamnetworkingsockets.dll',
                 sha256='b314e6275cf1ad591e94f494f4810c56353c1cf8ff76891df97a43c704ea8b11',
                 patches=[(0xE5CF0, '458b09', 'ebd009'),
                          (0xECEEC, '4c8d8dd0000000baa3', '488db3f0330000eb14')])),
    'BETA': dict(  # the Season 1 beta: the 2019-12-30 build
        server_sha256='9165f46b4f9aa29ec2684db7be1a9c886c78870cdb2ace37e110fe04ada724eb',
        client_sha256='8a9c267700f312fc6c1992358697c6023923c2b327fabaa77aea189e274edd95',
        create_player=0x135E60, host_call=0x136279, bot_call=0x136377,
        add_slot_call=0x1C6D05, set_slot_steamid=0x1C9740,
        handoff_flag=0x1C721B, handoff_flag_bytes='0fb6821c050000', handoff_steamid=0x6F,
        string_set=0x8CA520, gamerules_ptr=0xEFE890, offline_flag=0x51C, offline_account=0x1E240,
        players_count=0x398, players_array=0x3A0,
        player_is_human=0x18C, player_account=0x278, player_name=0x2D0,
        size_of_image=0x1090000, status_hook=0x1FBA9F,
        single_human_off=0x510,
        item_choice_patch=(0x11C521, '0f9ec0', '30c090'),
        bot_difficulty_off=0x590,
        order_off_patches=[(0x13514C, '664d1300', '8e501300'), (0x135150, '764d1300', '8e501300'), (0x13515C, '214f1300', '8e501300')],
        msg_hook=0x1C9AD5, msg_hook_bytes='837b10107506488b4318eb03498bc5',
        cl_name_jump=0xC7799, cl_name_jump_old='0f8493000000', cl_name_jump_new='e99400000090',
        cl_hide_pause=[(0x1068DA, 'eb03', 'eb00'), (0x106956, 'eb03', 'eb00')],
        net=dict(file='steamnetworkingsockets.dll',
                 sha256='10ef9b596b841239104e4c735c0cbe56e74bb02791479d2d18fc635796705442',
                 patches=[(0xE8D80, '458b09', 'ebd009'),
                          (0xEDD7C, '4c8d8dd0000000baa3', '488db3f0330000eb14')])),
    'E': dict(  # era E: the 2020-08-22 build (Season 1); its SteamNetworkingSockets008 is gone from Steam too
        server_sha256='a0c1dea2847ea418c5320e49c9bbe669352885a9970c08a73e9d739b0e4cc99a',
        client_sha256='75b2d051a9c36c2481e9b854ad388e68ed8627e39762356c34f6ac804c5a780b',
        create_player=0x10DF60, host_call=0x10E5E5, bot_call=0x10E80F,
        add_slot_call=0x1B08C8, set_slot_steamid=0x1B3300,
        handoff_flag=0x1B0D9D, handoff_flag_bytes='0fb682740b0000', handoff_steamid=0x6F,
        string_set=0x931520, gamerules_ptr=0xFA77A8, offline_flag=0xB74, offline_account=0x1E240,
        players_count=0x3A8, players_array=0x3B0,
        player_is_human=0x1E8, player_account=0x2F8, player_name=0x350,
        size_of_image=0x114C000, status_hook=0x1E1B2F,
        single_human_off=0xB68,
        item_choice_patch=(0xF2D81, '0f9ec0', '30c090'),
        bot_difficulty_off=0xBE0,
        order_off_patches=[(0x10D190, '1fcd1000', 'cdd01000'), (0x10D194, '2fcd1000', 'cdd01000'), (0x10D1A0, 'd1ce1000', 'cdd01000')],
        msg_hook=0x1B3635, msg_hook_bytes='837b10107506488b4318eb0233c0',
        cl_name_jump=0xB5B4E, cl_name_jump_old='0f8497000000', cl_name_jump_new='e99800000090',
        cl_hide_pause=[(0x107E97, 'eb03', 'eb00'), (0x107F13, 'eb03', 'eb00')],
        net=dict(file='steamnetworkingsockets.dll',
                 sha256='1107858ce540bcffcedf1f21429ab35c868d8cb150eb629d332bed45c890069c',
                 patches=[(0x5E3D0, '458b09', 'ebd009'),
                          (0x63A8C, '4c8d8dd0000000baa3', '488db308340000eb14')])),
}
STATUS_HOOK_BYTES = '837a08107506488b4210eb03488bc5'   # cmp [rdx+8],10h / jne / mov rax,[rdx+10h] / jmp / mov rax,rbp


class Prof:
    def __init__(self, build):
        self.build = build
        self.__dict__.update(PROFILES[build])
        self.sec = self.size_of_image          # RVA of the added section
        self.seats = self.sec + 8              # dword
        self.counter = self.sec + 0x0C         # dword: bot seats created so far (era A's CreatePlayer has no index)
        self.build_tag = self.sec + 0x10       # 8 bytes: build id
        self.cp_conv = PROFILES[build].get('cp_conv', 'stack')
        # Builds whose CreatePlayer sends the new seat's first state itself (era B), before cave A can name
        # the seat: joining players get that cached state and the scoreboard keeps it. Cave A marks the
        # name table entry (pending, entry+1) and cave F, at CreatePlayer's send call, writes it first.
        self.cp_send_call = PROFILES[build].get('cp_send_call')
        self.send_state = PROFILES[build].get('send_state')
        self.pending = self.sec + 0x18         # dword: name table entry + 1 for the seat being created (cave F)
        self.bot_level = self.sec + 0x1C       # dword: bot difficulty, the id in the game's bot difficulty data:
                                               # 0 Easy, 1 Medium, 2 Challenging, 3 Hardcore (the menu's Nightmare; default)
        # Where the game rules keep the bot difficulty. A normal bot match gets it from the menu's party; a listen-server
        # start has none (0), so the game finds no bot brains ("vecBots.Count() >= nFakePlayers") and its bots never play.
        self.bot_difficulty_off = PROFILES[build].get('bot_difficulty_off')
        # game rules' "single human" flag (bot-match behaviour, e.g. one pick ends the item choice for everyone)
        self.single_human_off = PROFILES[build].get('single_human_off')
        self.ips = self.sec + 0x80             # 8 entries x 8 bytes: IPv4 (network order), account
        self.conns = self.sec + 0xC0           # 8 entries x 8 bytes, filled while the game runs: connection handle, account
        # Old builds: where each received message's sender Steam ID is read (cave G), and its original bytes
        self.msg_hook = PROFILES[build].get('msg_hook')
        self.msg_hook_bytes = PROFILES[build].get('msg_hook_bytes')
        self.names = self.sec + 0x100          # 8 entries x 64 bytes: u32 account, UTF-8 name + NUL
        self.code = self.sec + 0x300


SEC_NAME = b'.lan\0\0\0\0'
SEC_SIZE = 0x1000
MAGIC = b'ULLAN15\0'               # SEC+0 (patch version; an older one is replaced on apply)
IP_COUNT = 8
CONN_COUNT = 8
NAME_ENTRY, NAME_COUNT, NAME_MAX = 64, 8, 59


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


def u32(v):
    return struct.pack('<I', v).hex()


def cave_a(P, at):
    """Bot-seat CreatePlayer wrapper: index k <= seats -> human seat for name table entry k
    (its account, so the game matches the friend when they connect, and its name); account 0 = open."""
    a = Asm(at)
    a.raw('53').raw('56').raw('4883ec28')                              # push rbx; push rsi; sub rsp,28
    a.raw('488b442460').raw('31db').raw('4489c6')                      # mov rax,[rsp+60]; xor ebx,ebx; mov esi,r8d
    a.rip('443b05', P.seats)                                           # cmp r8d,[seats]
    a.j8(0x77, 'bot')                                                  # ja .bot
    a.raw('b301').raw('41b101')                                        # mov bl,1; mov r9b,1
    if P.cp_send_call:
        a.raw('8d4601').rip('8905', P.pending)                         # lea eax,[rsi+1]; mov [pending],eax
    a.raw('31c0')                                                      # xor eax,eax
    a.label('bot').raw('4889442420')                                   # mov [rsp+20],rax
    a.rel32('e8', P.create_player)
    if P.cp_send_call:
        a.rip('c705', P.pending, '00000000')                           # mov dword [pending],0
    a.raw('84db').j8(0x74, 'done')                                     # test bl,bl; jz .done
    a.raw('4889c3')                                                    # mov rbx,rax
    a.rip('488d15', P.names)                                           # lea rdx,[names]
    a.raw('c1e606').raw('4801f2')                                      # shl esi,6; add rdx,rsi   (entry k)
    a.raw('8b0a').raw('898b' + u32(P.player_account))                 # mov ecx,[rdx]; mov [rbx+acct],ecx
    a.raw('4883c204').raw('803a00').j8(0x74, 'noname')                 # add rdx,4; cmp byte [rdx],0; je .noname
    a.raw('488d8b' + u32(P.player_name))                               # lea rcx,[rbx+name]
    a.rel32('e8', P.string_set)
    a.label('noname').raw('4889d8')                                    # mov rax,rbx
    a.label('done').raw('4883c428').raw('5e').raw('5b').raw('c3')
    return a.done()


def single_human_off(a, P):
    """At the start of cave D (rcx = game rules): the match is not a one-human bot match (cleared before the seats exist)."""
    if P.single_human_off:
        a.raw('c681' + u32(P.single_human_off) + '00')                  # mov byte [rcx+flag],0


def bot_level(a, P):
    """At the start of cave D (rcx = game rules): the bot difficulty stored in .lan. The value is the id
    in the game's bot difficulty data (scripts/botsdifficultylevels.json, later bots_difficulties): 0 Easy, 1 Medium,
    2 Challenging, 3 Hardcore in every build (4 doesn't exist there, so it gave no bots)."""
    if not P.bot_difficulty_off:
        return
    # always: a LAN start has no menu choice (unset is -1 in the 2019 builds, 0 = Easy in the final game)
    a.rip('8b05', P.bot_level)                                         # mov eax,[bot_level]
    a.raw('8981' + u32(P.bot_difficulty_off))                          # mov [rcx+off],eax
    a.label('nolevel')


def cave_d(P, at):
    """Host-seat CreatePlayer wrapper: name the seat from name table entry 0 (and set the bot difficulty)."""
    a = Asm(at)
    single_human_off(a, P)
    bot_level(a, P)
    a.raw('53').raw('4883ec30').raw('488b442460').raw('4889442420')    # push rbx; sub; mov rax,[rsp+60]; mov [rsp+20],rax
    a.rel32('e8', P.create_player)
    a.raw('4889c3')                                                    # mov rbx,rax
    a.rip('488d15', P.names + 4)                                       # lea rdx,[name0]
    a.raw('803a00').j8(0x74, 'skip')                                   # cmp byte [rdx],0; je .skip
    a.raw('488d8b' + u32(P.player_name))                               # lea rcx,[rbx+name]
    a.rel32('e8', P.string_set)
    a.label('skip').raw('4889d8').raw('4883c430').raw('5b').raw('c3')  # mov rax,rbx; add rsp,30; pop rbx; ret
    return a.done()


def cave_b(P, at):
    """Before SetSlotSteamID: no seat found (slot 0) -> claim the first open human seat and name it."""
    a = Asm(at)
    a.raw('4584c0').j32('0f85', 'go')                                  # test r8b,r8b; jnz .go
    a.rip('4c8b15', P.gamerules_ptr)                                   # mov r10,[gamerules]
    a.raw('4d85d2').j32('0f84', 'go')                                  # test r10,r10; jz .go
    a.raw('496382' + u32(P.players_count))                             # movsxd rax,[r10+count]
    a.raw('4d8b92' + u32(P.players_array))                             # mov r10,[r10+array]
    a.raw('4d8d1cc2')                                                  # lea r11,[r10+rax*8]
    a.label('loop').raw('4d39da').j32('0f83', 'go')                    # cmp r10,r11; jae .go
    a.raw('498b02')                                                    # mov rax,[r10]
    a.raw('80b8' + u32(P.player_is_human) + '00').j8(0x74, 'next')
    a.raw('83b8' + u32(P.player_account) + '00').j8(0x75, 'next')
    a.raw('8990' + u32(P.player_account))                              # mov [rax+acct],edx
    a.raw('440fb600')                                                  # movzx r8d,byte [rax]   (slot)
    # name the seat: look up edx in name entries 1..7
    a.raw('51').raw('52').raw('4150').raw('4151').raw('4883ec28')      # push rcx,rdx,r8,r9; sub rsp,28
    a.raw('4989c3')                                                    # mov r11,rax
    a.rip('4c8d0d', P.names + NAME_ENTRY)                              # lea r9,[entry1]
    a.rip('4c8d15', P.names + NAME_ENTRY * NAME_COUNT)                 # lea r10,[end]
    a.label('find').raw('4d39d1').j8(0x73, 'noname')                   # cmp r9,r10; jae .noname
    a.raw('413911').j8(0x74, 'found')                                  # cmp [r9],edx; je .found
    a.raw('4983c1' + '%02x' % NAME_ENTRY).j8(0xEB, 'find')             # add r9,64; jmp .find
    a.label('found').raw('498d5104')                                   # lea rdx,[r9+4]
    a.raw('803a00').j8(0x74, 'noname')                                 # cmp byte [rdx],0; je .noname
    a.raw('498d8b' + u32(P.player_name))                               # lea rcx,[r11+name]
    a.rel32('e8', P.string_set)
    a.label('noname').raw('4883c428').raw('4159').raw('4158').raw('5a').raw('59')
    a.j8(0xEB, 'go')
    a.label('next').raw('4983c208').j8(0xEB, 'loop')                   # add r10,8; jmp .loop
    a.label('go').rel32('e9', P.set_slot_steamid)
    return a.done()


def cave_c(P, at):
    """eax = offline flag (the build's own instruction), but only for the host's own player (123456)."""
    orig = bytes.fromhex(P.handoff_flag_bytes)
    a = Asm(at)
    a.raw('31c0')                                                      # xor eax,eax
    a.raw('81bd' + u32(P.handoff_steamid) + u32(P.offline_account))    # cmp dword [rbp+Z], 123456
    a.raw('75' + '%02x' % len(orig))                                   # jne .ret
    a.raw(orig)                                                        # movzx eax, byte [reg+flag]
    a.raw('c3')
    return a.done()


def cave_a_r8(P, at):
    """Era A: CreatePlayer(this, slot, bHuman = r8b, botData = r9) has no index, so count bot seats here
    (cave D resets the count). Bot k <= seats -> human seat for name table entry k."""
    a = Asm(at)
    a.raw('53').raw('56').raw('4883ec28')                              # push rbx; push rsi; sub rsp,28
    a.raw('31db')                                                      # xor ebx,ebx
    a.rip('488d05', P.counter).raw('ff00').raw('8b30')                 # lea rax,[counter]; inc dword [rax]; mov esi,[rax]
    a.rip('3b35', P.seats)                                             # cmp esi,[seats]
    a.j8(0x77, 'bot')                                                  # ja .bot
    a.raw('b301').raw('41b001').raw('4531c9')                          # mov bl,1; mov r8b,1; xor r9d,r9d (no bot brain)
    if P.cp_send_call:
        a.raw('8d4601').rip('8905', P.pending)                         # lea eax,[rsi+1]; mov [pending],eax
    a.label('bot').rel32('e8', P.create_player)
    if P.cp_send_call:
        a.rip('c705', P.pending, '00000000')                           # mov dword [pending],0
    a.raw('84db').j8(0x74, 'done')                                     # test bl,bl; jz .done
    a.raw('4889c3')                                                    # mov rbx,rax
    a.rip('488d15', P.names)                                           # lea rdx,[names]
    a.raw('c1e606').raw('4801f2')                                      # shl esi,6; add rdx,rsi
    a.raw('8b0a').raw('898b' + u32(P.player_account))                 # mov ecx,[rdx]; mov [rbx+acct],ecx
    a.raw('4883c204').raw('803a00').j8(0x74, 'noname')                 # add rdx,4; cmp byte [rdx],0; je .noname
    a.raw('488d8b' + u32(P.player_name))
    a.rel32('e8', P.string_set)
    a.label('noname').raw('4889d8')
    a.label('done').raw('4883c428').raw('5e').raw('5b').raw('c3')
    return a.done()


def cave_d_r8(P, at):
    """Era A host seat: reset the bot-seat count, create the seat, name it from entry 0."""
    a = Asm(at)
    single_human_off(a, P)
    bot_level(a, P)
    a.raw('53').raw('4883ec20')                                        # push rbx; sub rsp,20
    a.rip('c705', P.counter, '00000000')                               # mov dword [counter],0
    a.rel32('e8', P.create_player)
    a.raw('4889c3')
    a.rip('488d15', P.names + 4)
    a.raw('803a00').j8(0x74, 'skip')
    a.raw('488d8b' + u32(P.player_name))
    a.rel32('e8', P.string_set)
    a.label('skip').raw('4889d8').raw('4883c420').raw('5b').raw('c3')
    return a.done()


def cave_e(P, at):
    """rax = the connection's Steam ID; a connection without one (old builds' networking can't sign
    friends in) gets the Steam ID of the account the IP table gives for its IPv4 address, else 0."""
    a = Asm(at)
    a.raw('837a0810').j8(0x75, 'ip')                                   # cmp dword [rdx+8],10h; jne .ip
    a.raw('488b4210').raw('c3')                                        # mov rax,[rdx+10h]; ret
    a.label('ip').raw('448b82a8000000')                                # mov r8d,[rdx+0a8h]  (IPv4 of m_addrRemote)
    a.rip('4c8d0d', P.ips)                                             # lea r9,[ips]
    a.rip('4c8d15', P.ips + 8 * IP_COUNT)                              # lea r10,[end]
    a.label('loop').raw('4d39d1').j8(0x73, 'none')                     # cmp r9,r10; jae .none
    a.raw('453901').j8(0x74, 'hit')                                    # cmp [r9],r8d; je .hit
    a.raw('4983c108').j8(0xEB, 'loop')                                 # add r9,8; jmp .loop
    a.label('hit').raw('418b4104')                                     # mov eax,[r9+4]
    a.raw('85c0').j8(0x74, 'none')                                     # test eax,eax; jz .none
    # remember this connection's account for its messages (cave G): entry with this handle, else a free one, else the first
    a.raw('448b02')                                                    # mov r8d,[rdx]   (m_hConn)
    a.rip('4c8d0d', P.conns)                                           # lea r9,[conns]
    a.rip('4c8d15', P.conns + 8 * CONN_COUNT)                          # lea r10,[end]
    a.label('cl').raw('4d39d1').j8(0x73, 'c0')                         # cmp r9,r10; jae .c0
    a.raw('453901').j8(0x74, 'cw')                                     # cmp [r9],r8d; je .cw
    a.raw('41833900').j8(0x74, 'cw')                                   # cmp dword [r9],0; je .cw
    a.raw('4983c108').j8(0xEB, 'cl')                                   # add r9,8; jmp .cl
    a.label('c0').rip('4c8d0d', P.conns)                               # lea r9,[conns]
    a.label('cw').raw('458901').raw('41894104')                        # mov [r9],r8d; mov [r9+4],eax
    a.raw('48b90000000001001001')                                      # mov rcx,0110000100000000h (public, individual, desktop)
    a.raw('4809c8').raw('c3')                                          # or rax,rcx; ret
    a.label('none').raw('31c0').raw('c3')                              # xor eax,eax; ret
    return a.done()


def cave_g(P, at):
    """rax = the Steam ID of a received message's sender (message in rbx). Old builds' friends have none,
    so every action they send (buy, move, ...) arrived as account 0 and was dropped: take the account
    cave E recorded for the message's connection (m_conn, [rbx+0Ch]). rcx, rdx, r8 are free here."""
    a = Asm(at)
    a.raw('837b1010').j8(0x75, 'look')                                 # cmp dword [rbx+10h],10h; jne .look
    a.raw('488b4318').raw('85c0').j8(0x74, 'look').raw('c3')          # mov rax,[rbx+18h]; test eax,eax; jz .look; ret
    a.label('look').raw('8b4b0c')                                      # mov ecx,[rbx+0Ch]
    a.rip('488d15', P.conns)                                           # lea rdx,[conns]
    a.rip('4c8d05', P.conns + 8 * CONN_COUNT)                          # lea r8,[end]
    a.label('l').raw('4c39c2').j8(0x73, 'none')                        # cmp rdx,r8; jae .none
    a.raw('390a').j8(0x74, 'hit')                                      # cmp [rdx],ecx; je .hit
    a.raw('4883c208').j8(0xEB, 'l')                                    # add rdx,8; jmp .l
    a.label('hit').raw('8b4204').raw('85c0').j8(0x74, 'none')          # mov eax,[rdx+4]; test eax,eax; jz .none
    a.raw('48b90000000001001001').raw('4809c8').raw('c3')              # mov rcx,0110000100000000h; or rax,rcx; ret
    a.label('none').raw('31c0').raw('c3')                              # xor eax,eax; ret
    return a.done()


def cave_f(P, at):
    """At CreatePlayer's own send of the new seat's state (send_state(this, player)): if cave A marked a
    name table entry, give the seat its account and name first, so the first state carries them."""
    a = Asm(at)
    a.raw('51').raw('52').raw('53').raw('4883ec20')                    # push rcx; push rdx; push rbx; sub rsp,20
    a.rip('8b05', P.pending).raw('85c0').j8(0x74, 'go')                # mov eax,[pending]; test eax,eax; jz .go
    a.rip('c705', P.pending, '00000000')                               # mov dword [pending],0
    a.raw('4889d3')                                                    # mov rbx,rdx
    a.raw('ffc8').raw('c1e006')                                        # dec eax; shl eax,6
    a.rip('488d15', P.names).raw('4801c2')                             # lea rdx,[names]; add rdx,rax
    a.raw('8b0a').raw('898b' + u32(P.player_account))                 # mov ecx,[rdx]; mov [rbx+acct],ecx
    a.raw('4883c204').raw('803a00').j8(0x74, 'go')                     # add rdx,4; cmp byte [rdx],0; je .go
    a.raw('488d8b' + u32(P.player_name))                               # lea rcx,[rbx+name]
    a.rel32('e8', P.string_set)
    a.label('go').raw('4883c420').raw('5b').raw('5a').raw('59')        # add rsp,20; pop rbx; pop rdx; pop rcx
    a.rel32('e9', P.send_state)                                        # jmp send_state
    return a.done()


def layout(P):
    caves, at = {}, P.code
    ca, cd = (cave_a_r8, cave_d_r8) if P.cp_conv == 'r8' else (cave_a, cave_d)
    todo = [('A', ca), ('B', cave_b), ('C', cave_c), ('D', cd), ('E', cave_e)]
    if P.cp_send_call:
        todo.append(('F', cave_f))
    if P.msg_hook:
        todo.append(('G', cave_g))
    for name, fn in todo:
        code = fn(P, at)
        caves[name] = (at, code)
        at = (at + len(code) + 15) & ~15
    assert at <= P.sec + SEC_SIZE
    return caves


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

    def lan(self):
        for s in self.sections():
            if s['name'] == SEC_NAME:
                return s

    def add_section(self, sec_rva):
        d = self.data
        secs = self.sections()
        last = secs[-1]
        end_raw = last['raw'] + last['rsize']
        sec_dir = self.opt + 112 + 8 * 4            # Authenticode certificate (after the last section)
        cert_off, cert_len = struct.unpack_from('<II', d, sec_dir)
        if cert_off:
            assert cert_off >= end_raw, 'certificate not at the end'
            struct.pack_into('<II', d, sec_dir, 0, 0)
        del d[end_raw:]
        n = len(secs)
        hdr = self.sec_table + 40 * n
        assert bytes(d[hdr:hdr + 40]) == b'\0' * 40, 'no room for a section header'
        size_of_image = struct.unpack_from('<I', d, self.opt + 56)[0]
        assert size_of_image == sec_rva, hex(size_of_image)
        d[hdr:hdr + 40] = SEC_NAME + struct.pack('<IIIIIIHHI', SEC_SIZE, sec_rva, SEC_SIZE, end_raw, 0, 0, 0, 0, 0xE0000020)   # code, read, write (counter), execute
        struct.pack_into('<H', d, self.nsec_off, n + 1)
        struct.pack_into('<I', d, self.opt + 56, sec_rva + SEC_SIZE)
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


def backup_dir(build):
    return os.path.join(ue_paths.get()['originals'], 'original_bin', build)


def build_of(path):
    """(build id, patched?) for a server.dll, or (None, False) if it isn't a supported build."""
    p = Pe(path)
    s = p.lan()
    if s:
        tag = bytes(p.data[s['raw'] + 0x10:s['raw'] + 0x18]).rstrip(b'\0').decode('ascii', 'replace')
        if tag in PROFILES:
            return tag, True
        # patches made before per-build support (launcher 1.3.0) have no tag; they were final-build only
        return ('F' if bytes(p.data[s['raw']:s['raw'] + 4]) == b'ULLA' else None), True
    h = sha(path)
    for b, pr in PROFILES.items():
        if pr['server_sha256'] == h:
            return b, False
    return None, False


def backup(path, build, good):
    bk = os.path.join(backup_dir(build), os.path.basename(path))
    if not os.path.exists(bk) or sha(bk) != good:
        os.makedirs(backup_dir(build), exist_ok=True)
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


def write_names(p, P, host_name, names):
    """names: list of (account, name) for friends, up to 7."""
    table = bytearray(NAME_ENTRY * NAME_COUNT)
    entries = [(0, host_name)] + list(names)[:NAME_COUNT - 1]
    for i, (acct, name) in enumerate(entries):
        e = encode_name(name)
        struct.pack_into('<I', table, i * NAME_ENTRY, acct & 0xFFFFFFFF)
        table[i * NAME_ENTRY + 4:i * NAME_ENTRY + 4 + len(e)] = e
    p.put(P.names, bytes(table))


def read_names(p, P):
    out = []
    for i in range(NAME_COUNT):
        e = p.get(P.names + i * NAME_ENTRY, NAME_ENTRY)
        acct = struct.unpack_from('<I', e)[0]
        name = e[4:].split(b'\0')[0].decode('utf-8', 'replace')
        if i == 0 or acct:
            out.append((acct, name))
    return out


def write_ips(p, P, ips):
    """ips: list of (account, 'a.b.c.d') - friends whose old-build networking can't sign in to Steam."""
    table = bytearray(8 * IP_COUNT)
    for i, (acct, ip) in enumerate(list(ips)[:IP_COUNT]):
        table[8 * i:8 * i + 4] = bytes(int(x) for x in ip.split('.'))
        struct.pack_into('<I', table, 8 * i + 4, acct & 0xFFFFFFFF)
    p.put(P.ips, bytes(table))


def parse_ips(items):
    res = []
    for it in items or []:
        acct, _, ip = it.partition('=')
        parts = ip.split('.')
        if len(parts) != 4 or not all(x.isdigit() and 0 <= int(x) <= 255 for x in parts):
            sys.exit('bad IPv4 address: ' + ip)
        res.append((int(acct), ip))
    return res


# ------------------------------------------------------------------ networking library (old builds)
def netlib_of(server):
    # server = <game>\game\dac\bin\win64\server.dll  ->  <game>\game\bin\win64\<file>
    game = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(server))))
    return game


def net_apply(server, build):
    net = PROFILES[build].get('net')
    if not net:
        return
    f = os.path.join(netlib_of(server), 'bin', 'win64', net['file'])
    data = bytearray(open(f, 'rb').read())
    pe = Pe(f)
    done = all(pe.get(rva, len(bytes.fromhex(new))) == bytes.fromhex(new) for rva, old, new in net['patches'])
    if done:
        return
    if sha(f) != net['sha256']:
        bk = os.path.join(backup_dir(build), net['file'])
        if not (os.path.exists(bk) and sha(bk) == net['sha256']):  # an older version of the net patch
            sys.exit('%s is not the expected file for build %s (sha256 %s)' % (f, build, sha(f)))
        shutil.copyfile(bk, f)
        pe = Pe(f)
    backup(f, build, net['sha256'])
    for rva, old, new in net['patches']:
        if pe.get(rva, len(bytes.fromhex(old))) != bytes.fromhex(old):
            sys.exit('%s: unexpected bytes at %x' % (net['file'], rva))
        pe.put(rva, bytes.fromhex(new))
    pe.save()
    print('patched ' + f)


def net_restore(server, build):
    net = PROFILES[build].get('net')
    if not net:
        return True
    f = os.path.join(netlib_of(server), 'bin', 'win64', net['file'])
    if sha(f) == net['sha256']:
        return True
    bk = os.path.join(backup_dir(build), net['file'])
    if not os.path.exists(bk) or sha(bk) != net['sha256']:
        print('no good backup of ' + net['file']); return False
    shutil.copy2(bk, f)
    print('restored ' + f)
    return True


def friend_client(server, build):
    """A friend's own copy of an old era: no PAUSE / SKIP buttons in its client either (the host ignores
    those orders anyway). Era F friends' files stay unchanged. Host apply / friend-restore put it back."""
    if not PROFILES[build].get('net'):
        return
    cpath = client_of(server)
    c = Pe(cpath)
    ch = PROFILES[build].get('cl_hide_pause', [])
    if all(c.get(rva, len(bytes.fromhex(new))).hex() == new for rva, old, new in ch):
        return
    if sha(cpath) != PROFILES[build]['client_sha256']:
        print('client.dll is not the original of build %s; buttons left as they are' % build); return
    backup(cpath, build, PROFILES[build]['client_sha256'])
    for rva, old, new in ch:
        c.put(rva, bytes.fromhex(new))
    c.save()
    print('patched ' + cpath)


def parse_names(items):
    res = []
    for it in items or []:
        acct, _, name = it.partition('=')
        res.append((int(acct), name))
    return res


# ------------------------------------------------------------------ commands
def apply(path, seats, host_name, names, ips=(), bots=None):
    if not os.path.exists(path):
        sys.exit('not found: ' + path)
    build, patched = build_of(path)
    if patched:
        p = Pe(path)
        if build and p.get(Prof(build).sec, 8) == MAGIC:
            set_values(path, seats, host_name, names, ips, bots)
            net_apply(path, build)
            return
        restore(path)                       # an older version of this patch: start from the originals
        build, patched = build_of(path)
    elif build is None:
        sec = Pe(path).get(0xC4B0F8, 4) if os.path.getsize(path) > 0xC4B200 else b''
        if sec == b'ULLA':                  # the very first version (code in the final build's .text)
            restore_files(path, 'F')
            build, patched = build_of(path)
    if build is None:
        sys.exit('This server.dll is not a supported build (sha256 %s). Supported: %s.' % (sha(path), ', '.join(sorted(PROFILES))))
    P = Prof(build)
    cpath = client_of(path)
    if sha(cpath) != P.client_sha256:
        bk = os.path.join(backup_dir(build), 'client.dll')     # this PC joined before: its client has the friend change
        if os.path.exists(bk) and sha(bk) == P.client_sha256:
            shutil.copy2(bk, cpath)
    if sha(cpath) != P.client_sha256:
        sys.exit('client.dll does not belong to build %s (sha256 %s).' % (build, sha(cpath)))
    p = Pe(path)
    call = lambda src, dst: b'\xe8' + struct.pack('<i', dst - src - 5)
    exp = {P.bot_call: call(P.bot_call, P.create_player), P.host_call: call(P.host_call, P.create_player),
           P.add_slot_call: call(P.add_slot_call, P.set_slot_steamid),
           P.handoff_flag: bytes.fromhex(P.handoff_flag_bytes),
           P.status_hook: bytes.fromhex(STATUS_HOOK_BYTES)}
    if P.cp_send_call:
        exp[P.cp_send_call] = call(P.cp_send_call, P.send_state)
    if P.msg_hook:
        exp[P.msg_hook] = bytes.fromhex(P.msg_hook_bytes)
    for rva, old, new in PROFILES[build].get('order_off_patches', []):
        exp[rva] = bytes.fromhex(old)
    icp = PROFILES[build].get('item_choice_patch')
    if icp:
        exp[icp[0]] = bytes.fromhex(icp[1])
    for rva, b in exp.items():
        if p.get(rva, len(b)) != b:
            sys.exit('hook point %x does not match; unexpected file' % rva)
    c = Pe(cpath)
    if c.get(P.cl_name_jump, 6).hex()[:len(P.cl_name_jump_old)] != P.cl_name_jump_old:
        sys.exit('client.dll hook point does not match; unexpected file')
    for rva, old, new in PROFILES[build].get('cl_hide_pause', []):
        if c.get(rva, len(bytes.fromhex(old))).hex() != old:
            sys.exit('client.dll pause/skip point %x does not match; unexpected file' % rva)
    backup(path, build, P.server_sha256)
    backup(cpath, build, P.client_sha256)

    p.add_section(P.sec)
    cav = layout(P)
    p.put(P.sec, MAGIC)
    p.put(P.seats, struct.pack('<I', seats))
    p.put(P.bot_level, struct.pack('<I', 3 if bots is None else bots))
    p.put(P.build_tag, build.encode('ascii').ljust(8, b'\0'))
    write_names(p, P, host_name, names)
    write_ips(p, P, ips)
    for rva, code in cav.values():
        p.put(rva, code)
    flag_len = len(bytes.fromhex(P.handoff_flag_bytes))
    p.put(P.bot_call, call(P.bot_call, cav['A'][0]))
    p.put(P.host_call, call(P.host_call, cav['D'][0]))
    p.put(P.add_slot_call, call(P.add_slot_call, cav['B'][0]))
    p.put(P.handoff_flag, call(P.handoff_flag, cav['C'][0]) + b'\x90' * (flag_len - 5))
    hook_len = len(bytes.fromhex(STATUS_HOOK_BYTES))
    p.put(P.status_hook, call(P.status_hook, cav['E'][0]) + b'\x90' * (hook_len - 5))
    if P.cp_send_call:
        p.put(P.cp_send_call, call(P.cp_send_call, cav['F'][0]))
    for rva, old, new in PROFILES[build].get('order_off_patches', []):   # PAUSE / RESUME / SKIP orders: ignored
        p.put(rva, bytes.fromhex(new))
    if icp:                                                     # item reward choice as in multiplayer (lan_find.find_item_choice)
        p.put(icp[0], bytes.fromhex(icp[2]))
    if P.msg_hook:
        n = len(bytes.fromhex(P.msg_hook_bytes))
        p.put(P.msg_hook, call(P.msg_hook, cav['G'][0]) + b'\x90' * (n - 5))
    p.save()
    c.put(P.cl_name_jump, bytes.fromhex(P.cl_name_jump_new))
    for rva, old, new in PROFILES[build].get('cl_hide_pause', []):   # no PAUSE/SKIP on the host: as in a multiplayer match
        c.put(rva, bytes.fromhex(new))
    c.save()
    net_apply(path, build)
    print('patched build %s: %s and client.dll (%d seat%s for friends)' % (build, path, seats, '' if seats == 1 else 's'))
    print_names(p, P)


def print_names(p, P):
    for i, (acct, name) in enumerate(read_names(p, P)):
        print('  %s: %s' % ('host' if i == 0 else 'account %d' % acct, name or '(no name)'))


def set_values(path, seats, host_name, names, ips=(), bots=None):
    build, patched = build_of(path)
    if not patched or not build:
        sys.exit('not patched: ' + path)
    P = Prof(build)
    p = Pe(path)
    if seats is not None:
        p.put(P.seats, struct.pack('<I', seats))
    if host_name is not None or names:
        old = read_names(p, P)
        write_names(p, P, host_name if host_name is not None else old[0][1], names if names else old[1:])
    if ips:
        write_ips(p, P, ips)
    if bots is not None:
        p.put(P.bot_level, struct.pack('<I', bots))
    p.save()
    print('build %s, seats for friends: %d' % (build, struct.unpack('<I', p.get(P.seats, 4))[0]))
    print_names(p, P)


def restore_files(path, build):
    P = PROFILES[build]
    ok = True
    for f, good in ((path, P['server_sha256']), (client_of(path), P['client_sha256'])):
        if os.path.exists(f) and sha(f) == good:
            continue
        bk = os.path.join(backup_dir(build), os.path.basename(f))
        old_bk = os.path.join(ue_paths.get()['originals'], 'original_bin', os.path.basename(f))   # before per-build folders
        src = bk if os.path.exists(bk) and sha(bk) == good else (old_bk if os.path.exists(old_bk) and sha(old_bk) == good else None)
        if not src:
            print('no good backup of %s for build %s' % (os.path.basename(f), build)); ok = False; continue
        shutil.copy2(src, f)
        print('restored ' + f)
    if not net_restore(path, build):
        ok = False
    if not ok:
        sys.exit(1)


def restore(path):
    build, patched = build_of(path)
    if build is None and patched:
        sys.exit('patched by an unknown version; reinstall the game files')
    if build is None:
        # not patched and not a known server.dll: maybe only client.dll is changed
        for b, pr in PROFILES.items():
            if sha(client_of(path)) == pr['client_sha256']:
                return
        sys.exit('not a supported build: ' + path)
    restore_files(path, build)


def status(path):
    if not os.path.exists(path):
        print('missing: ' + path); return
    build, patched = build_of(path)
    if patched and build:
        P = Prof(build)
        p = Pe(path)
        c = Pe(client_of(path))
        print('LAN patch: ON (build %s), seats for friends = %d, client.dll %s' % (
            build, struct.unpack('<I', p.get(P.seats, 4))[0],
            'patched' if c.get(P.cl_name_jump, 6).hex().startswith(P.cl_name_jump_new) else 'NOT patched'))
        print_names(p, P)
    elif build:
        cl_ok = sha(client_of(path)) == PROFILES[build]['client_sha256']
        print('LAN patch: off (original build %s; client.dll %s)' % (build, 'original' if cl_ok else 'changed'))
    else:
        print('LAN patch: off (not a supported build: %s)' % sha(path))


def verify(path):
    import capstone
    build, patched = build_of(path)
    P = Prof(build)
    p = Pe(path)
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    for name, rva in (('host call', P.host_call), ('bot call', P.bot_call), ('add-slot call', P.add_slot_call), ('handoff flag', P.handoff_flag)):
        ins = next(md.disasm(p.get(rva, 16), rva))
        print('-- %-14s %08x  %s %s' % (name, ins.address, ins.mnemonic, ins.op_str))
    for name, (rva, code) in sorted(layout(P).items(), key=lambda kv: kv[1][0]):
        print('-- cave %s' % name)
        for ins in md.disasm(p.get(rva, len(code)), rva):
            print('  %08x  %-7s %s' % (ins.address, ins.mnemonic, ins.op_str))
    c = Pe(client_of(path))
    ins = next(md.disasm(c.get(P.cl_name_jump, 6), P.cl_name_jump))
    print('-- client.dll   %08x  %s %s' % (ins.address, ins.mnemonic, ins.op_str))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['status', 'apply', 'seats', 'names', 'restore', 'verify', 'builds', 'friend', 'friend-restore'])
    ap.add_argument('n', nargs='?', type=int)
    ap.add_argument('--dll', default=None)
    ap.add_argument('--seats', type=int, default=None)
    ap.add_argument('--host-name', default=None)
    ap.add_argument('--name', action='append', help='ACCOUNT=NAME (a friend\'s Steam account ID and name)')
    ap.add_argument('--ip', action='append', help='ACCOUNT=a.b.c.d (a friend\'s IPv4, for old builds)')
    ap.add_argument('--bots', type=int, choices=range(4), default=None, help='bot difficulty: 0 easy, 1 medium, 2 challenging, 3 hardcore (= Nightmare, default)')
    a = ap.parse_args()
    path = a.dll or default_dll()
    if a.cmd == 'builds':
        print(' '.join(sorted(PROFILES)))
    elif a.cmd in ('friend', 'friend-restore'):
        # a friend's own copy of an old era: only its networking library changes (no-op for era F)
        b, patched = build_of(path)
        if b is None:
            sys.exit('not a supported build: ' + path)
        if a.cmd == 'friend':
            net_apply(path, b)
            friend_client(path, b)
            print('ready to join (build %s)' % b)
        else:
            ok = net_restore(path, b)
            cpath, good = client_of(path), PROFILES[b]['client_sha256']
            bk = os.path.join(backup_dir(b), 'client.dll')
            if sha(cpath) != good:
                if os.path.exists(bk) and sha(bk) == good:
                    shutil.copy2(bk, cpath); print('restored ' + cpath)
                else:
                    print('no good backup of client.dll'); ok = False
            if not ok:
                sys.exit(1)
    elif a.cmd == 'status':
        status(path)
    elif a.cmd == 'apply':
        apply(path, a.seats if a.seats is not None else (a.n or 0), a.host_name or '', parse_names(a.name), parse_ips(a.ip), a.bots)
    elif a.cmd == 'seats':
        set_values(path, a.n or 0, None, None)
    elif a.cmd == 'names':
        set_values(path, None, a.host_name, parse_names(a.name), parse_ips(a.ip))
    elif a.cmd == 'restore':
        restore(path)
    else:
        verify(path)
