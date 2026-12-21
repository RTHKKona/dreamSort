# offline demo catalog: joke bootleg showcases shaped like live GameBanana data
#
# Debug/QA switch: every entry carries what a live page does (preview image,
# screenshot gallery, rich description, versioned files, restricted flag), and
# the files are served as real zips from a loopback HTTP server, so search,
# filters, queue, download and install all work without gamebanana.com.

import hashlib
import io
import json
import os
import random
import re
import threading
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPen,
)

from ..errors import ErrorCode
from ..rules.manifest import CURRENT_MANIFEST_VERSION
from ..storage import read_config
from .client import GBError, GameBananaClient

ENV_FLAG = "DREAMSORT_GB_DEMO"
GAME = {
    "id": "17088",
    "name": "Monster Hunter Generations Ultimate",
    "abbrev": "MHGU",
}
ZIP_DATE = (2026, 1, 1, 0, 0, 0)
IMAGE_WIDTH, IMAGE_HEIGHT = 640, 360
_RENDER_LOCK = threading.Lock()
_CLIENT = None
_CLIENT_LOCK = threading.Lock()

_MODS = [
    {
        "id": "9100001",
        "name": "Great Jaggi Tax Fraud Simulator",
        "author": "Handburger",
        "version": "1.4.2",
        "category": "Gameplay Tweaks",
        "created": "2025-02-11",
        "updated": "2026-12-18",
        "tags": "joke memes great jaggi quests rewards bootleg",
        "text": (
            "<h3>What is this?</h3>"
            "<p>Great Jaggi has been dodging taxes since Low Rank. This "
            "bootleg mod fixes that: every quest reward is now Great Jaggi "
            "Scales, Bird Wyvern Gems and a strongly worded letter from the "
            "Guild accountant.</p>"
            "<p><b>Features:</b></p>"
            "<ul><li>All quest rewards replaced with Jaggi paperwork</li>"
            "<li>New 'Tax Evasion' status ailment (pink icon)</li>"
            "<li>Palicoes whisper 'audit' whenever you carve</li></ul>"
            "<p><i>100% bootleg. Please do not tell the Guild.</i></p>"
        ),
        "description": (
            "Every quest reward is Great Jaggi Scales, Bird Wyvern Gems and "
            "a strongly worded letter from the Guild accountant."
        ),
        "screens": [
            "Jaggi filing form 1099-J",
            "Tax Evasion status ailment",
            "A letter from the Guild accountant",
        ],
        "files": [
            {"id": "9200001", "name": "JaggiTaxFraud_v1.4.2.zip",
             "version": "1.4.2", "date": "2026-12-18", "manifest": True},
            {"id": "9200002", "name": "JaggiTaxFraud_v1.4.2_Hotfix.zip",
             "version": "1.4.2", "date": "2026-12-18", "exefs": True},
            {"id": "9200003", "name": "JaggiTaxFraud_v1.3.0.zip",
             "version": "1.3.0", "date": "2026-09-02"},
        ],
    },
    {
        "id": "9100002",
        "name": "Seregios Pinecone Launcher",
        "author": "forsen",
        "version": "0.9.7",
        "category": "Weapon Models",
        "created": "2025-11-03",
        "updated": "2026-12-10",
        "tags": "seregios weapons models pinecone bootleg",
        "text": (
            "<p>Replaces every blademaster weapon model with the Seregios "
            "pinecone. Your weapon now sheds pinecones instead of scales, and "
            "every dodge sounds like a snack.</p>"
            "<ul><li>All 14 blademaster weapon types replaced</li>"
            "<li>Pinecone sharpen sound</li>"
            "<li>Bleeding is now called 'mildly splintered'</li></ul>"
        ),
        "description": (
            "Turns every blademaster weapon into the Seregios pinecone. It "
            "sheds pinecones instead of scales."
        ),
        "screens": [
            "Long Sword pinecone",
            "Pinecone shedding in action",
        ],
        "files": [
            {"id": "9200011", "name": "SeregiosPineconeLauncher_v0.9.7.zip",
             "version": "0.9.7", "date": "2026-12-10"},
        ],
    },
    {
        "id": "9100003",
        "name": "Palico But It's Just A Rotisserie Chicken",
        "author": "Handburger",
        "version": "2.0.1",
        "category": "Skins",
        "created": "2025-06-21",
        "updated": "2026-11-28",
        "tags": "palico skin chicken rotisserie cursed bootleg",
        "text": (
            "<p>Replaces every Palico skin with a golden rotisserie chicken "
            "on a tiny spit. The head wobbles when you pet it, and Felyne "
            "Comrades now run at roasting temperature.</p>"
            "<p>Includes matching chicken armour icons and a very serious "
            "warning about low-HP drumsticks.</p>"
        ),
        "description": (
            "Every Palico skin is now a golden rotisserie chicken on a "
            "tiny spit. The head wobbles when you pet it."
        ),
        "screens": [
            "Rotisserie Palico front view",
            "Golden crisp skin close-up",
            "Palico in Bherna Village",
        ],
        "files": [
            {"id": "9200021", "name": "RotisseriePalico_v2.0.1.zip",
             "version": "2.0.1", "date": "2026-11-28", "manifest": True},
        ],
    },
    {
        "id": "9100004",
        "name": "Bherna Village Wi-Fi Router",
        "author": "forsen",
        "version": "1.0.0",
        "category": "Gameplay Tweaks",
        "created": "2026-01-19",
        "updated": "2026-11-15",
        "tags": "bherna village wifi router joke bootleg",
        "text": (
            "<p>Places a glowing router next to the Bherna quest counter. "
            "Barroth now drops 4G instead of Carapace, and your connection "
            "to online hunts is somehow 30% worse for comedic accuracy.</p>"
            "<p>Comes with a blinking green light and a password nobody "
            "remembers.</p>"
        ),
        "description": (
            "Places a glowing router in Bherna. Barroth now drops 4G "
            "instead of Carapace."
        ),
        "screens": [
            "Router in Bherna Village",
            "Barroth dropping 4G",
        ],
        "files": [
            {"id": "9200031", "name": "BhernaWifiRouter_v1.0.0.zip",
             "version": "1.0.0", "date": "2026-11-15"},
        ],
    },
    {
        "id": "9100005",
        "name": "Valstrax But It's A KFC Delivery Drone",
        "author": "Handburger",
        "version": "3.1.4",
        "category": "Models & Textures",
        "created": "2025-09-30",
        "updated": "2026-10-30",
        "tags": "valstrax meme kfc delivery drone bootleg models",
        "text": (
            "<p>The ambush dragon now delivers drumsticks. Valstrax's "
            "rocket dive is a red-and-white striped delivery box and its "
            "battle theme plays two notes of a jingle.</p>"
            "<ul><li>All Valstrax armour and weapon parts recoloured</li>"
            "<li>New delivery box projectile</li>"
            "<li>Dive bomb now includes a side of fries</li></ul>"
        ),
        "description": (
            "The ambush dragon now delivers drumsticks. Valstrax's rocket "
            "dive is a red-and-white striped delivery box."
        ),
        "screens": [
            "Delivery drone Valstrax",
            "Drumstick dive bomb",
            "Striped delivery box",
            "Valstrax in flight",
        ],
        "files": [
            {"id": "9200041", "name": "ValstraxKFCDrone_v3.1.4.zip",
             "version": "3.1.4", "date": "2026-10-30", "manifest": True,
             "filler": 240000},
        ],
    },
    {
        "id": "9100006",
        "name": "Hot Springs Palico Swimsuit Calendar",
        "author": "forsen",
        "version": "1.0.0",
        "category": "Skins",
        "created": "2026-05-05",
        "updated": "2026-09-24",
        "tags": "palico hot springs calendar restricted blur test",
        "restricted": True,
        "text": (
            "<p>A 12-month calendar of Palicoes in tiny swimsuits, pinned "
            "above the Bherna quest counter.</p>"
            "<p>This page is flagged as <b>restricted</b> so the "
            "'Blur sensitive images' toggle has something to blur for QA. "
            "Nothing sensitive here: the pictures are solid colour test "
            "cards with captions.</p>"
        ),
        "description": (
            "Flagged restricted so the blur toggle can be QA-tested: a "
            "calendar of Palicoes in tiny swimsuits."
        ),
        "screens": [
            "Month 1: Tiny Umbrella",
            "Month 6: Floatie Felyne",
        ],
        "files": [
            {"id": "9200051", "name": "PalicoSwimsuitCalendar_v1.0.0.zip",
             "version": "1.0.0", "date": "2026-09-24"},
        ],
    },
    {
        "id": "9100007",
        "name": "Guildmarm's 4K PowerPoint Presentation",
        "author": "Handburger",
        "version": "4.0.0",
        "category": "Skins",
        "created": "2025-04-01",
        "updated": "2026-09-01",
        "tags": "guildmarm powerpoint textures 4k bootleg big file",
        "text": (
            "<p>Replaces the Bherna quest board with Guildmarm's 4K "
            "PowerPoint presentation about your hunting habits.</p>"
            "<p>The archive carries 1.4 MB of uncompressed slide deck, so "
            "it is also the file to pick when testing big download sizes "
            "and the size sort.</p>"
        ),
        "description": (
            "Replaces the quest board with a 4K slide deck about your "
            "hunting habits. The largest file in the demo catalog."
        ),
        "screens": [
            "Slide 1: You Died To A Bulldrome",
            "Slide 14: Please Use Traps",
        ],
        "files": [
            {"id": "9200061", "name": "Guildmarm4KPowerPoint_v4.0.0.zip",
             "version": "4.0.0", "date": "2026-09-01", "manifest": True,
             "filler": 1400000},
        ],
    },
    {
        "id": "9100008",
        "name": "MHGU But Every Sound Is A Rajang Roar",
        "author": "forsen",
        "version": "1.1.1",
        "category": "Music & Audio",
        "created": "2026-02-14",
        "updated": "2026-08-19",
        "tags": "rajang roar audio music sound replacement bootleg",
        "text": (
            "<p>Every sound in the game is replaced by a Rajang roar, "
            "including the menu clicks, the cat sounds and the victory "
            "theme. Headphones not recommended.</p>"
        ),
        "description": (
            "Every sound in the game is a Rajang roar, including menu "
            "clicks and cat sounds."
        ),
        "screens": [
            "Volume warning: all roars",
        ],
        "files": [
            {"id": "9200071", "name": "EverySoundIsRajang_v1.1.1.zip",
             "version": "1.1.1", "date": "2026-08-19"},
        ],
    },
    {
        "id": "9100009",
        "name": "Hyper Silver Rathalos But He Pays Rent",
        "author": "Handburger",
        "version": "2.0.0",
        "category": "Gameplay Tweaks",
        "created": "2025-08-08",
        "updated": "2026-07-30",
        "tags": "silver rathalos hyper joke rent bootleg",
        "text": (
            "<p>Hyper Silver Rathalos has finally started paying rent, so "
            "he now appears in Low Rank quests to hand over a monthly "
            "deposit of Zenny.</p>"
            "<p>He still flashes red and ruins your day, just with "
            "paperwork this time.</p>"
        ),
        "description": (
            "Hyper Silver Rathalos now pays rent. Appears in Low Rank "
            "quests to hand over a monthly deposit."
        ),
        "screens": [
            "Rathalos handing over rent",
            "Monthly deposit receipt",
        ],
        "files": [
            {"id": "9200081", "name": "RentPayingRathalos_v2.0.0.zip",
             "version": "2.0.0", "date": "2026-07-30", "manifest": True},
            {"id": "9200082", "name": "RentPayingRathalos_v1.0.0.zip",
             "version": "1.0.0", "date": "2026-03-03"},
        ],
    },
    {
        "id": "9100010",
        "name": "Nakarkos Second-Hand Furniture Outlet",
        "author": "forsen",
        "version": "0.6.2",
        "category": "Models",
        "created": "2026-03-22",
        "updated": "2026-07-05",
        "tags": "nakarkos furniture models silly bootleg",
        "text": (
            "<p>Nakarkos now runs a mildly haunted furniture outlet out of "
            "the Wyvern's End. Sells slightly chewed sofas, tentacle lamps "
            "and one very suspicious bone cabinet.</p>"
        ),
        "description": (
            "Nakarkos runs a mildly haunted second-hand furniture outlet "
            "out of the Wyvern's End."
        ),
        "screens": [
            "Storefront with tentacle lamp",
            "Slightly chewed sofa",
            "Bone cabinet, gently used",
        ],
        "files": [
            {"id": "9200091", "name": "NakarkosFurnitureOutlet_v0.6.2.zip",
             "version": "0.6.2", "date": "2026-07-05"},
        ],
    },
    {
        "id": "9100011",
        "name": "Bootleg Hi-Res Texture Pack (2 Parts)",
        "author": "Handburger",
        "version": "3.0.0",
        "category": "Textures",
        "created": "2025-12-01",
        "updated": "2026-06-11",
        "tags": "textures hd pack parts multi-file bootleg",
        "text": (
            "<p>A two-part hi-res texture pack. Tick Part 1 and Part 2 "
            "together, then add both to the queue: they merge into one mod "
            "when installed.</p>"
            "<p>The older full v2.9 archive is kept on the page for "
            "history and should not show up as a current file.</p>"
        ),
        "description": (
            "Two-part hi-res texture pack. Add both parts to the queue "
            "and they merge into one mod on install."
        ),
        "screens": [
            "Part 1: hub textures",
            "Part 2: monster textures",
        ],
        "files": [
            {"id": "9200101",
             "name": "BootlegTextures_Part1of2_v3.0.0.zip",
             "version": "3.0.0", "date": "2026-06-11", "filler": 520000},
            {"id": "9200102",
             "name": "BootlegTextures_Part2of2_v3.0.0.zip",
             "version": "3.0.0", "date": "2026-06-11", "exefs": True},
            {"id": "9200103", "name": "BootlegTextures_v2.9.0_full.zip",
             "version": "2.9.0", "date": "2025-12-01"},
        ],
    },
    {
        "id": "9100012",
        "name": "Cursed Mod (Under Construction)",
        "author": "forsen",
        "version": "0.0.1",
        "category": "Gameplay Tweaks",
        "created": "2026-04-01",
        "updated": "2026-05-02",
        "tags": "cursed wip construction marker policy test",
        "text": (
            "<p>This page carries the author's work-in-progress marker "
            "&lt;&amp;*hotdog^&gt; so dreamSort refuses to download it and "
            "the preview strips the marker out.</p>"
        ),
        "description": (
            "A page with the work-in-progress marker, so the download is "
            "blocked with the under-construction message."
        ),
        "screens": [
            "Do not feed the WIP",
        ],
        "files": [
            {"id": "9200111", "name": "CursedMod_v0.0.1.zip",
             "version": "0.0.1", "date": "2026-05-02"},
        ],
    },
    {
        "id": "9100013",
        "name": "Ancient Bootleg Dump (Unsupported)",
        "author": "Handburger",
        "version": "0.0.0-bootleg",
        "category": "Misc",
        "created": "2026-01-05",
        "updated": "2026-03-15",
        "tags": "iso raw dump unsupported policy test",
        "text": (
            "<p>A raw disc image dump from a cursed flea market. dreamSort "
            "will refuse to install it because .iso is not an archive it can "
            "open, which is exactly what this entry is here to test.</p>"
        ),
        "description": (
            "A raw .iso dump: the page passes the game check but the file "
            "gate blocks it as not installable."
        ),
        "screens": [
            "Mystery disc from a flea market",
        ],
        "files": [
            {"id": "9200121", "name": "bootleg_dump.iso",
             "version": "0.0.0-bootleg", "date": "2026-03-15", "raw": True},
        ],
    },
    {
        "id": "9100014",
        "name": "FPS Counter But It Counts Down",
        "author": "forsen",
        "version": "1.2.0",
        "category": "Recomp Plugins",
        "created": "2026-04-18",
        "updated": "2026-12-01",
        "tags": "recomp forge plugin fps counter bootleg",
        "text": (
            "<p>A Forge plugin for MHGU Recomp that shows your FPS, except "
            "it always counts down from 30 and judges you silently.</p>"
            "<p>The archive ships romFS plugin content under "
            "romfs/nativeNX/plugins so the Recomp view picks up the .nro "
            "after install.</p>"
        ),
        "description": (
            "A Forge plugin for MHGU Recomp that counts your FPS down "
            "from 30 and judges you."
        ),
        "screens": [
            "FPS: 27 and falling",
            "Plugin loaded in Recomp",
        ],
        "files": [
            {"id": "9200131", "name": "DownCountingFPS_v1.2.0.zip",
             "version": "1.2.0", "date": "2026-12-01", "manifest": True,
             "plugin": True},
        ],
    },
    {
        "id": "9100015",
        "name": "No Screenshots Mod",
        "author": "Handburger",
        "version": "1.0.0",
        "category": "Gameplay Tweaks",
        "created": "2026-02-02",
        "updated": "2026-04-09",
        "tags": "no screenshots empty gallery test",
        "text": (
            "<p>A perfectly normal tweak with zero screenshots, so the "
            "gallery empty state has something to show.</p>"
        ),
        "description": (
            "A perfectly normal tweak with zero screenshots, for the "
            "empty gallery state."
        ),
        "screens": [],
        "files": [
            {"id": "9200141", "name": "NoScreenshotsMod_v1.0.0.zip",
             "version": "1.0.0", "date": "2026-04-09"},
        ],
    },
]

_TOOLS = [
    {
        "id": "9300001",
        "name": "Bootleg Save File Scrambler",
        "author": "forsen",
        "version": "0.3.0",
        "category": "Save Editors",
        "created": "2026-01-10",
        "updated": "2026-10-08",
        "tags": "save editor bootleg tool",
        "text": (
            "<p>Opens your save file, renames every Palico to 'Bootleg', "
            "and claims the checksum is fine.</p>"
        ),
        "description": (
            "Opens your save file and renames every Palico to 'Bootleg'."
        ),
        "screens": [
            "Save editor main window",
        ],
        "files": [
            {"id": "9300101", "name": "BootlegSaveScrambler_v0.3.0.zip",
             "version": "0.3.0", "date": "2026-10-08",
             "exe": "BootlegSaveScrambler.exe"},
        ],
    },
    {
        "id": "9300002",
        "name": "Palico Screenshot Sorter 3000",
        "author": "Handburger",
        "version": "1.0.1",
        "category": "Utilities",
        "created": "2025-10-10",
        "updated": "2026-12-05",
        "tags": "screenshots sorter utility tool bootleg",
        "text": (
            "<p>Sorts your screenshots into folders named after whichever "
            "monster ruined the shot.</p>"
        ),
        "description": (
            "Sorts your screenshots into folders named after whichever "
            "monster ruined the shot."
        ),
        "screens": [
            "Sorter 3000 dashboard",
            "Sorted: Bulldrome folder",
        ],
        "files": [
            {"id": "9300102", "name": "PalicoSorter3000_v1.0.1.zip",
             "version": "1.0.1", "date": "2026-12-05",
             "exe": "PalicoSorter3000.exe"},
        ],
    },
]


def _ts(text):
    # "YYYY-MM-DD" -> UTC epoch seconds
    moment = datetime.strptime(str(text), "%Y-%m-%d").replace(
        tzinfo=timezone.utc)
    return int(moment.timestamp())


def _slug(text):
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in str(text).lower())
    while "--" in cleaned:
        cleaned = cleaned.replace("--", "-")
    return cleaned.strip("-") or "mod"


def _image_url(spec, index):
    return "https://images.gamebanana.com/demo/%s/%d.png" % (
        spec["id"], index)


def _filler(size, *seed_parts):
    rng = random.Random(":".join(str(part) for part in seed_parts))
    return rng.randbytes(int(size))


def _readme(spec):
    lines = [
        "DREAMSORT OFFLINE DEMO CATALOG",
        "Bootleg showcase mod: %s" % spec["name"],
        "Author: %s   Version: %s" % (spec["author"], spec["version"]),
        "",
        spec["description"],
        "",
        "This archive was generated locally for QA testing.",
        "",
    ]
    return "\n".join(lines).encode("utf-8")


def _manifest_text(spec, file_spec):
    manifest = {
        "manifest_version": CURRENT_MANIFEST_VERSION,
        "id": "bootleg/%s" % _slug(spec["name"]),
        "name": spec["name"],
        "authors": [spec["author"]],
        "version": str(file_spec.get("version") or spec["version"]),
        "description": spec["description"],
        "page_url": "https://gamebanana.com/mods/%s" % spec["id"],
    }
    return json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"


def _archive_bytes(spec, file_spec):
    # every file is a real zip built in memory, deterministic per file id
    if file_spec.get("raw"):
        return (b"DREAMSORT-OFFLINE-BOOTLEG-DUMP\n"
                + _filler(2048, spec["id"], "raw:" + file_spec["id"]))
    slug = _slug(spec["name"])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        def write(name, data, stored=False):
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.compress_type = (zipfile.ZIP_STORED if stored
                                  else zipfile.ZIP_DEFLATED)
            archive.writestr(info, data)

        exe = file_spec.get("exe")
        if exe:
            write(exe, b"MZ\x90\x00dreamSort offline demo executable stub\n")
            write("README.txt", _readme(spec))
        else:
            if file_spec.get("manifest"):
                write("manifest.json", _manifest_text(spec, file_spec))
            if file_spec.get("plugin"):
                write("romfs/nativeNX/plugins/%s.nro" % slug,
                      b"NRO0" + _filler(2048, spec["id"], "nro"))
            if file_spec.get("exefs"):
                write("exefs/%s.pchtxt" % slug,
                      "@nsobid-BOOTLEG%s\n00000000 00000000\n" % spec["id"])
            base = "romfs/data/bootleg/%s/" % slug
            write(base + "readme_%s.txt" % file_spec["id"], _readme(spec))
            write(base + "%s_%s.bin" % (slug, file_spec["id"]),
                  _filler(384, spec["id"], file_spec["id"]))
            filler = int(file_spec.get("filler") or 0)
            if filler:
                write(base + "textures_4k_%s.bin" % file_spec["id"],
                      _filler(filler, spec["id"],
                              file_spec["id"] + ":filler"), stored=True)
    return buffer.getvalue()


def _wrap(text, metrics, max_width, max_lines):
    words = str(text or "").split()
    lines, line = [], ""
    truncated = False
    for word in words:
        trial = (line + " " + word).strip()
        if not line or metrics.horizontalAdvance(trial) <= max_width:
            line = trial
            continue
        lines.append(line)
        line = word
        if len(lines) == max_lines:
            truncated = True
            line = ""
            break
    if line and len(lines) < max_lines:
        lines.append(line)
    elif line:
        truncated = True
    if not lines:
        lines = [""]
    if truncated:
        lines[-1] = lines[-1] + "\u2026"
    return lines


def _png(image):
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def _elide(text, font, max_width):
    metrics = QFontMetrics(font)
    return metrics.elidedText(str(text or ""), Qt.ElideRight, int(max_width))


def _render_showcase(spec, index):
    # 16:9 bootleg cover drawn in code; each screenshot gets its own hue
    width, height = IMAGE_WIDTH, IMAGE_HEIGHT
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor(30, 30, 30))
    hue = (int(spec["id"]) * 7 + index * 41) % 360
    screens = spec.get("screens") or [""]
    total = max(1, len(screens))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    gradient = QLinearGradient(0, 0, width, height)
    gradient.setColorAt(0.0, QColor.fromHsv(hue, 150, 96))
    gradient.setColorAt(1.0, QColor.fromHsv((hue + 38) % 360, 200, 44))
    painter.fillRect(0, 0, width, height, gradient)

    painter.save()
    painter.translate(width / 2.0, height / 2.0)
    painter.rotate(-16)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(255, 255, 255, 24))
    for offset in range(-460, 480, 92):
        painter.drawRect(offset, -300, 34, 600)
    painter.restore()

    card = QRectF(34, 34, width - 68, height - 68)
    painter.setBrush(QColor(0, 0, 0, 76))
    painter.setPen(QPen(QColor(255, 235, 205, 180), 2.0))
    painter.drawRoundedRect(card, 16.0, 16.0)

    badge_font = QFont()
    badge_font.setPixelSize(13)
    badge_font.setBold(True)
    badge_font.setLetterSpacing(QFont.AbsoluteSpacing, 1.6)
    painter.setFont(badge_font)
    painter.setPen(QColor(255, 235, 205, 225))
    painter.drawText(QRectF(54, 48, width - 108, 22),
                     Qt.AlignLeft | Qt.AlignVCenter,
                     "OFFLINE DEMO SHOWCASE")
    if spec.get("restricted"):
        painter.setPen(QColor(255, 183, 77))
        painter.drawText(QRectF(54, 48, width - 108, 22),
                         Qt.AlignRight | Qt.AlignVCenter,
                         "RESTRICTED \u00b7 BLUR TEST")

    title_font = QFont()
    title_font.setPixelSize(34)
    title_font.setBold(True)
    painter.setFont(title_font)
    title_metrics = QFontMetrics(title_font)
    title_lines = _wrap(spec["name"], title_metrics, width - 130, 2)
    line_height = title_metrics.height()
    block = line_height * len(title_lines)
    y = (height - block) / 2.0 - 12
    painter.setPen(QColor(255, 235, 205))
    for text_line in title_lines:
        painter.drawText(QRectF(60, y, width - 120, line_height),
                         Qt.AlignHCenter | Qt.AlignVCenter, text_line)
        y += line_height

    caption_font = QFont()
    caption_font.setPixelSize(17)
    caption_font.setItalic(True)
    painter.setFont(caption_font)
    painter.setPen(QColor(255, 213, 74))
    caption = str(screens[index % len(screens)] if screens else "")
    painter.drawText(QRectF(60, y + 10, width - 120, 28),
                     Qt.AlignHCenter | Qt.AlignVCenter,
                     _elide(caption, caption_font, width - 140))

    footer_font = QFont()
    footer_font.setPixelSize(12)
    painter.setFont(footer_font)
    painter.setPen(QColor(255, 235, 205, 190))
    footer = "BOOTLEG #%s  \u00b7  by %s  \u00b7  %d / %d" % (
        spec["id"], spec["author"], index + 1, total)
    painter.drawText(QRectF(54, height - 78, width - 108, 20),
                     Qt.AlignLeft | Qt.AlignVCenter, footer)
    painter.end()
    return _png(image)


class _DemoRequestHandler(BaseHTTPRequestHandler):
    # serves the generated zip archives on loopback only
    server_version = "dreamSortDemo/1.0"

    def do_GET(self):
        data = self.server.demo_client.archive_for_path(self.path)
        if data is None:
            self.send_error(404, "Not Found")
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("ETag", '"%s"' % hashlib.md5(data).hexdigest())
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def log_message(self, *_args):
        pass


class DemoGameBananaClient(GameBananaClient):
    # offline stand-in with the live client's surface and data shapes

    is_demo = True

    def __init__(self):
        super().__init__(timeout=5)
        self._archives = {}
        self._images = {}
        self._lock = threading.Lock()
        self._server = None
        self._base_url = ""

    # server

    def _ensure_server(self):
        with self._lock:
            if self._base_url:
                return self._base_url
            server = ThreadingHTTPServer(("127.0.0.1", 0),
                                         _DemoRequestHandler)
            server.daemon_threads = True
            server.demo_client = self
            thread = threading.Thread(
                target=server.serve_forever, name="dreamSortDemoFiles",
                daemon=True)
            thread.start()
            self._server = server
            self._base_url = "http://127.0.0.1:%d" % server.server_address[1]
            return self._base_url

    def close(self):
        with self._lock:
            server = self._server
            self._server = None
            self._base_url = ""
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except OSError:
                pass

    def archive_for_path(self, path):
        parts = str(path or "").split("?", 1)[0].strip("/").split("/")
        if len(parts) != 2 or parts[0] != "dl" or parts[1] not in _FILE_SPECS:
            return None
        try:
            return self._archive(parts[1])
        except GBError:
            return None

    # search

    def _record(self, spec, tool=False):
        tags = str(spec.get("tags") or "")
        searchable = ("%s %s" % (spec["name"], tags)).casefold()
        screens = spec.get("screens") or []
        record = {
            "mod_id": spec["id"],
            "name": spec["name"],
            "searchable": searchable,
            "updated_at": str(spec["updated"]),
            "created_at": _ts(spec["created"]),
            "modified_at": _ts(spec["updated"]),
            "category": spec["category"],
            "restricted": bool(spec.get("restricted")),
            "page_url": "https://gamebanana.com/%s/%s" % (
                "tools" if tool else "mods", spec["id"]),
            "preview_image_url": (_image_url(spec, 0) if screens else ""),
        }
        if tool:
            record.update({"tool_id": spec["id"], "kind": "tool"})
        return record

    def _search(self, specs, query, limit, tool=False):
        query = str(query or "").strip().casefold()
        matches = []
        for spec in specs:
            record = self._record(spec, tool=tool)
            if query and query not in record["searchable"]:
                continue
            matches.append(record)
            if limit is not None and len(matches) >= limit:
                break
        return matches

    def search_mods(self, query="", limit=None):
        return self._search(_MODS, query, limit)

    def search_tools(self, query="", limit=None):
        return self._search(_TOOLS, query, limit, tool=True)

    # profiles

    def _archive(self, file_id):
        file_id = str(file_id)
        with self._lock:
            data = self._archives.get(file_id)
        if data is not None:
            return data
        entry = _FILE_SPECS.get(file_id)
        if entry is None:
            raise GBError("GameBanana returned 404 for that page.",
                          status=404, retryable=False, gone=True)
        spec, file_spec = entry
        data = _archive_bytes(spec, file_spec)
        with self._lock:
            self._archives[file_id] = data
        return data

    def _profile(self, spec, tool=False):
        screens = [_image_url(spec, index)
                   for index in range(len(spec.get("screens") or []))]
        files = []
        for file_spec in spec["files"]:
            data = self._archive(file_spec["id"])
            files.append({
                "id": file_spec["id"],
                "name": file_spec["name"],
                "size": len(data),
                "date": str(_ts(file_spec.get("date") or spec["updated"])),
                "version": str(file_spec.get("version") or spec["version"]),
                "md5": hashlib.md5(data).hexdigest(),
                "url": "%s/dl/%s" % (self._ensure_server(), file_spec["id"]),
                "integrations": [],
            })
        profile = {
            "mod_id": spec["id"],
            "name": spec["name"],
            "author": spec["author"],
            "version": spec["version"],
            "updated_at": str(spec["updated"]),
            "page_url": "https://gamebanana.com/%s/%s" % (
                "tools" if tool else "mods", spec["id"]),
            "game": dict(GAME),
            "category": spec["category"],
            "super_category": "Tools" if tool else "Mods",
            "restricted": bool(spec.get("restricted")),
            "description": spec["description"],
            "text": spec["text"],
            "preview_image_url": screens[0] if screens else "",
            "screenshot_urls": screens,
            "files": files,
            "remote_install": False,
        }
        if tool:
            profile.update({"tool_id": spec["id"], "kind": "tool"})
        return profile

    def fetch_profile(self, mod_id, force=False):
        spec = _MOD_BY_ID.get(str(mod_id))
        if spec is None:
            raise GBError("GameBanana returned 404 for that page.",
                          status=404, retryable=False, gone=True)
        return self._profile(spec)

    def fetch_profile_meta(self, mod_id, force=False):
        return self.fetch_profile(mod_id), {"http": 200}

    def fetch_tool_profile(self, tool_id, force=False):
        spec = _TOOL_BY_ID.get(str(tool_id))
        if spec is None:
            raise GBError("GameBanana returned 404 for that page.",
                          status=404, retryable=False, gone=True)
        return self._profile(spec, tool=True)

    def probe_file(self, file_id):
        file_id = str(file_id)
        entry = _FILE_SPECS.get(file_id)
        if entry is None:
            raise GBError("Could not reach that download link: unknown "
                          "demo file.")
        spec, file_spec = entry
        return {"id": file_id, "name": file_spec["name"], "size": 0,
                "date": "",
                "url": "%s/dl/%s" % (self._ensure_server(), file_id),
                "md5": "", "integrations": []}

    # images

    def fetch_image(self, image_url, max_bytes=20 * 1024 * 1024):
        entry = _IMAGE_SPECS.get(str(image_url))
        if entry is None:
            raise GBError("Could not load a GameBanana image: unknown demo "
                          "image.", retryable=False)
        spec, index = entry
        data = self._image(str(image_url), spec, index)
        try:
            cap = int(max_bytes)
        except (TypeError, ValueError):
            cap = 0
        if cap > 0 and len(data) > cap:
            raise GBError("The GameBanana image exceeds the requested size "
                          "limit.", retryable=False)
        return data

    def _image(self, url, spec, index):
        with self._lock:
            data = self._images.get(url)
        if data is None:
            with _RENDER_LOCK:
                data = _render_showcase(spec, index)
            with self._lock:
                self._images[url] = data
        return data


def _registry():
    files, images = {}, {}
    for spec in _MODS + _TOOLS:
        for file_spec in spec["files"]:
            files[file_spec["id"]] = (spec, file_spec)
        for index in range(len(spec.get("screens") or [])):
            images[_image_url(spec, index)] = (spec, index)
    return files, images


_FILE_SPECS, _IMAGE_SPECS = _registry()
_MOD_BY_ID = {spec["id"]: spec for spec in _MODS}
_TOOL_BY_ID = {spec["id"]: spec for spec in _TOOLS}


def demo_client():
    # one shared loopback-backed client for the life of the process, so
    # queued downloads keep working after the dialog closes
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is None:
            _CLIENT = DemoGameBananaClient()
        return _CLIENT


def demo_enabled():
    # debug switch: env var wins, else the download_view.demo config pref
    env = os.environ.get(ENV_FLAG)
    if env is not None and str(env).strip() != "":
        return str(env).strip().lower() not in ("0", "false", "no", "off")
    try:
        data = read_config().get("download_view")
    except Exception:
        return False
    return bool(data.get("demo")) if isinstance(data, dict) else False


_UNREACHABLE_CODES = {
    int(ErrorCode.NETWORK_UNREACHABLE), int(ErrorCode.NETWORK_TIMEOUT),
    int(ErrorCode.HTTP_STATUS), int(ErrorCode.RATE_LIMITED),
}


def is_unreachable_message(message):
    # dreamSort errors carry their catalog number as the [E<code>] prefix;
    # network, timeout, HTTP and rate-limit failures mean the site is down
    text = str(message or "")
    match = re.match(r"\s*\[E(\d+)\]", text)
    if match:
        return int(match.group(1)) in _UNREACHABLE_CODES
    lowered = text.lower()
    return ("could not reach" in lowered or "timed out" in lowered)