"""Hero Builder: turn a build file into game files, install it, or restore the original game.

  python -I tools/herobuilder/apply.py check   <build.json>
  python -I tools/herobuilder/apply.py stage   <build.json> <out dir>
  python -I tools/herobuilder/apply.py install <build.json> [--game DIR]
  python -I tools/herobuilder/apply.py restore [--game DIR]
  python -I tools/herobuilder/apply.py status  [--game DIR]
  python -I tools/herobuilder/apply.py backup  [--game DIR]      (launcher: copy the untouched game files)

Inputs come from tools/ue_paths.py: this repo's original_scripts, original_localization and
original_gameinfo, or (launcher) a backup made from the player's own game by `backup`.
Build file format: docs/hero-builder.md. Close the game before install/restore.
"""
import copy, hashlib, json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import kv3
import era_switch as es
import vpk
import ue_paths

CFG = ue_paths.get()
DEFAULT_GAME = CFG['game']
ORIG_SCRIPTS = CFG['orig_scripts']
ORIG_LOC = CFG['orig_loc']
ORIG_GAMEINFO = CFG['orig_gameinfo']
ASSETS_2019 = CFG['hero_assets']          # Sniper, Techies, Timbersaw and Tinker models for eras A-D
HERO_FILES = os.path.join(HERE, 'hero_files.json')
MANIFEST = 'underlords-build-installed.json'
KEY_RX = re.compile(r'^[a-z][a-z0-9_]{2,40}$')
# tags allowed in a build's names and descriptions: the formatting the game's own text uses; any other (img, a, ...)
# is dropped, so a build from a friend can't make the game load outside content
TAG_RX = re.compile(r'<[^<>]*>')
SAFE_TAG_RX = re.compile(r"</?(i|b|u|br)\s*/?>|<span class='[A-Za-z]+'>|</span>", re.I)
GENERIC_CASTS = {'ACT_DOTA_CAST_ABILITY_%d' % i for i in range(1, 7)}


class BuildError(Exception):
    pass


def sha(p):
    return hashlib.sha256(open(p, 'rb').read()).hexdigest()


def game_running():
    try:
        out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq underlords.exe', '/NH'],
                             capture_output=True, text=True).stdout
        return 'underlords.exe' in out.lower()
    except OSError:
        return False


# ------------------------------------------------------------------ build
def load_build(path):
    b = json.load(open(path, encoding='utf-8-sig'))
    if b.get('format') != 'underlords-era-build' or b.get('version') != 1:
        raise BuildError('not a version-1 Underlords era build file')
    if b.get('base') not in es.ERAS:
        raise BuildError('base must be one of A-F')
    return b


def build(b):
    """Returns (data {kind: entries}, texts {key: text}, ability_texts {key: text},
    icon_copies [(from dota_unit_name, to dota_unit_name)], problems {'errors': [], 'warnings': []})."""
    out, rep, cur = es.build(b['base'])
    units, syn, abil, items, waves = (out[k] for k in es.KINDS)
    errors, warnings = [], []
    texts, ability_texts, icons = {}, {}, []
    syn_lower = {k.lower(): k for k in syn if isinstance(syn[k], dict)}

    def check_alliances(owner, kws):
        for kw in kws:
            slot = syn_lower.get(kw.lower())
            if not slot:
                errors.append('%s: unknown alliance "%s"' % (owner, kw))
            elif slot == 'Wisp':
                warnings.append('%s: the Io alliance only works with the Io hero\'s tether' % owner)

    def apply_common(key, u, spec, model_hero):
        if 'tier' in spec:
            if spec['tier'] not in (1, 2, 3, 4, 5):
                errors.append('%s: tier must be 1-5' % key)
            u['draftTier'] = spec['tier']
        if 'cost' in spec:
            if not isinstance(spec['cost'], int) or not 1 <= spec['cost'] <= 10:
                errors.append('%s: cost must be 1-10' % key)
            u['goldCost'] = spec['cost']
        if 'alliances' in spec:
            check_alliances(key, spec['alliances'])
            u['keywords'] = ' '.join(a.lower() for a in spec['alliances'])
        if 'ability' in spec:
            a = spec['ability']
            if a not in abil:
                errors.append('%s: unknown ability "%s"' % (key, a))
            else:
                ab = list(u.get('abilities') or [])
                u['abilities'] = [a] + ab[1:] if ab else [a]
                cast = abil[a].get('castAnimation')
                own_casts = {abil[x].get('castAnimation') for x in model_hero.get('abilities', []) if x in abil}
                if cast and cast not in own_casts:
                    if cast in GENERIC_CASTS:
                        warnings.append('%s: %s uses %s, which this model\'s own abilities don\'t use; it may cast without an animation' % (key, a, cast))
                    else:
                        warnings.append('%s: %s needs a special animation (%s) this model doesn\'t have; it will cast without one' % (key, a, cast))
        for f, v in (spec.get('stats') or {}).items():
            if f not in es.STAT_FIELDS:
                errors.append('%s: unknown stat "%s"' % (key, f))
            else:
                u[f] = copy.deepcopy(v)

    # existing heroes
    for key, spec in (b.get('heroes') or {}).items():
        u = units.get(key)
        if not es.is_draftable(key, u or {}):
            errors.append('hero "%s" doesn\'t exist' % key); continue
        if 'enabled' in spec:
            if spec['enabled']:
                u.pop('content_enable_group', None)
            else:
                u['content_enable_group'] = es.ROTATION
        apply_common(key, u, spec, units[key])
        if spec.get('name'):
            texts[u['displayName'].lstrip('#')] = spec['name']

    # new heroes
    next_id = max(v.get('id', 0) for v in units.values() if isinstance(v, dict)) + 1
    for key, spec in (b.get('new_heroes') or {}).items():
        if not KEY_RX.match(key) or key in units:
            errors.append('new hero key "%s" must be new, lower-case letters/digits/_' % key); continue
        src = units.get(spec.get('copy_of'))
        if not es.is_draftable(spec.get('copy_of', ''), src or {}):
            errors.append('%s: copy_of "%s" isn\'t a hero' % (key, spec.get('copy_of'))); continue
        u = copy.deepcopy(src)
        u.pop('content_enable_group', None)
        u['id'] = next_id; next_id += 1
        ident = spec.get('identity', 'own')
        if ident == 'own':
            u['dota_unit_name'] = 'npc_dota_hero_custom_' + key
            icons.append((src['dota_unit_name'], u['dota_unit_name']))
        else:
            other = units.get(ident)
            if not other:
                errors.append('%s: identity "%s" isn\'t a hero' % (key, ident))
            else:
                u['dota_unit_name'] = other['dota_unit_name']
        u['displayName'] = '#dac_hero_name_custom_' + key
        texts['dac_hero_name_custom_' + key] = spec.get('name') or key
        apply_common(key, u, spec, src)
        units[key] = u

    # identity clashes (heroes that would combine for upgrades)
    by_ident = {}
    for k, u in units.items():
        if es.is_active_hero(k, u):
            by_ident.setdefault(u.get('dota_unit_name'), []).append(k)
    for ident, ks in by_ident.items():
        if len(ks) > 1:
            warnings.append('these heroes share an identity and will combine for upgrades: ' + ', '.join(sorted(ks)))

    # alliances
    for slot, spec in (b.get('alliances') or {}).items():
        s = syn.get(slot)
        if not isinstance(s, dict):
            errors.append('alliance slot "%s" doesn\'t exist' % slot); continue
        if 'thresholds' in spec:
            th = spec['thresholds']
            if len(th) != len(s.get('levels', [])) or any(not isinstance(x, int) or x < 1 for x in th):
                errors.append('%s: thresholds must be %d whole numbers' % (slot, len(s.get('levels', []))))
            else:
                for lvl, n in zip(s['levels'], th):
                    lvl['unitcount'] = n
        for p, v in (spec.get('values') or {}).items():
            if p not in s or p in es.SYN_META:
                errors.append('%s: unknown value "%s"' % (slot, p))
            else:
                s[p] = copy.deepcopy(v)
        if spec.get('name'):
            texts['DAC_Synergy_' + slot] = spec['name']
        if spec.get('description'):
            texts['DAC_Synergy_Desc_' + slot] = spec['description']

    # abilities
    for a, spec in (b.get('abilities') or {}).items():
        e = abil.get(a)
        if not isinstance(e, dict):
            errors.append('ability "%s" doesn\'t exist' % a); continue
        for p, v in (spec.get('values') or {}).items():
            if p not in e:
                errors.append('%s: unknown value "%s"' % (a, p))
            else:
                e[p] = copy.deepcopy(v)
        if spec.get('name'):
            ability_texts['dac_ability_' + a] = spec['name']
        if spec.get('description'):
            ability_texts['dac_ability_%s_Description' % a] = spec['description']

    # items
    it = b.get('items') or {}
    if it.get('pool') is not None:
        pool = set(it['pool'])
        for k in pool - set(items):
            errors.append('item "%s" isn\'t available in base era %s' % (k, b['base']))
        for k, v in items.items():
            if not isinstance(v, dict):
                continue
            if k in pool:
                v.pop('content_enable_group', None); v.pop('disabled', None)
            else:
                v['content_enable_group'] = es.ROTATION
    for k, spec in (it.get('edits') or {}).items():
        v = items.get(k)
        if not isinstance(v, dict):
            errors.append('item "%s" doesn\'t exist' % k); continue
        if 'tier' in spec:
            v['tier'] = spec['tier']
        for p, val in (spec.get('values') or {}).items():
            if p not in v:
                errors.append('%s: unknown value "%s"' % (k, p))
            else:
                v[p] = copy.deepcopy(val)
        if spec.get('name'):
            texts[v['displayName'].lstrip('#')] = spec['name']

    # loot
    for w, odds in (b.get('loot') or {}).items():
        if w not in waves or not isinstance(waves[w], dict):
            errors.append('loot: unknown creep round "%s"' % w); continue
        if len(odds) != 5 or sum(odds) != 100:
            errors.append('loot %s: five tier odds that add up to 100' % w); continue
        waves[w]['rewardTiers'] = list(odds)

    # alliances with too few heroes to ever activate
    members = {}
    for k, u in units.items():
        if es.is_active_hero(k, u):
            for kw in u.get('keywords', '').split():
                members.setdefault(kw, set()).add(k)
    for kw, ks in members.items():
        s = syn.get(syn_lower.get(kw, ''), {})
        lv = [l.get('unitcount', 0) for l in s.get('levels', [])]
        if lv and len(ks) < min(lv):
            warnings.append('alliance %s has %d hero(es) but needs %d to activate' % (syn_lower.get(kw, kw), len(ks), min(lv)))

    data = {'units': units, 'synergies': syn, 'abilities': abil, 'items': items, 'waves': waves}
    return data, texts, ability_texts, icons, {'errors': errors, 'warnings': warnings}


# ------------------------------------------------------------------ files
def set_kv_text(t, key, value, nl, anchor):
    # build files come from friends: keep their names and descriptions to plain text on one line. A quote or a
    # trailing backslash would break the localization file, and the game shows some text as HTML (<img ...>).
    value = value.replace('"', "'").replace('\\', '/').replace('\r', ' ').replace('\n', ' ')
    value = TAG_RX.sub(lambda m: m.group(0) if SAFE_TAG_RX.fullmatch(m.group(0)) else '', value)
    rx = re.compile(r'("%s"\s+)"(?:[^"\\]|\\.)*"' % re.escape(key), re.I)
    if rx.search(t):
        return rx.sub(lambda m: m.group(1) + '"%s"' % value, t, count=1)
    i = t.index(anchor)
    return t[:i] + '"%s"\t\t"%s"%s\t' % (key, value, nl) + t[i:]


def stage(b, out_dir, game):
    data, texts, ability_texts, icons, problems = build(b)
    if problems['errors']:
        return problems
    os.makedirs(out_dir, exist_ok=True)
    scripts = os.path.join(out_dir, 'game', 'dac', 'scripts')
    os.makedirs(scripts, exist_ok=True)
    for kind, entries in data.items():
        tpl = os.path.join(ORIG_SCRIPTS, kind + '.vdacdefs_c')
        orig = kv3.load(tpl)
        orig['set_base'] = entries
        if 'set_balance' in orig:
            orig['set_balance'] = copy.deepcopy(entries)
        kv3.save(orig, tpl, os.path.join(scripts, kind + '.vdacdefs_c'))

    # names in the loose dac_english.txt
    t = open(ORIG_LOC, encoding='utf-8-sig', newline='').read()
    nl = '\r\n' if '\r\n' in t else '\n'
    for k, v in texts.items():
        t = set_kv_text(t, k, v, nl, '"dac_hero_name_axe"')
    loc_dir = os.path.join(out_dir, 'game', 'dac', 'panorama', 'localization')
    os.makedirs(loc_dir, exist_ok=True)
    open(os.path.join(loc_dir, 'dac_english.txt'), 'w', encoding='utf-8-sig', newline='').write(t)

    mods = os.path.join(out_dir, 'game', 'dac_mods')
    os.makedirs(mods, exist_ok=True)
    pak = os.path.join(game, 'game', 'dac', 'pak01_dir.vpk')
    with tempfile.TemporaryDirectory() as tmp:
        if ability_texts:   # ability text lives in pak01: override with our own VPK ahead of it
            vpk.extract(pak, tmp, r'^resource/localization/dac_abilities_english\.txt$')
            p = os.path.join(tmp, 'resource', 'localization', 'dac_abilities_english.txt')
            a = open(p, encoding='utf-8-sig', newline='').read()
            anl = '\r\n' if '\r\n' in a else '\n'
            first = re.search(r'"dac_ability_[^"]+"', a).group(0)
            for k, v in ability_texts.items():
                a = set_kv_text(a, k, v, anl, first)
            src = os.path.join(tmp, 'vpk_src', 'resource', 'localization')
            os.makedirs(src, exist_ok=True)
            open(os.path.join(src, 'dac_abilities_english.txt'), 'w', encoding='utf-8-sig', newline='').write(a)
            vpk.pack(os.path.join(tmp, 'vpk_src'), os.path.join(mods, 'pak01_dir.vpk'))
        if icons:          # new heroes' icons and portraits: copies of the original hero's
            pattern = '|'.join(re.escape(f) for f, _ in icons)
            vpk.extract(pak, os.path.join(tmp, 'img'), r'^panorama/images/heroes/(icons|portraits|portraits_wide)/(%s)_png\.vtex_c$' % pattern)
            for f, to in icons:
                for kind in ('icons', 'portraits', 'portraits_wide'):
                    s = os.path.join(tmp, 'img', 'panorama', 'images', 'heroes', kind, f + '_png.vtex_c')
                    if os.path.exists(s):
                        d = os.path.join(mods, 'panorama', 'images', 'heroes', kind, to + '_png.vtex_c')
                        os.makedirs(os.path.dirname(d), exist_ok=True)
                        shutil.copyfile(s, d)

    # eras A-D: the 2019 hero models (removed from the final game) as loose files in dac_mods
    if b['base'] in 'ABCD':
        src = hero_assets()
        if src:
            for root, _, fs in os.walk(src):
                for f in fs:
                    s = os.path.join(root, f)
                    d = os.path.join(mods, os.path.relpath(s, src))
                    os.makedirs(os.path.dirname(d), exist_ok=True)
                    shutil.copyfile(s, d)
        else:
            problems['warnings'].append('the 2019 models of Sniper, Techies, Timbersaw and Tinker are missing '
                                        '(install era D or the Season 1 beta in the launcher); those heroes will be invisible')

    # gameinfo.gi: our folder first (only needed when dac_mods has content)
    g = open(ORIG_GAMEINFO, encoding='utf-8', newline='').read()
    gnl = '\r\n' if '\r\n' in g else '\n'
    anchor = '\t\t\tGame_LowViolence\tdac_lv'
    if anchor not in g:
        raise BuildError('gameinfo.gi: unexpected layout')
    g = g.replace(anchor, '\t\t\t// Underlords Mod Hero Builder: override folder, searched before pak01' + gnl
                  + '\t\t\tGame_NonTools\t\tdac_mods' + gnl + gnl + anchor, 1)
    open(os.path.join(out_dir, 'game', 'dac', 'gameinfo.gi'), 'w', encoding='utf-8', newline='').write(g)
    return problems


def hero_assets():
    """Folder with the 2019 hero files, or None. Launcher: extracted once from an installed era D or
    Season 1 beta build (same files, checked 2026-12-02; era D lacks two buff icons)."""
    d = ASSETS_2019
    if d and os.path.isdir(d) and os.listdir(d):
        return d
    if not d or not CFG['hero_asset_builds']:
        return None
    names = json.load(open(HERO_FILES, encoding='utf-8'))
    rx = '^(' + '|'.join(re.escape(n) for n in names) + ')$'
    for build_root in CFG['hero_asset_builds']:
        pak = os.path.join(build_root, 'game', 'dac', 'pak01_dir.vpk')
        if os.path.exists(pak):
            tmp = d + '.tmp'
            shutil.rmtree(tmp, ignore_errors=True)
            done, missing = vpk.extract(pak, tmp, rx)
            if len(done) >= len(names) - 2 and not missing:
                shutil.rmtree(d, ignore_errors=True)
                os.replace(tmp, d)
                return d
            shutil.rmtree(tmp, ignore_errors=True)
    return None


def game_files(game):
    dac = os.path.join(game, 'game', 'dac')
    return ({n: os.path.join(dac, 'scripts', n) for n in ue_paths.FINAL_SCRIPTS},
            os.path.join(dac, 'panorama', 'localization', 'dac_english.txt'), os.path.join(dac, 'gameinfo.gi'))


def originals_problem():
    """None if the backup of the original files is complete and correct, else what's wrong."""
    want = [(os.path.join(ORIG_SCRIPTS, n), h) for n, h in ue_paths.FINAL_SCRIPTS.items()]
    want += [(ORIG_LOC, ue_paths.FINAL_LOCALIZATION), (ORIG_GAMEINFO, ue_paths.FINAL_GAMEINFO)]
    for p, h in want:
        try:
            if sha(p) != h:
                return '%s is different' % os.path.basename(p)
        except OSError as e:
            return '%s can\'t be read (%s)' % (os.path.basename(p), e.strerror or e)
    return None


def originals_ok():
    return originals_problem() is None


def backup(game):
    """Copy the untouched game files to the originals folder (launcher; the repo has them already)."""
    problem = originals_problem()
    if problem is None:
        return 'the original game files are already backed up (%s)' % CFG['originals']
    print('no complete backup yet in %s: %s' % (CFG['originals'], problem), flush=True)
    scripts, loc, gi = game_files(game)
    bad = [n for n, p in scripts.items() if not os.path.exists(p) or sha(p) != ue_paths.FINAL_SCRIPTS[n]]
    if not os.path.exists(loc) or sha(loc) != ue_paths.FINAL_LOCALIZATION:
        bad.append('dac_english.txt')
    if not os.path.exists(gi) or sha(gi) != ue_paths.FINAL_GAMEINFO:
        bad.append('gameinfo.gi')
    if bad:
        raise BuildError('your Dota Underlords files are not the original ones (%s). In Steam, right-click '
                         'Dota Underlords > Properties > Installed Files > Verify integrity of game files, then try again'
                         % ', '.join(bad))
    os.makedirs(ORIG_SCRIPTS, exist_ok=True)
    with open(os.path.join(ORIG_SCRIPTS, 'SHA256SUMS.txt'), 'w', encoding='ascii', newline='\n') as f:
        for n, p in scripts.items():
            shutil.copyfile(p, os.path.join(ORIG_SCRIPTS, n))
            f.write('%s *%s\n' % (ue_paths.FINAL_SCRIPTS[n], n))
    for src, dst in ((loc, ORIG_LOC), (gi, ORIG_GAMEINFO)):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
    if not originals_ok():
        raise BuildError('backup check failed')
    return 'backed up the original game files to ' + CFG['originals']


def restore(game):
    if CFG['launcher'] and not originals_ok():
        raise BuildError('the backup of the original game files is missing or damaged; verify the game files in Steam instead')
    dac = os.path.join(game, 'game', 'dac')
    for n in os.listdir(ORIG_SCRIPTS):
        if n.endswith('.vdacdefs_c'):
            shutil.copyfile(os.path.join(ORIG_SCRIPTS, n), os.path.join(dac, 'scripts', n))
    shutil.copyfile(ORIG_LOC, os.path.join(dac, 'panorama', 'localization', 'dac_english.txt'))
    shutil.copyfile(ORIG_GAMEINFO, os.path.join(dac, 'gameinfo.gi'))
    shutil.rmtree(os.path.join(game, 'game', 'dac_mods'), ignore_errors=True)
    # verify
    sums = dict(l.split(' *', 1)[::-1] if ' *' in l else l.split('  ', 1)[::-1]
                for l in open(os.path.join(ORIG_SCRIPTS, 'SHA256SUMS.txt')).read().split('\n') if l.strip())
    bad = [n for n, h in sums.items() if sha(os.path.join(dac, 'scripts', n.strip())) != h.strip()]
    if sha(os.path.join(dac, 'gameinfo.gi')) != sha(ORIG_GAMEINFO) or \
       sha(os.path.join(dac, 'panorama', 'localization', 'dac_english.txt')) != sha(ORIG_LOC):
        bad.append('gameinfo.gi / dac_english.txt')
    if bad:
        raise BuildError('restore check failed: ' + ', '.join(bad))


def install(b, game, build_path):
    if game_running():
        raise BuildError('close Dota Underlords first')
    with tempfile.TemporaryDirectory() as tmp:
        problems = stage(b, tmp, game)
        if problems['errors']:
            return problems
        restore(game)
        written = []
        try:
            for root, _, fs in os.walk(tmp):
                for f in fs:
                    s = os.path.join(root, f)
                    rel = os.path.relpath(s, tmp)
                    d = os.path.join(game, rel)
                    os.makedirs(os.path.dirname(d), exist_ok=True)
                    shutil.copyfile(s, d)
                    written.append(rel.replace(os.sep, '/'))
            manifest = {'name': b.get('name'), 'author': b.get('author'), 'base': b['base'],
                        'build_file': os.path.abspath(build_path), 'build_sha256': sha(build_path), 'files': sorted(written)}
            # dac_mods only exists when the build has loose files (restored hero models): create it for the manifest
            mods = os.path.join(game, 'game', 'dac_mods')
            os.makedirs(mods, exist_ok=True)
            with open(os.path.join(mods, MANIFEST), 'w', encoding='utf-8') as f:
                json.dump(manifest, f, indent=1)
        except Exception:
            restore(game)       # never leave a half-installed build that looks like the normal game
            raise
    return problems


def status(game):
    m = os.path.join(game, 'game', 'dac_mods', MANIFEST)
    if os.path.exists(m):
        d = json.load(open(m, encoding='utf-8'))
        return 'custom build "%s" (base era %s, by %s)' % (d.get('name'), d.get('base'), d.get('author'))
    return 'no custom build installed: the normal game' + ('' if CFG['launcher'] else ' (see Switch-Era.ps1 -Status for eras)')


def report(problems):
    for e in problems['errors']:
        print('ERROR   ' + e)
    for w in problems['warnings']:
        print('warning ' + w)
    print('%d error(s), %d warning(s)' % (len(problems['errors']), len(problems['warnings'])))


if __name__ == '__main__':
    a = sys.argv[1:]
    game = a[a.index('--game') + 1] if '--game' in a else DEFAULT_GAME
    try:
        if not a:
            print(__doc__); sys.exit(1)
        cmd = a[0]
        if cmd == 'check':
            report(build(load_build(a[1]))[4])
        elif cmd == 'stage':
            p = stage(load_build(a[1]), a[2], game); report(p)
            sys.exit(1 if p['errors'] else 0)
        elif cmd == 'install':
            p = install(load_build(a[1]), game, a[1]); report(p)
            if p['errors']:
                sys.exit(1)
            print('Installed. ' + status(game) + '. Launch with -dac_offline and a normal bot difficulty.')
        elif cmd == 'restore':
            if game_running():
                raise BuildError('close Dota Underlords first')
            restore(game); print('Restored the final game (era F): data, text, gameinfo.gi; dac_mods removed.')
        elif cmd == 'status':
            print(status(game))
        elif cmd == 'backup':
            print(backup(game))
        else:
            print(__doc__); sys.exit(1)
    except BuildError as e:
        print('ERROR: %s' % e); sys.exit(1)
