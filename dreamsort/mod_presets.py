# preset category folders and their load-priority order

from . import mod_folders

# first to last in the load order; on Recomp/Eden a file in a later mod wins
PRESET_FOLDERS = (
    ("frameworks", "Frameworks/Libraries"),
    ("ui", "UI"),
    ("qol", "QoL"),
    ("gameplay", "Gameplay"),
    ("quests", "Quests"),
    ("weapons", "Weapons"),
    ("monsters", "Monsters"),
    ("follower", "Follower"),
    ("textures", "Textures"),
    ("skins", "Skins"),
    ("music", "Music"),
    ("bugfixes", "Bugfixes"),
)
PRESET_NAMES = dict(PRESET_FOLDERS)

# nested presets: key -> parent preset key
PRESET_PARENTS = {
    "quests": "gameplay",
    "weapons": "gameplay",
    "monsters": "gameplay",
}


def _flat_keys():
    # top-level presets first to last, each followed by its nested presets
    keys = []
    for key, _name in PRESET_FOLDERS:
        if key in PRESET_PARENTS:
            continue
        keys.append(key)
        keys.extend(child for child, _child_name in PRESET_FOLDERS
                    if PRESET_PARENTS.get(child) == key)
    return tuple(keys)


FLAT_PRESET_KEYS = _flat_keys()

# fixed first-to-last order of known mods inside one preset folder
MEMBER_ORDER = {
    "frameworks": (
        ("forge",),
        ("katlib",),
        ("purplelib",),
        ("0mhgusdk", "mhgusdk"),
    ),
}

# default names from older versions, upgraded in place
LEGACY_NAMES = {
    "frameworks": ("Frameworks",),
}

# unclaimed user folders that already represent a preset category
ADOPT_ALIASES = {
    "frameworks": ("Libraries",),
}

# GameBanana MHGU category -> preset key; parents act as fallbacks
CATEGORY_FOLDERS = {
    # Content
    "custom map": "quests",
    "custom maps": "quests",
    "follower": "follower",
    "followers": "follower",
    "palico": "follower",
    "palicoes": "follower",
    "monster": "monsters",
    "monsters": "monsters",
    "quest": "quests",
    "quests": "quests",
    # Equipment
    "armour": "skins",
    "armours": "skins",
    "item": "qol",
    "items": "qol",
    "weapon": "weapons",
    "weapons": "weapons",
    # Gameplay
    "bugfix": "bugfixes",
    "bugfixes": "bugfixes",
    "fps": "qol",
    "mechanic": "gameplay",
    "mechanics": "gameplay",
    "quality of life": "qol",
    "gameplay": "gameplay",
    # Interface
    "localization": "ui",
    "ui": "ui",
    "interface": "ui",
    # Technical
    "compatibility patch": "bugfixes",
    "compatibility patches": "bugfixes",
    "libraries": "frameworks",
    "library": "frameworks",
    # Visuals
    "efx": "textures",
    "model": "textures",
    "models": "textures",
    "overhauls": "textures",
    "skin": "skins",
    "skins": "skins",
    "texture": "textures",
    "textures": "textures",
    "visuals": "textures",
    # roots and retired names
    "music": "music",
    "other/misc": "qol",
    "overhaul": "textures",
    "plugins": "qol",
    "recomp-plugins": "qol",
    "recomp-module": "gameplay",
    "gameplay tweaks": "gameplay",
    "models & textures": "textures",
    "music & audio": "music",
    "weapon models": "weapons",
    "misc": "qol",
    "save editors": "qol",
    "utilities": "qol",
    "recomp plugins": "qol",
}

# aliases too generic to match inside other names
EXACT_ALIASES = {"forge"}

# (gamebanana mod id, preset key, page name, extra name/plugin aliases)
KNOWN_MODS = (
    # frameworks
    ("", "frameworks", "Forge", ("forge",)),
    ("732712", "frameworks", "KatLib - Shared Library for My MHGU Forge Plugins", ("katlib",)),
    ("740376", "frameworks", "Purple-lib (Native In-game Mod Help and Options)", ("purplelib", "purple lib")),
    ("", "frameworks", "0-mhgu-sdk", ("mhgusdk",)),
    ("744723", "frameworks", "Skin Loader (Custom Armor and Weapon Model Loader)", ("skinloader",)),
    ("752016", "frameworks", "Partial Arc Support (EMULATORS)", ("partialarcsupport",)),
    # gameplay
    ("447835", "gameplay", "MHGU/XX Rebalanced", ("rebalanced",)),
    ("741298", "gameplay", "Modern Gunner, moving while shooting/reloading", ("moderngunner",)),
    ("762568", "gameplay", "Consumable while Walking", ("consumablewhilewalking",)),
    ("746875", "gameplay", "Guard Cancelling", ("guardcancelling", "guardcanceling")),
    ("744966", "gameplay", "360\u00b0 Backroll (Post-Attack Evade Redirection)", ("backroll",)),
    ("741469", "gameplay", "Progressive Sharpening & Dodge Cancel (PC)", ("progressivesharpening",)),
    ("764539", "gameplay", "Change Hunting Style mid-hunt (Flex Style Mod)", ("flexstyle", "changehuntingstyle")),
    ("760588", "gameplay", "Market Item Expansion", ("marketitemexpansion",)),
    ("736527", "gameplay", "Multiplayer Roaming", ("multiplayerroaming", "onlineroaming")),
    ("", "gameplay", "MHGU Definitive Edition", ("mhgudefinitiveedition",)),
    ("", "gameplay", "Consistent Monster Stats", ("consistentmonsterstats",)),
    ("", "gameplay", "Deviant Sockets", ("deviantsockets",)),
    ("", "gameplay", "Titanbreak", ("titanbreak",)),
    # weapons
    ("736027", "weapons", "Switch Axe Overhaul", ()),
    ("749780", "weapons", "Guild Style Gunlance Overhaul", ("gunlanceoverhaul",)),
    ("762739", "weapons", "Rise Courage Hammer for Valor Style", ("couragehammer",)),
    ("757973", "weapons", "Rise Longsword replaces Guild Style", ("riselongsword",)),
    ("760041", "weapons", "True Aerial Style", ("trueaerialstyle",)),
    ("753541", "weapons", "Rise-Style Long Sword for Recomp", ()),
    ("750308", "weapons", "Rise-Style Charge Blade v0.12-Recomp", ("risestylechargeblade",)),
    ("735956", "weapons", "Rise Chargeblade for Alchemy Style", ()),
    ("756043", "weapons", "Rise Hunting Horn for Alchemy Style", ()),
    ("753503", "weapons", "Rise Surge Slash Combo for Alchemy Greatsword", ("surgeslash",)),
    ("744881", "weapons", "Aerial Bow Rework", ("aerialbowrework",)),
    ("741720", "weapons", "Heavenly Blade Dance for Dual Blade (Levi Move)", ("heavenlybladedance",)),
    ("752694", "weapons", "New Weapon Type: Combat Cross", ("combatcross",)),
    ("759980", "weapons", "New Weapon Type: ExBlade", ("exblade",)),
    ("744081", "weapons", "Magnet Spike + Tonfa", ("magnetspike",)),
    ("745812", "weapons", "MHGU Tonfa [Discontinued]", ("mhgutonfa",)),
    ("763167", "weapons", "Shield Guard 360\u00b0", ("shieldguard360",)),
    ("761323", "weapons", "Gunlance shell scaling and alchemy fireball", ()),
    ("548288", "weapons", "4U Charge Blade for Guild, Aerial, Alchemy Style", ("4uchargeblade",)),
    ("487007", "weapons", "MH4U Charge Blade Mod for MHGU/MHXX Adept Style", ("mh4uchargeblade",)),
    ("", "weapons", "Frontier Weapons", ("frontierweapons",)),
    # monsters
    ("", "monsters", "MHXR Monsters", ("mhxrmonsters",)),
    ("", "monsters", "Estrellian", ("estrellian",)),
    ("", "monsters", "Elzelion MHGU", ("elzelion",)),
    ("", "monsters", "Frontier Monsters", ("frontiermonsters",)),
    ("", "monsters", "Zenith Deviants", ("zenithdeviants",)),
    # ui
    ("732711", "ui", "UIScale - HUD Scale and Layout Editor", ("uiscale",)),
    ("735541", "ui", "World(like) Sharpness Gauge", ("sharpnessgauge",)),
    ("752820", "ui", "World Style UI", ("worldstyleui",)),
    ("762237", "ui", "MyHUD - Another Generic HUD", ("myhud",)),
    ("762446", "ui", "GTA SA Menu and HUD", ("gtasamenu",)),
    ("761233", "ui", "Menu Colors", ("menucolors",)),
    ("740125", "ui", "MelodyHUD", ("melodyhud",)),
    ("739370", "ui", "Hunting Horn Melodies HUD", ("melodieshud",)),
    ("735056", "ui", "Better Skillinfo", ("betterskillinfo",)),
    ("737929", "ui", "KatSmithy - Smithy Overhaul", ("katsmithy",)),
    ("741695", "ui", "Kat Equipment Box And Better Transmog", ("katequipmentbox",)),
    ("735331", "ui", "Modern Weapon trees/Armor Trees/Wishlist", ("modernweapontrees", "modernweapontree")),
    ("743057", "ui", "Skill Simulator", ("skillsimulator",)),
    ("739468", "ui", "MHGU Monster Health Bar", ("monsterhealthbar",)),
    ("733145", "ui", "HUD Speed", ("hudspeed",)),
    ("727960", "ui", "Key Quest Markers", ("keyquestmarkers",)),
    ("732716", "ui", "MapAssist - Monster Icons on the Map", ("mapassist",)),
    ("761554", "ui", "Map Assist-Quest Indicator, Gather Nodes and more.", ("questindicator", "gathernodes")),
    ("488552", "ui", "Monster Weakness Icons", ("monsterweaknessicons", "weaknessicons")),
    ("745959", "ui", "Monster Crown Indicator", ("monstercrownindicator",)),
    ("756952", "ui", "CraftWheel", ("craftwheel",)),
    ("739088", "ui", "WishFinder (Wishlist and Quest Material Marker)", ("wishfinder",)),
    ("410805", "ui", "XX Quest Clear Icon", ("questclearicon",)),
    ("", "ui", "Quest Timer", ("questtimer",)),
    ("", "ui", "Quest Icon Fix", ("questiconfix",)),
    ("", "ui", "GU-RewardBox", ("gurewardbox",)),
    # qol
    ("745830", "qol", "Disable Startup CG", ("disablestartupcg",)),
    ("744461", "qol", "Skip Meal Animation", ("skipmealanimation",)),
    ("732720", "qol", "SkipEndQuestTime - Skip the End-of-Quest Countdown", ("skipendquesttime",)),
    ("758184", "qol", "ReStock - Automatic Pouch Restock", ("restock",)),
    ("756944", "qol", "BetterSupplyBox", ("bettersupplybox",)),
    ("756943", "qol", "Better QuestCounter", ("betterquestcounter",)),
    ("755065", "qol", "Basically no loading times", ("basicallynoloadingtimes",)),
    ("689270", "qol", "Better Inputs", ("betterinputs",)),
    ("739914", "qol", "Better Monster Information", ("bettermonsterinformation",)),
    ("732709", "qol", "Better Box", ("betterbox",)),
    ("753178", "qol", "Extended Rumble", ("extendedrumble",)),
    ("725408", "qol", "Damage Numbers", ("damagenumbers",)),
    ("731706", "qol", "DPS Meter", ("dpsmeter",)),
    ("727751", "qol", "FF14-style Damage Text", ("ff14styledamagetext", "damagetext")),
    ("744093", "qol", "Recomp QoL", ("recompqol",)),
    ("757035", "qol", "Focus Mode", ("focusmode",)),
    ("759048", "qol", "grill-x-eat", ("grillxeat",)),
    ("741475", "qol", "No Accidental Area Transitions", ("noaccidentalareatransitions",)),
    ("742577", "qol", "No Flinch Online", ("noflinchonline", "noflinch")),
    ("", "qol", "Faster Field Hunter", ("fasterfieldhunter",)),
    ("", "qol", "Instant Area Transitions", ("instantareatransitions",)),
    ("", "qol", "Field QoL", ("fieldqol",)),
    ("756941", "qol", "Claim All Rewards", ("claimallrewards",)),
    ("732714", "qol", "CamDistance - Quest Camera Distance Slider", ("camdistance",)),
    ("452192", "qol", "Camera Distance Increase", ("cameradistanceincrease",)),
    ("742170", "qol", "Monster Area Teleport v0.1.0 (BETA, PC)", ("monsterareateleport",)),
    ("739459", "qol", "Better Keyboard", ("betterkeyboard",)),
    ("741897", "qol", "Modern Camera on Hubs", ("moderncameraonhubs",)),
    ("740273", "qol", "Steam Integration", ("steamintegration",)),
    ("744117", "qol", "Free Transmog (Recomp)", ("freetransmog",)),
    ("752352", "qol", "Detailed Item Descriptions for Recomp PC", ("detaileditemdescriptions",)),
    ("740382", "qol", "All Items Tradeable", ("allitemstradeable",)),
    ("741472", "qol", "Monster Hide / Restore", ("monsterhide",)),
    # quests
    ("695496", "quests", "7-Star Hub Quest Replacements", ("7starhubquest",)),
    ("727739", "quests", "MH4G Tower Summit - All Eligible Hunts", ("towersummit",)),
    ("756341", "quests", "Realms of Mastery [Training arena - For Recomp]", ("realmsofmastery",)),
    ("756477", "quests", "MHGU Training Grounds", ("traininggrounds",)),
    ("757221", "quests", "Favorite and Recent Quests", ("favoriteandrecentquests", "favoritesrecents")),
    ("758046", "quests", "Savior's Guild Crystal - MHGU Recomp", ("saviorsguildcrystal",)),
    ("", "quests", "Custom Quest", ("customquest",)),
    ("", "quests", "USJ Restoration", ("mhxxusjrestoration", "usjrestoration")),
    ("", "quests", "Frontier Maps", ("frontiermaps",)),
    ("539345", "quests", "MHGU DBouken CQ001 Revival of Monster Modding", ("dbouken",)),
    ("539354", "quests", "MHGU DBouken CQ002 DKE", ()),
    # follower
    ("760433", "follower", "Prowler Overhaul", ("prowleroverhaul",)),
    ("759346", "follower", "Goo-Coo Follower", ("goocoo", "goocoofollower")),
    ("741470", "follower", "Three Palicos v0.4.1 (BETA, PC)", ("threepalicos", "3palicos")),
    ("", "follower", "GuKu", ("guku",)),
    # textures
    ("414813", "textures", "MHGU-HD-Project", ("mhguhdproject", "hdproject")),
    ("737441", "textures", "HD Project (Trimmed)", ("hdprojecttrimmed", "hdproject")),
    ("", "textures", "HD Nintendo Layout (Trimmed)", ("hdnintendolayout",)),
    ("", "textures", "Starry Night", ("starrynight",)),
    ("", "textures", "MHGU Definitive Edition HD", ("zipmhgudefinitiveeditionhd",)),
    ("763859", "textures", "Big Head Mode", ("bigheadmode",)),
    ("726009", "textures", "Weapon Transmog (Layered Weapons)", ("weapontransmog",)),
    ("762606", "textures", "Charge Blade Colour Effect", ()),
    # music
    ("", "music", "Deviant BGM", ("deviantbgm",)),
    # bugfixes
    ("739130", "bugfixes", "High FPS fixes (Forge plugin, EMULATORS)", ("highfpsfixes", "fpsfixes")),
    ("738863", "bugfixes", "Lag Compensation (Forge plugin, EMULATORS)", ("lagcompensation",)),
    ("744785", "bugfixes", "Sanity Checks (Forge, EMULATORS)", ("sanitychecks",)),
    ("", "bugfixes", "SDK Monster Memory Fix", ("sdkmonstermemoryfix",)),
    ("", "bugfixes", "Titanbreak DE CompatPatch", ("titanbreakdecompatpatch",)),
)


def normalize(text):
    # lowercase letters and digits only, so folder and file punctuation stops mattering
    return "".join(ch for ch in str(text or "").casefold() if ch.isalnum())


def normalize_category(value):
    # manifest category: preset key or display name -> preset key
    token = normalize(value)
    if not token:
        return None
    for key, name in PRESET_FOLDERS:
        if token in (normalize(key), normalize(name)):
            return key
    return None


def _category_tokens(token):
    # tolerate singular/plural category names
    yield token
    if token.endswith("ies") and len(token) > 3:
        yield token[:-3] + "y"
    elif token.endswith(("ches", "shes", "xes", "zes", "sses")):
        yield token[:-2]
    elif token.endswith("s") and not token.endswith("ss"):
        yield token[:-1]
    else:
        yield token + "s"


def category_from_gamebanana(category, super_category=""):
    for raw in (category, super_category):
        token = normalize(raw)
        if not token:
            continue
        for candidate in _category_tokens(token):
            for name, key in CATEGORY_FOLDERS.items():
                if normalize(name) == candidate:
                    return key
    return None


def _index_known():
    by_gb = {}
    aliases = []
    seen = set()
    for mod_id, key, name, extra in KNOWN_MODS:
        if mod_id:
            by_gb[mod_id] = key
        for alias in (name,) + tuple(extra or ()):
            token = normalize(alias)
            if not token or token in seen:
                continue
            seen.add(token)
            aliases.append((token, key))
    return by_gb, tuple(aliases)


_BY_GB_ID, _ALIASES = _index_known()


def _member_tokens():
    table = {}
    for key, groups in MEMBER_ORDER.items():
        tokens = []
        for rank, group in enumerate(groups):
            tokens.extend((normalize(alias), rank) for alias in group)
        table[key] = tuple(tokens)
    return table


_MEMBER_TOKENS = _member_tokens()


def classify(identity):
    # identity: category, gb_mod_id, gb_category, gb_super_category and names
    gb_id = str((identity or {}).get("gb_mod_id") or "")
    if gb_id in _BY_GB_ID:
        return _BY_GB_ID[gb_id]
    names = [normalize(name) for name in (identity or {}).get("names") or ()
             if name]
    names = [name for name in names if name]
    for token, key in _ALIASES:
        if any(name == token for name in names):
            return key
    for token, key in sorted(_ALIASES, key=lambda item: -len(item[0])):
        if len(token) < 5 or token in EXACT_ALIASES:
            continue
        if any(token in name for name in names):
            return key
    category = normalize_category((identity or {}).get("category"))
    if category:
        return category
    return category_from_gamebanana(
        (identity or {}).get("gb_category"),
        (identity or {}).get("gb_super_category"))


def member_rank(key, identity):
    # fixed place for a known mod inside its block; None keeps the list order
    tokens = _MEMBER_TOKENS.get(key)
    if not tokens:
        return None
    names = [normalize(name) for name in (identity or {}).get("names") or ()
             if name]
    names = [name for name in names if name]
    for token, rank in tokens:
        if any(name == token for name in names):
            return rank
    for token, rank in tokens:
        if len(token) < 5 or token in EXACT_ALIASES:
            continue
        if any(token in name for name in names):
            return rank
    return None


def ensure_preset(state):
    # adopt matching folders, create the rest; nested presets sit under parent
    claimed = {}
    for folder in state["folders"]:
        key = folder.get("preset")
        if key in PRESET_NAMES and key not in claimed:
            claimed[key] = folder
        elif key:
            folder.pop("preset", None)
            folder.pop("slot", None)
    for slot, (key, name) in enumerate(PRESET_FOLDERS):
        legacy = {old.casefold() for old in LEGACY_NAMES.get(key, ())}
        aliases = {old.casefold() for old in ADOPT_ALIASES.get(key, ())}
        folder = claimed.get(key)
        if folder is not None and folder["name"].strip().casefold() in legacy:
            folder["name"] = name
        if folder is None:
            wanted = aliases | legacy | {name.casefold()}
            claimed_ids = {item["id"] for item in claimed.values()}
            folder = next(
                (item for item in state["folders"]
                 if item["id"] not in claimed_ids and not item.get("preset")
                 and item["name"].strip().casefold() in wanted),
                None)
            if folder is not None and folder["name"].strip().casefold() in (
                    legacy | aliases):
                folder["name"] = name
        if folder is None:
            folder_id = mod_folders.create_folder(state, name, None)
            folder = mod_folders.find_folder(state, folder_id)
        folder["preset"] = key
        folder["slot"] = slot
        claimed[key] = folder
    for key, folder in claimed.items():
        parent_key = PRESET_PARENTS.get(key)
        folder["parent"] = (claimed[parent_key]["id"]
                            if parent_key in claimed else None)
    return {key: folder["id"] for key, folder in claimed.items()}


def order_preset_blocks(state, flat_ids, rank_fn=None):
    # sort existing preset folder blocks by priority; loose mods stay up top
    folder_ids = ensure_preset(state)
    by_id = {folder["id"]: folder for folder in state["folders"]}

    def mod_key(mod_id):
        folder_id = state["assign"].get(mod_id)
        seen = set()
        while folder_id and folder_id not in seen:
            seen.add(folder_id)
            folder = by_id.get(folder_id)
            if folder is None:
                return None
            key = folder.get("preset")
            if key in PRESET_NAMES:
                return key
            folder_id = folder.get("parent")
        return None

    blocks = {key: [] for key, _name in PRESET_FOLDERS}
    outside = []
    for mod_id in flat_ids:
        key = mod_key(mod_id)
        if key is None:
            outside.append(mod_id)
        else:
            blocks[key].append(mod_id)
    if rank_fn is not None:
        for key, _name in PRESET_FOLDERS:
            if key not in MEMBER_ORDER:
                continue
            order = [(rank_fn(mod_id, key), index, mod_id)
                     for index, mod_id in enumerate(blocks[key])]
            order.sort(key=lambda item: (item[0] is None,
                                         item[0] or 0, item[1]))
            blocks[key] = [mod_id for _rank, _index, mod_id in order]
    new_ids = list(outside)
    for key in FLAT_PRESET_KEYS:
        new_ids.extend(blocks[key])
    return new_ids


def apply_preset(state, flat_ids, classify_fn, rank_fn=None, prune_custom=True):
    # fold classified mods into preset blocks; unknown mods stay in front
    folder_ids = ensure_preset(state)
    assign = state["assign"]
    subtrees = {key: mod_folders.subtree_folder_ids(state, folder_id)
                for key, folder_id in folder_ids.items()}
    kept = {}
    for folder in state["folders"]:
        if folder.get("preset"):
            continue
        kept[folder["id"]] = len(
            mod_folders.subtree_mod_ids(state, flat_ids, folder["id"]))
    blocks = {key: [] for key, _name in PRESET_FOLDERS}
    outside = []
    for mod_id in flat_ids:
        key = classify_fn(mod_id)
        if key is not None:
            assign[mod_id] = folder_ids[key]
            blocks[key].append(mod_id)
            continue
        current = assign.get(mod_id)
        inside = next((preset_key for preset_key, ids in subtrees.items()
                       if current in ids), None)
        if inside is not None:
            blocks[inside].append(mod_id)
        else:
            outside.append(mod_id)
    if rank_fn is not None:
        for key, _name in PRESET_FOLDERS:
            order = [(rank_fn(mod_id, key), index, mod_id)
                     for index, mod_id in enumerate(blocks[key])]
            order.sort(key=lambda item: (item[0] is None,
                                         item[0] or 0, item[1]))
            blocks[key] = [mod_id for _rank, _index, mod_id in order]
    removed = 0
    if prune_custom:
        for folder_id, before in kept.items():
            if before and not mod_folders.subtree_mod_ids(state, flat_ids,
                                                         folder_id):
                mod_folders.delete_folder(state, folder_id)
                removed += 1
    new_ids = list(outside)
    for key in FLAT_PRESET_KEYS:
        new_ids.extend(blocks[key])
    summary = {
        "placed": sum(len(block) for block in blocks.values()),
        "unclassified": len(outside),
        "counts": {key: len(blocks[key]) for key, _name in PRESET_FOLDERS},
        "removed_folders": removed,
    }
    return new_ids, summary