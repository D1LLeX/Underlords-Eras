"""Where the Underlords Mod tools find their inputs.

Repo mode (default): this repo's original_scripts/, original_localization/, original_gameinfo/,
history/, builds/ and mod/goblin_inventor_assets/, and the old builds under D:\\Underlords-20*.

Launcher mode: the Underlords Eras launcher writes a JSON file and passes its path in the
UE_CONFIG environment variable. Everything then comes from the player's own PC:
  {
    "game":        "<Underlords install>",
    "originals":   "<folder for the backup of the untouched game files>",
    "work":        "<cache folder>",
    "out":         "<folder for the editor, catalog and images>",
    "era_builds":  {"A": "<era build folder>", ...},       # installed by the launcher
    "image_builds": ["<build folder>", ...],                # old builds to take missing images from
    "hero_asset_builds": ["<build folder>", ...]            # builds holding the 2019 hero models
  }
Nothing of Valve's ships with the launcher: the originals backup is made from the player's own
game by `apply.py backup`, and only after its files match the final game's known checksums.
"""
import json, os

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS)
DEFAULT_GAME = r'C:\Program Files (x86)\Steam\steamapps\common\Underlords'

# SHA-256 of the final game's files (buildid 12606359), to recognise an untouched install.
FINAL_SCRIPTS = {
    'abilities.vdacdefs_c': '340ac3859077e0c11fed21a9796e7ee4800ed4c82e633be6a18d212b4708bbeb',
    'bots.vdacdefs_c': '1eceb2b2ad49a1351695a84b8eb646ee13ceaaf2925c78ecfddd470ebf7035b5',
    'bots_difficulties.vdacdefs_c': '9be80d398c7b7e4d067a06726d67b544adb5b88894cfedc7d279fb0c2395436c',
    'bots_personalities.vdacdefs_c': '461a15f68ddad6b7af9125e1034e81e5c9f10a6b43655a8dfc86f588083855b3',
    'items.vdacdefs_c': '11756141d44811614684f5e1c5f34d837581b794b43dcda999316325dc22d8a8',
    'modifiers.vdacdefs_c': '5caa1b9aa7f3c2f9b1defab34af61e540a99e128d1ae16c1baa6ef627fb87c47',
    'puzzles.vdacdefs_c': 'aaa0d4887fe32d3fbab3143a302510220d878ffbcfba48e792349e26e1e2e641',
    'streetfights.vdacdefs_c': '62b863be7b97299bc4ad89aa65a2c79f8857093fae3cbb22cbb98afbdb6c796a',
    'synergies.vdacdefs_c': '21652483b2e439def4d51d187a24e722677cf4feef88e5684851961ff50e1871',
    'tutorialstates.vdacdefs_c': '2f4a1eaeda5d6e1c7a74f659ad46d8ed8a16ace7c2d39f4aa3bc31f2dbd31d47',
    'underlord_builds.vdacdefs_c': '44b0d84d8e2c7ae1557867ce0df7ce8697706eda64865eecb7d6b835062f119e',
    'units.vdacdefs_c': 'a67aaa9c2445240a1f15c16f957590adcdd4f4d8f76d07ac62a4a99d9e8fccbd',
    'waves.vdacdefs_c': 'c46dbf08e78506c7fcb83efc75ce3d6a472ad80cf6b49dacd1c5c6c24231047b',
}
FINAL_LOCALIZATION = 'fada2feec572ecb3b3781f952eed03b799cdd3efabc6e3e81912a6f8e384d188'   # dac_english.txt
FINAL_GAMEINFO = '43ede2aa16aa290387b626fdcd102309d9dd72389b8d3ebfa89452cc066d778c'       # gameinfo.gi

_cfg = None


def get():
    """The effective configuration (dict); see the module docstring."""
    global _cfg
    if _cfg is not None:
        return _cfg
    c = {
        'launcher': False,
        'game': DEFAULT_GAME,
        'originals': ROOT,
        'work': os.path.join(ROOT, 'tools', 'herobuilder', '.work'),
        'out': os.path.join(ROOT, 'tools', 'herobuilder'),
        'era_builds': {},
        'image_builds': [r'D:\Underlords-2020\*', r'D:\Underlords-2019\*'],
        'hero_assets': os.path.join(ROOT, 'mod', 'goblin_inventor_assets'),
        'hero_asset_builds': [],
    }
    path = os.environ.get('UE_CONFIG')
    if path:
        user = json.load(open(path, encoding='utf-8-sig'))
        c.update(user)
        c['launcher'] = True
        c.setdefault('hero_assets', None)
        if 'hero_assets' not in user:
            c['hero_assets'] = os.path.join(c['work'], 'hero_assets')
    c['orig_scripts'] = os.path.join(c['originals'], 'original_scripts')
    c['orig_loc'] = os.path.join(c['originals'], 'original_localization', 'dac_english.txt')
    c['orig_gameinfo'] = os.path.join(c['originals'], 'original_gameinfo', 'gameinfo.gi')
    _cfg = c
    return c
