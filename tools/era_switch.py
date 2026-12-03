"""Build Underlords data files for a historical rotation ("era").

  python -I era_switch.py <era> <out dir> [--roster-only] [--template DIR]
  python -I era_switch.py list

<era> is A-F (see docs/rotations.md). Run from the repo root.
Writes the changed .vdacdefs_c files plus report.md into <out dir>.
Everything not listed in the report comes from the final game data.

Layers (all on unless --roster-only):
  roster     which heroes are in the pool, their tier, cost and alliances
  stats      hero health/damage/armor/attack/mana/speed
  synergies  alliance thresholds and values, where the alliance's parameters
             still match the final game code (reworked alliances keep the final
             definition)
  abilities  ability values, where the ability's parameters still match
  items      item pool and values. Era E uses its own data. Eras A-D add the
             2019 items back as new entries (the game code still has their
             2019 versions, e.g. CDAC_Item_ClaymoreOld for "claymore") and
             switch the final items off. 2019 items whose code is gone
             (NO_CODE_ITEMS, and every "alliance"-type item) are left out.
             Placeable items also get their 2019 unit and ability values.
  loot       item tier odds for each creep round (waves rewardTiers)

The result is written into both set_base and set_balance, so it applies
whichever definition set the game activates.
"""
import copy, glob, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kv3
import ue_paths

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S1_BUILD = 'builds/2020-08-06_1941_8131126445058886469/game/dac/scripts'

ERAS = {
    'A': dict(name='Launch', dates='2019-06-14 .. 2019-07-31', kind='json', cutoff='2019-07-31'),
    'B': dict(name='Alliance rework', dates='2019-08-02 .. 2019-10-23', kind='json', cutoff='2019-10-23'),
    'C': dict(name='Big update', dates='2019-10-24 .. 2019-11-25', kind='json', cutoff='2019-11-25'),
    'D': dict(name='Spirit Brothers', dates='2019-11-26 .. 2020-02-24', kind='json', cutoff='2020-02-24'),
    'E': dict(name='Season 1', dates='2020-02-25 .. 2020-08-26', kind='build', path=S1_BUILD),
    'F': dict(name='Final', dates='2020-08-27 .. end', kind='final'),
}

STAT_FIELDS = ['health', 'damageMin', 'damageMax', 'armor', 'attackRate', 'attackRange',
               'attackAnimationPoint', 'magicResist', 'maxmana', 'movespeed']
SYN_META = {'levels', 'color', 'type', 'precache'}
ROTATION = 'rotation'
KINDS = ('units', 'synergies', 'abilities', 'items', 'waves')

# 2019 items whose effect code is no longer in the final server.dll: neither the
# item name nor a modifier for it appears there (checked 2026-12-02 against
# buildid 12606359). Their effects were hard-coded by name, so an entry in the
# data would do nothing. "alliance"-type items (era A) are also gone: the final
# code has no such item type (EDACItemType has Global/Placeable/Equipment_*).
NO_CODE_ITEMS = {
    'better_units_in_shop', 'additional_unit_cap', 'cheaper_units', 'extra_items',
    'better_items', 'humans_turn_undead', 'prevent_next_life_loss', 'discount_rerolls',
    'extra_damage_per_unit', 'gold_on_defeat', 'free_first_reroll', 'boots_of_speed',
}
NO_CODE_ITEM_TYPES = {'alliance'}
# Units placed by 2019 placeable items, plus what they summon.
PLACEABLE_SUMMONS = {'tombstone': ['tombstone_zombie']}


# ------------------------------------------------------------------ loading
def load_json_lenient(path):
    t = open(path, encoding='utf-8-sig').read()
    # drop // comments, but not inside strings (e.g. "file://{images}/...")
    t = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*', lambda m: m.group(1) or '', t)
    t = re.sub(r',(\s*[}\]])', r'\1', t)
    return json.loads(t)


def merged(data):
    """Effective entries: set_balance over set_base (null clears), or set_normal."""
    if 'set_normal' in data:
        return copy.deepcopy(data['set_normal'])
    base, bal = data['set_base'], data.get('set_balance', {})
    out = {}
    for k in base:
        e = dict(base[k]); e.update(bal.get(k, {}))
        out[k] = {f: v for f, v in e.items() if v is not None}
    for k in bal:
        if k not in base:
            out[k] = {f: v for f, v in bal[k].items() if v is not None}
    return out


def history_file(kind, cutoff):
    files = sorted(glob.glob(os.path.join(ROOT, 'history', kind, '*.json')))
    files = [f for f in files if os.path.basename(f)[:10] <= cutoff]
    return files[-1] if files else None


def build_sources(era, root):
    """An era's data from an installed build of that era (the launcher's downloads): the 2019
    builds keep it as JSON inside pak01, Season 1 as compiled files in game/dac/scripts.
    Checked 2026-12-02: identical to history/ and builds/ for every era."""
    e = ERAS[era]
    if e['kind'] == 'build':
        d = os.path.join(root, 'game', 'dac', 'scripts')
        return {kind: (merged(kv3.load(os.path.join(d, kind + '.vdacdefs_c'))), 'era %s build/%s.vdacdefs_c' % (era, kind))
                for kind in KINDS}
    import vpk
    cache = os.path.join(ue_paths.get()['work'], 'era_data', era)
    if not all(os.path.exists(os.path.join(cache, 'scripts', k + '.json')) for k in KINDS):
        vpk.extract(os.path.join(root, 'game', 'dac', 'pak01_dir.vpk'), cache,
                    r'^scripts/(%s)\.json$' % '|'.join(KINDS))
    return {kind: (load_json_lenient(os.path.join(cache, 'scripts', kind + '.json')), 'era %s build/scripts/%s.json' % (era, kind))
            for kind in KINDS}


def era_sources(era):
    e = ERAS[era]
    if e['kind'] != 'final':
        c = ue_paths.get()
        if era in c['era_builds']:
            return build_sources(era, c['era_builds'][era])
        if c['launcher']:
            raise FileNotFoundError('era %s is not installed (install it in the launcher first)' % era)
    if e['kind'] == 'json':
        src = {}
        for kind in KINDS:
            f = history_file(kind, e['cutoff'])
            src[kind] = (load_json_lenient(f), os.path.relpath(f, ROOT).replace('\\', '/'))
        return src
    if e['kind'] == 'build':
        return {kind: (merged(kv3.load(os.path.join(ROOT, e['path'], kind + '.vdacdefs_c'))),
                       e['path'] + '/' + kind + '.vdacdefs_c')
                for kind in KINDS}
    return None


# ------------------------------------------------------------------ helpers
def is_active_hero(name, u):
    return (isinstance(u, dict) and u.get('draftTier', 0) > 0
            and u.get('content_enable_group') != ROTATION
            and not name.startswith(('neutral', 'wild_')))


def is_draftable(name, u):
    return isinstance(u, dict) and u.get('draftTier', 0) > 0 and not name.startswith(('neutral', 'wild_'))


def params(entry, meta):
    return {k for k in entry if k not in meta}


def same_shape(a, b):
    if isinstance(a, list) != isinstance(b, list):
        return False
    return True


# ------------------------------------------------------------------ build
def build(era, roster_only=False, template=None):
    template = template or ue_paths.get()['orig_scripts']
    cur = {k: merged(kv3.load(os.path.join(template, k + '.vdacdefs_c'))) for k in KINDS}
    out = copy.deepcopy(cur)
    rep = {'era': era, 'kept_units': [], 'kept_syn': [], 'kept_abil': [], 'notes': [],
           'items': {}, 'items_left_out': [], 'loot': {}}
    src = era_sources(era)
    if src is None:  # era F: the final data itself
        rep['notes'].append('Era F is the final game data; files are re-written unchanged.')
        return out, rep, cur
    eu, esyn, eab, eit, ewav = (src[k][0] for k in KINDS)
    rep['sources'] = {k: src[k][1] for k in src}

    # ---- roster
    era_active = {k: v for k, v in eu.items() if is_active_hero(k, v)}
    missing = sorted(set(era_active) - set(out['units']))
    if missing:
        rep['notes'].append('Era heroes not in the current data (skipped): ' + ', '.join(missing))
    syn_by_lower = {k.lower(): k for k in out['synergies']}
    for name, u in out['units'].items():
        if name in era_active:
            e = era_active[name]
            u['draftTier'] = e['draftTier']
            u['goldCost'] = e.get('goldCost', e['draftTier'])
            u['keywords'] = e.get('keywords', u.get('keywords', ''))
            u.pop('content_enable_group', None)
        elif is_draftable(name, u):
            u['content_enable_group'] = ROTATION
    # summons that are switched off with their hero (e.g. techies_bomb_unit)
    for name, u in out['units'].items():
        if u.get('draftTier', 0) == 0 and u.get('content_enable_group') == ROTATION:
            owner = next((h for h in era_active if name.startswith(h + '_')), None)
            if owner:
                u.pop('content_enable_group', None)
    for name in era_active:
        if name not in out['units']:
            continue
        for kw in out['units'][name].get('keywords', '').split():
            if kw not in syn_by_lower:
                rep['notes'].append(f'{name}: alliance "{kw}" has no definition')

    if roster_only:
        rep['notes'].append('Roster only: stats, alliances, abilities and items are the final values.')
        return out, rep, cur

    # ---- hero stats and ability lists
    for name, e in era_active.items():
        u = out['units'].get(name)
        if not u:
            continue
        for f in STAT_FIELDS:
            if f in e:
                u[f] = copy.deepcopy(e[f])
        ab = e.get('abilities')
        if ab and ab != u.get('abilities'):
            if all(a in out['abilities'] for a in ab):
                u['abilities'] = list(ab)
            else:
                rep['kept_units'].append(f'{name}: era abilities {ab} not all in current data; kept {u.get("abilities")}')

    # ---- synergies used by the era roster
    used = {kw for v in era_active.values() for kw in v.get('keywords', '').split()}
    esyn_by_lower = {k.lower(): k for k in esyn if isinstance(esyn[k], dict)}
    for kw in sorted(used):
        ck, ek = syn_by_lower.get(kw), esyn_by_lower.get(kw)
        if not ck or not ek:
            continue
        c, e = out['synergies'][ck], esyn[ek]
        ep, cp = params(e, SYN_META), params(c, SYN_META)
        if ep - cp or any(not same_shape(e[k], c[k]) for k in ep):
            rep['kept_syn'].append(f'{ck}: reworked later (era params {sorted(ep)}, final {sorted(cp)}); final definition kept')
            continue
        cur_levels = {l.get('id'): l for l in c.get('levels', [])}
        new_levels = []
        for l in e.get('levels', []):
            nl = dict(cur_levels.get(l.get('id'), {})); nl.update(l)
            new_levels.append(nl)
        c['levels'] = new_levels
        for k in ep:
            c[k] = copy.deepcopy(e[k])
        if 'type' in e:
            c['type'] = e['type']

    # ---- abilities of the era roster
    for name, e in era_active.items():
        for a in e.get('abilities', []) + e.get('extra_abilities', []):
            if a not in eab or a not in out['abilities']:
                continue
            ea, ca = eab[a], out['abilities'][a]
            if not isinstance(ea, dict):
                continue
            extra = set(ea) - set(ca)
            if extra:
                rep['kept_abil'].append(f'{a}: era has {sorted(extra)} which the final code doesn\'t use; final values kept')
                continue
            for k, v in ea.items():
                ca[k] = copy.deepcopy(v)

    # ---- items
    era_items = {k: v for k, v in eit.items() if isinstance(v, dict) and not v.get('disabled')
                 and v.get('content_enable_group') != ROTATION}
    if ERAS[era]['kind'] == 'build':
        # era E: same item system as the final game; its items are all still in the data
        missing = sorted(set(era_items) - set(out['items']))
        if missing:
            rep['notes'].append('Era items not in the current data (left out): ' + ', '.join(missing))
        for name, it in out['items'].items():
            if name in era_items:
                e = era_items[name]
                if not (set(e) - set(it)):
                    for k, v in e.items():
                        it[k] = copy.deepcopy(v)
                it.pop('content_enable_group', None)
            else:
                it['content_enable_group'] = ROTATION
    else:
        # eras A-D: the 2019 items come back as new entries next to the final ones
        ids = {v.get('id') for v in out['items'].values()}
        for name, it in out['items'].items():
            if name not in era_items:
                it['content_enable_group'] = ROTATION
        for name, e in sorted(era_items.items()):
            if name in NO_CODE_ITEMS or e.get('type') in NO_CODE_ITEM_TYPES:
                rep['items_left_out'].append(f'{name} ({e.get("type")}, tier {e.get("tier")})')
                continue
            if name in out['items'] or e.get('id') in ids:
                rep['notes'].append(f'item {name}: name or id {e.get("id")} already used; left out')
                rep['items_left_out'].append(f'{name} (clash)')
                continue
            ne = copy.deepcopy(e)
            ne.pop('disabled', None)
            out['items'][name] = ne
        # placeable items: their units (and what they summon) and the units' abilities
        for name, e in era_items.items():
            un = e.get('unitName')
            if e.get('type') != 'placeable' or name not in out['items'] or not un:
                continue
            for u in [un] + PLACEABLE_SUMMONS.get(un, []):
                if u not in eu or u not in out['units']:
                    rep['notes'].append(f'item {name}: unit {u} missing; final unit kept')
                    continue
                cu, xu = out['units'][u], eu[u]
                for k, v in xu.items():
                    if k in cu:
                        cu[k] = copy.deepcopy(v)
                for a in xu.get('abilities', []):
                    if a in eab and a in out['abilities'] and not (set(eab[a]) - set(out['abilities'][a])):
                        out['abilities'][a].update(copy.deepcopy(eab[a]))
                    elif a in eab and a in out['abilities']:
                        rep['kept_abil'].append(f'{a} (placeable): era fields differ; final values kept')
    rep['items'] = {k: {'tier': v.get('tier'), 'type': v.get('type')} for k, v in sorted(out['items'].items())
                    if v.get('content_enable_group') != ROTATION}

    # ---- loot: item tier odds per creep round
    for name, w in out['waves'].items():
        ew = ewav.get(name)
        if not isinstance(ew, dict) or not isinstance(w, dict):
            continue
        for k in ('rewardTiers', 'round'):
            if k in ew and ew[k] != w.get(k):
                w[k] = copy.deepcopy(ew[k])
        rep['loot'][name] = {'round': w.get('round'), 'rewardTiers': w.get('rewardTiers')}
    return out, rep, cur


# ------------------------------------------------------------------ output
def write(era, out_dir, roster_only=False, template=None):
    template = template or ue_paths.get()['orig_scripts']
    out, rep, cur = build(era, roster_only, template)
    os.makedirs(out_dir, exist_ok=True)
    written = []
    for kind, data in out.items():
        if data == cur[kind] and era != 'F':
            continue
        tpl = os.path.join(template, kind + '.vdacdefs_c')
        orig = kv3.load(tpl)
        orig['set_base'] = data
        if 'set_balance' in orig:  # waves has set_base only
            orig['set_balance'] = copy.deepcopy(data)
        kv3.save(orig, tpl, os.path.join(out_dir, kind + '.vdacdefs_c'))
        written.append(kind)
    rep['written'] = written
    act = {k: v for k, v in out['units'].items() if is_active_hero(k, v)}
    rep['heroes'] = {k: {'tier': v['draftTier'], 'cost': v.get('goldCost'), 'alliances': v.get('keywords', '')}
                     for k, v in sorted(act.items())}
    rep['alliances'] = sorted({w for v in act.values() for w in v.get('keywords', '').split()})
    open(os.path.join(out_dir, 'report.md'), 'w', encoding='utf-8').write(report_md(era, rep))
    json.dump(rep, open(os.path.join(out_dir, 'report.json'), 'w', encoding='utf-8'), indent=1)
    return rep


def report_md(era, rep):
    e = ERAS[era]
    L = [f'# Era {era}: {e["name"]} ({e["dates"]})', '']
    if rep.get('sources'):
        L += ['Sources: ' + ', '.join(f'{k} `{v}`' for k, v in rep['sources'].items()), '']
    L += [f'Files written: {", ".join(rep["written"])}', '']
    L += [f'## Heroes ({len(rep["heroes"])})', '', '| Tier | Heroes |', '|---|---|']
    for t in range(1, 6):
        hs = [f'{k} ({v["alliances"]})' for k, v in rep['heroes'].items() if v['tier'] == t]
        L.append(f'| {t} | {", ".join(hs)} |')
    L += ['', f'## Alliances ({len(rep["alliances"])})', '', ', '.join(rep['alliances']), '']
    if rep.get('items'):
        L += [f'## Items ({len(rep["items"])})', '', '| Tier | Items |', '|---|---|']
        for t in sorted({v['tier'] for v in rep['items'].values()}):
            names = ', '.join('%s (%s)' % (k, v['type']) for k, v in rep['items'].items() if v['tier'] == t)
            L.append(f'| {t} | {names} |')
        L.append('')
    if rep.get('items_left_out'):
        L += ['## Era items left out (their code is no longer in the game)', '',
              ', '.join(rep['items_left_out']), '']
    if rep.get('loot'):
        L += ['## Item tier odds per creep round (tier 1-5, %)', '', '| Wave | Round | Odds |', '|---|---|---|']
        for k, v in sorted(rep['loot'].items(), key=lambda kv: kv[1]['round'] or 0):
            L.append(f'| {k} | {v["round"]} | {v["rewardTiers"]} |')
        L.append('')
    for title, key in (('Notes', 'notes'), ('Alliances kept at their final definition', 'kept_syn'),
                       ('Abilities kept at final values', 'kept_abil'), ('Hero ability lists kept', 'kept_units')):
        if rep.get(key):
            L += [f'## {title}', ''] + [f'- {x}' for x in rep[key]] + ['']
    return '\n'.join(L)


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        print(__doc__); sys.exit(0)
    if a[0] == 'list':
        for k, v in ERAS.items():
            print(f'{k}  {v["name"]:18} {v["dates"]}')
        sys.exit(0)
    era = a[0].upper()
    if era not in ERAS or len(a) < 2:
        print(__doc__); sys.exit(1)
    tpl = a[a.index('--template') + 1] if '--template' in a else None
    rep = write(era, a[1], '--roster-only' in a, tpl)
    print(f'Era {era}: {len(rep["heroes"])} heroes, {len(rep["alliances"])} alliances; wrote {", ".join(rep["written"])}; '
          f'{len(rep["kept_syn"])} alliances and {len(rep["kept_abil"])} abilities kept at final values; report: {a[1]}/report.md')
