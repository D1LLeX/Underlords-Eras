"""Hero Builder catalog: everything the editor can offer, read from the game data on this PC.

  python -I tools/herobuilder/catalog.py [out catalog.json] [--page single-file.html] [--game "C:\\...\\Underlords"] [--no-images]

Also writes tools/herobuilder/images/ (hero portraits and icons, ability, item and alliance icons as
PNG, decoded from the game's textures with tools/vtex.py; images the final game no longer has come
from the old builds in D:\\Underlords-2019 and D:\\Underlords-2020 when present).

Writes tools/herobuilder/catalog.json and tools/herobuilder/catalog.js; builder.html loads catalog.js,
so opening builder.html gives the editor ready to use. --page also writes a single self-contained
copy of the editor with the catalog inside (for sending one file). All of these hold Valve's data
and are git-ignored. Uses the repo's original_scripts (Valve's final data), the era builder
(eras A-E from history/ and builds/), the game's text files and server.dll (which alliance slots
have effect code). The catalog contains Valve's data: keep it private.
"""
import copy, json, os, re, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import kv3
import era_switch as es
import vpk
import ue_paths

CFG = ue_paths.get()
DEFAULT_GAME = CFG['game']
ERA_IDS = ['A', 'B', 'C', 'D', 'E', 'F']
STAT_FIELDS = es.STAT_FIELDS
UNIT_META = {'abilities', 'extra_abilities', 'keywords', 'draftTier', 'goldCost', 'displayName', 'id',
             'content_enable_group', 'model', 'dota_unit_name', 'texturename', 'soundSet', 'hintWords',
             'projectile_model', 'projectile_speed', 'model_scale', 'healthBarOffset'}
ABIL_META = {'id', 'maxLevel', 'castAnimation', 'animationlength', 'precache', 'castPoint', 'manaCost',
             'cooldown', 'targetType', 'aiType'}
ITEM_META = {'id', 'displayName', 'description', 'tier', 'type', 'icon', 'precache', 'content_enable_group',
             'disabled', 'global', 'max_allowed', 'unitName', 'unitCount', 'stealable'}


# ------------------------------------------------------------------ text files
def read_kv_text(path):
    """Flat "key" "value" pairs from a Valve localization file (any nesting)."""
    raw = open(path, 'rb').read()
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff'):
        t = raw.decode('utf-16')
    else:
        t = raw.decode('utf-8-sig', 'replace')
    out = {}
    for m in re.finditer(r'"((?:[^"\\\n]|\\.)+)"[ \t]+"((?:[^"\\]|\\.)*)"', t):
        out.setdefault(m.group(1).lower(), m.group(2).replace('\\"', '"').replace('\\n', '\n'))
    return out


def load_texts(game):
    texts = {}
    loc = CFG['orig_loc']
    if not os.path.exists(loc):
        loc = os.path.join(game, 'game', 'dac', 'panorama', 'localization', 'dac_english.txt')
    texts.update(read_kv_text(loc))
    pak = os.path.join(game, 'game', 'dac', 'pak01_dir.vpk')
    with tempfile.TemporaryDirectory() as tmp:
        vpk.extract(pak, tmp, r'^resource/localization/(dac_abilities|items)_english\.txt$')
        for n in ('dac_abilities_english.txt', 'items_english.txt'):
            p = os.path.join(tmp, 'resource', 'localization', n)
            if os.path.exists(p):
                for k, v in read_kv_text(p).items():
                    texts.setdefault(k, v)
    return texts


def text(texts, key):
    if not key:
        return None
    return texts.get(key.lstrip('#').lower())


# ------------------------------------------------------------------ game code
def synergy_classes(game):
    """Alliance slots with their own effect class in server.dll."""
    dll = os.path.join(game, 'game', 'dac', 'bin', 'win64', 'server.dll')
    data = open(dll, 'rb').read()
    return {m.decode() for m in re.findall(rb'CDAC_Modifier_Synergy_([A-Za-z]+)(?=@@|\x00)', data)}


# ------------------------------------------------------------------ helpers
def first_ability(u):
    ab = u.get('abilities') or []
    return ab[0] if ab else None


def params(entry, meta):
    return {k: v for k, v in entry.items() if k not in meta and isinstance(v, (int, float, list)) and not isinstance(v, bool)
            and (not isinstance(v, list) or all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v))}


def era_view(era, out):
    units, syn, abil, items, waves = (out[k] for k in es.KINDS)
    heroes = {}
    for k, u in units.items():
        if not es.is_draftable(k, u):
            continue
        heroes[k] = {
            'enabled': es.is_active_hero(k, u),
            'tier': u.get('draftTier'), 'cost': u.get('goldCost', u.get('draftTier')),
            'alliances': u.get('keywords', '').split(),
            'abilities': list(u.get('abilities') or []),
            'stats': {f: copy.deepcopy(u[f]) for f in STAT_FIELDS if f in u},
        }
    alliances = {k: {'thresholds': [l.get('unitcount') for l in v.get('levels', [])],
                     'values': params(v, es.SYN_META)}
                  for k, v in syn.items() if isinstance(v, dict)}
    pool = {k: {'tier': v.get('tier'), 'type': v.get('type'), 'values': params(v, ITEM_META)}
            for k, v in items.items() if isinstance(v, dict) and v.get('content_enable_group') != es.ROTATION
            and not v.get('disabled')}
    used_abil = {a for h in heroes.values() if h['enabled'] for a in h['abilities']}
    abilities = {a: params(abil[a], ABIL_META) for a in used_abil if a in abil}
    loot = {k: v.get('rewardTiers') for k, v in waves.items() if isinstance(v, dict) and 'rewardTiers' in v}
    return {'heroes': heroes, 'alliances': alliances, 'items': pool, 'abilities': abilities, 'loot': loot}


def build_catalog(game):
    texts = load_texts(game)
    classes = synergy_classes(game)
    final = {k: es.merged(kv3.load(os.path.join(CFG['orig_scripts'], k + '.vdacdefs_c'))) for k in es.KINDS}
    cat = {'format': 'underlords-hero-builder-catalog', 'version': 1, 'eras': {}, 'era_info': {}}

    # eras (baselines)
    era_items_all, era_outs = {}, {}
    for era in ERA_IDS:
        try:
            out, rep, cur = es.build(era)
        except FileNotFoundError as e:      # launcher: era build not installed on this PC
            print('skipping era %s: %s' % (era, e), flush=True)
            continue
        print('era %s ready' % era, flush=True)
        era_outs[era] = out
        cat['eras'][era] = era_view(era, out)
        cat['era_info'][era] = {'name': es.ERAS[era]['name'], 'dates': es.ERAS[era]['dates']}
        for k, v in out['items'].items():
            if isinstance(v, dict):
                era_items_all.setdefault(k, v)
    # heroes (everything draftable in any era is already in the final data)
    heroes = {}
    for k, u in final['units'].items():
        if not es.is_draftable(k, u):
            continue
        heroes[k] = {
            'name': text(texts, u.get('displayName')) or k,
            'dota_unit_name': u.get('dota_unit_name'), 'model': u.get('model'),
            'abilities': list(u.get('abilities') or []),
            'eras': [e for e in cat['eras'] if cat['eras'][e]['heroes'].get(k, {}).get('enabled')],
        }
    cat['heroes'] = heroes

    # abilities: every hero ability in any era
    abilities = {}
    owners = {}
    for k, h in heroes.items():
        for a in h['abilities']:
            owners.setdefault(a, []).append(k)
    for era in cat['eras']:
        for h in cat['eras'][era]['heroes'].values():
            for a in h['abilities']:
                owners.setdefault(a, [])
    for a in sorted(owners):
        e = final['abilities'].get(a)
        if not isinstance(e, dict):
            continue
        abilities[a] = {
            'name': text(texts, 'dac_ability_' + a) or a,
            'description': text(texts, 'dac_ability_%s_Description' % a),
            'castAnimation': e.get('castAnimation'),
            'owners': owners[a],
            'values': params(e, ABIL_META),
        }
    cat['abilities'] = abilities

    # alliances: the built-in slots
    used_final = {w for k, u in final['units'].items() if es.is_active_hero(k, u) for w in u.get('keywords', '').split()}
    alliances = {}
    for k, v in final['synergies'].items():
        if not isinstance(v, dict):
            continue
        has_class = k in classes
        used = k.lower() in used_final
        usable = (has_class or used) and k != 'Wisp'
        reason = None
        if k == 'Wisp':
            reason = 'Io: only copies the alliances of the Io hero\'s tether partner'
        elif not usable:
            reason = 'no effect code of its own in the game'
        alliances[k] = {
            'keyword': k.lower(), 'name': text(texts, 'DAC_Synergy_' + k) or k,
            'description': text(texts, 'DAC_Synergy_Desc_' + k), 'type': v.get('type'),
            'color': v.get('color'), 'usable': usable, 'unusable_reason': reason,
            'used_in_final': used,
        }
    cat['alliances'] = alliances

    # items: final items plus every 2019 item the era builder knows
    items = {}
    for k, v in era_items_all.items():
        no_code = k in es.NO_CODE_ITEMS or v.get('type') in es.NO_CODE_ITEM_TYPES
        items[k] = {
            'name': text(texts, v.get('displayName')) or k,
            'description': text(texts, v.get('description')),
            'type': v.get('type'), 'tier': v.get('tier'), 'icon': v.get('icon'),
            'usable': not no_code, 'eras': [e for e in cat['eras'] if k in cat['eras'][e]['items']],
            'in_final': k in final['items'],
        }
    cat['items'] = items
    cat['waves'] = {k: v.get('round') for k, v in final['waves'].items() if isinstance(v, dict)}
    # item values per era for every item that exists in that era's data (pool or not)
    for era, out in era_outs.items():
        cat['eras'][era]['item_values'] = {k: {'tier': v.get('tier'), 'values': params(v, ITEM_META)}
                                           for k, v in out['items'].items() if isinstance(v, dict)}
    cat['stat_fields'] = STAT_FIELDS
    cat['mode'] = 'launcher' if CFG['launcher'] else 'repo'
    return cat


OLD_BUILDS = CFG['image_builds']
IMG_RX = re.compile(r'^panorama/images/(heroes/portraits|heroes/icons|heroes/spellicons|items|synergyicons)/([^/]+?)_(?:png|psd|tga)\.vtex_c$')


def _image_sources(game, old_builds):
    """{(folder, name): (pak path, file)}: the final game first, then old builds (newest first)."""
    import glob
    paks = [os.path.join(game, 'game', 'dac', 'pak01_dir.vpk')]
    for pat in old_builds:
        paks += sorted(glob.glob(os.path.join(pat, 'game', 'dac', 'pak01_dir.vpk')), reverse=True)
    src = {}
    for pak in paks:
        try:
            ents = vpk.read_dir(pak)
        except (OSError, ValueError):
            continue
        for n in ents:
            m = IMG_RX.match(n)
            if m:
                src.setdefault((m.group(1), m.group(2).lower()), (pak, n))
    return src


def export_images(cat, game, out_dir, old_builds=OLD_BUILDS):
    """PNG images for the editor in out_dir (images/...); returns cat['images'] with relative paths."""
    import shutil, vtex
    src = _image_sources(game, old_builds)
    want = {}   # (kind, key) -> list of (folder, name) candidates

    def strip(k):
        return re.sub(r'_(new|rot\d+|old)$', '', k)
    for k, h in cat['heroes'].items():
        u = (h.get('dota_unit_name') or '').lower()
        want[('heroes', k)] = [('heroes/portraits', u)]
        want[('hero_icons', k)] = [('heroes/icons', u)]
    for a in cat['abilities']:
        want[('abilities', a)] = [('heroes/spellicons', a.lower())] + ([('heroes/spellicons', '3star')] if a.endswith('_3star') else [])
    for k, it in cat['items'].items():
        names = [n for n in (it.get('icon'), k, strip(k)) if n]
        want[('items', k)] = [('items', n.lower()) for n in names]
    for k, al in cat['alliances'].items():
        # some slots show under another name (slot Ogre = Blood-Bound, Dwarf = Deadeye); their icon follows the name
        want[('alliances', k)] = [('synergyicons', al['keyword']), ('synergyicons', re.sub(r'[^a-z]', '', (al['name'] or '').lower()))]
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    images, by_pak, missing = {}, {}, []
    for (kind, key), cands in want.items():
        hit = next((src[c] for c in cands if c in src), None)
        if not hit:
            missing.append('%s/%s' % (kind, key)); continue
        by_pak.setdefault(hit[0], {}).setdefault(hit[1], []).append((kind, key))
    with tempfile.TemporaryDirectory() as tmp:
        for pak, files in by_pak.items():
            rx = '^(' + '|'.join(re.escape(f) for f in files) + ')$'
            vpk.extract(pak, tmp, rx)
            for f, uses in files.items():
                # the editor shows icons at 16-36 px and portraits at up to 96x128: 128 px is plenty
                png = vtex.to_png(open(os.path.join(tmp, *f.split('/')), 'rb').read(), max_side=128)
                for kind, key in uses:
                    rel = 'images/%s/%s.png' % (kind, key)
                    p = os.path.join(out_dir, kind, key + '.png')
                    os.makedirs(os.path.dirname(p), exist_ok=True)
                    open(p, 'wb').write(png)
                    images.setdefault(kind, {})[key] = rel
    return images, missing


OUT_DIR = CFG['out']
DEFAULT_OUT = os.path.join(OUT_DIR, 'catalog.json')
PLACEHOLDER = '/*CATALOG*/'


def write_js(cat, path):
    """catalog.js next to builder.html: the page loads it with a <script> tag, so it opens ready to use."""
    data = json.dumps(cat, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('// Made by catalog.py from the game on this PC. Valve data: keep private.\nwindow.HB_CATALOG = ')
        f.write(data)
        f.write(';\n')


def write_page(cat, page, template=os.path.join(HERE, 'builder.html')):
    """The editor with the catalog built in: open it and start, no file to pick."""
    html = open(template, encoding='utf-8').read()
    if html.count(PLACEHOLDER) != 1:
        raise SystemExit('builder.html has no single %s placeholder' % PLACEHOLDER)
    # '<' escaped so nothing in the data can end the <script> block
    data = json.dumps(cat, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    with open(page, 'w', encoding='utf-8', newline='\n') as f:
        f.write(html.replace(PLACEHOLDER, data))


if __name__ == '__main__':
    a = sys.argv[1:]
    if '-h' in a or '--help' in a:
        print(__doc__); sys.exit(0)
    opt = lambda name, default: a[a.index(name) + 1] if name in a else default
    game = opt('--game', DEFAULT_GAME)
    page = opt('--page', None)
    pos = [x for i, x in enumerate(a) if not x.startswith('--') and (i == 0 or a[i - 1] not in ('--game', '--page'))]
    out = pos[0] if pos else DEFAULT_OUT
    os.makedirs(OUT_DIR, exist_ok=True)
    cat = build_catalog(game)
    if '--no-images' not in a:
        print('making images...', flush=True)
        cat['images'], missing = export_images(cat, game, os.path.join(OUT_DIR, 'images'))
        print('images: %s -> %s' % (', '.join('%d %s' % (len(v), k) for k, v in cat['images'].items()),
                                     os.path.join(OUT_DIR, 'images')))
        if missing:
            print('no image found for %d: %s' % (len(missing), ', '.join(missing)))
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(cat, f, ensure_ascii=False, separators=(',', ':'))
    js = os.path.join(OUT_DIR, 'catalog.js')
    write_js(cat, js)
    if os.path.normcase(os.path.abspath(OUT_DIR)) != os.path.normcase(HERE):   # launcher: the editor goes next to its catalog
        import shutil
        shutil.copyfile(os.path.join(HERE, 'builder.html'), os.path.join(OUT_DIR, 'builder.html'))
    print('builder.html will open with this catalog (%s)' % js)
    if page:
        write_page(cat, page)
        print('single-file editor with the catalog built in -> %s' % page)
    a = [out]
    print('catalog: %d heroes, %d abilities, %d alliance slots (%d usable), %d items, eras %s -> %s' % (
        len(cat['heroes']), len(cat['abilities']), len(cat['alliances']),
        sum(1 for v in cat['alliances'].values() if v['usable']), len(cat['items']), ''.join(cat['eras']), a[0]))
