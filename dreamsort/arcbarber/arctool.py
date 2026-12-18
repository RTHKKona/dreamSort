#!/usr/bin/env python3
# My barber!
# based on arcBarber v2

import argparse, atexit, multiprocessing, os, re, shutil, struct, subprocess, sys, tempfile, zipfile, zlib
from concurrent.futures import ProcessPoolExecutor
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

HEAD, ENTRY, ALIGN, NAME_FIELD = 12, 80, 0x8000, 64

class ArcError(Exception): pass

def _u16(b, o): return struct.unpack_from("<H", b, o)[0]
def _u32(b, o): return struct.unpack_from("<I", b, o)[0]

@dataclass
class Entry:
    name: str
    type: int
    csize: int
    sf: int
    offset: int
    blob: bytes
    def name_bytes(self) -> bytes:
        raw = self.name.encode("latin-1")
        if len(raw) >= NAME_FIELD:
            raise ArcError(f"name too long ({len(raw)} bytes): {self.name!r}")
        return raw + b"\0" * (NAME_FIELD - len(raw))

@dataclass
class Arc:
    version: int
    entries: list = field(default_factory=list)
    def find(self, name, type_):
        for e in self.entries:
            if e.type == type_ and e.name == name: return e
        return None

# ---- read / write (matches arcmerge.c) ---------------------------------

def read_arc(path: Path, load_blobs=True) -> Arc:
    data = path.read_bytes()
    if len(data) < HEAD: raise ArcError(f"{path}: too short")
    if data[:4] != b"ARC\0": raise ArcError(f"{path}: bad magic {data[:4]!r}")
    version, n = _u16(data, 4), _u16(data, 6)
    if HEAD + n * ENTRY > len(data): raise ArcError(f"{path}: table past end")
    entries = []
    for i in range(n):
        p = HEAD + i * ENTRY
        raw = data[p:p + NAME_FIELD]
        nul = raw.find(b"\0")
        if nul < 0: raise ArcError(f"{path}: entry {i} name not null-terminated")
        name = raw[:nul].decode("latin-1")
        type_, csize, sf, off = _u32(data, p + 64), _u32(data, p + 68), _u32(data, p + 72), _u32(data, p + 76)
        if off + csize > len(data): raise ArcError(f"{path}: {name!r} past end")
        blob = data[off:off + csize] if load_blobs else b""
        entries.append(Entry(name, type_, csize, sf, off, blob))
    return Arc(version, entries)

def read_arc_table(path: Path) -> Arc:
    size = path.stat().st_size
    with path.open("rb") as f:
        head = f.read(HEAD)
        if len(head) < HEAD: raise ArcError(f"{path}: too short")
        if head[:4] != b"ARC\0": raise ArcError(f"{path}: bad magic {head[:4]!r}")
        version, n = _u16(head, 4), _u16(head, 6)
        if HEAD + n * ENTRY > size: raise ArcError(f"{path}: table past end")
        table = f.read(n * ENTRY)
    if len(table) < n * ENTRY: raise ArcError(f"{path}: truncated table")
    entries = []
    for i in range(n):
        p = i * ENTRY
        raw = table[p:p + NAME_FIELD]
        nul = raw.find(b"\0")
        if nul < 0: raise ArcError(f"{path}: entry {i} name not null-terminated")
        name = raw[:nul].decode("latin-1")
        type_, csize, sf, off = _u32(table, p + 64), _u32(table, p + 68), _u32(table, p + 72), _u32(table, p + 76)
        if off + csize > size: raise ArcError(f"{path}: {name!r} past end")
        entries.append(Entry(name, type_, csize, sf, off, b""))
    return Arc(version, entries)

def write_arc(arc: Arc, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(arc_bytes(arc)); tmp.replace(path)

def arc_bytes(arc: Arc) -> bytes:
    # Build the serialized archive in memory (write_arc writes it to disk).
    n = len(arc.entries)
    if n > 0xFFFF: raise ArcError(f"too many entries: {n}")
    data_start = (HEAD + n * ENTRY + ALIGN - 1) // ALIGN * ALIGN
    offsets, pos = [], data_start
    for e in arc.entries: offsets.append(pos); pos += len(e.blob)
    if pos > 0xFFFFFFFF: raise ArcError("archive > 4 GiB")
    buf = bytearray(pos)
    buf[0:4] = b"ARC\0"
    struct.pack_into("<HH", buf, 4, arc.version, n)
    for i, e in enumerate(arc.entries):
        p = HEAD + i * ENTRY
        buf[p:p + NAME_FIELD] = e.name_bytes()
        struct.pack_into("<IIII", buf, p + 64, e.type, len(e.blob), e.sf, offsets[i])
        buf[offsets[i]:offsets[i] + len(e.blob)] = e.blob
    return bytes(buf)

# ---- compression: zlib streams, confirmed by runtime/hle/inflate.c ------

_METHODS = ("zlib", "deflate", "gzip")
_WBITS = {"zlib": 15, "deflate": -15, "gzip": 31}

def decompress(blob: bytes, method: str) -> bytes:
    if method == "none": return blob
    return zlib.decompress(blob, _WBITS[method])  # (zlib verifies Adler-32)

def compress(raw: bytes, method: str, level=9) -> bytes:
    if method == "none": return raw
    co = zlib.compressobj(level, zlib.DEFLATED, _WBITS[method])
    return co.compress(raw) + co.flush()

def _roundtrips(blob: bytes, method: str) -> bool:
    try:
        raw = decompress(blob, method)
        return decompress(compress(raw, method), method) == raw
    except zlib.error:
        return False

def _try_decompress(blob: bytes, method: str):
    if method == "none":
        return blob
    try:
        return zlib.decompress(blob, _WBITS[method])
    except zlib.error:
        return None

def classify(arc: Arc):
    out = []
    for e in arc.entries:
        m = "none"
        for c in _METHODS:
            if _try_decompress(e.blob, c) is not None:
                m = c
                break
        out.append(m)
    return out

# ---- sf layout (empirical) ---------------------------------------------

# name: (size_mask, flag_shift); flag_shift 32 == no flag bits
_SF_LAYOUTS = {
    "size":       (0xFFFFFFFF, 32),
    "size-low31": (0x7FFFFFFF, 31),
    "size-low30": (0x3FFFFFFF, 30),
    "size-low28": (0x0FFFFFFF, 28),
    "size-low27": (0x07FFFFFF, 27),
}

def detect_sf_layout(arc: Arc, methods):
    fits = []
    for name, (smask, fshift) in _SF_LAYOUTS.items():
        ok, flags = True, set()
        for e, m in zip(arc.entries, methods):
            expected = e.csize if m == "none" else len(decompress(e.blob, m))
            if (e.sf & smask) != expected: ok = False; break
            if fshift < 32: flags.add(e.sf >> fshift)
        if ok:
            uniform = next(iter(flags)) if len(flags) == 1 else None
            fits.append({"layout": name, "smask": smask, "fshift": fshift,
                         "flags": uniform, "capacity": (1 << fshift) - 1 if fshift < 32 else 0xFFFFFFFF})
    return fits

def choose_layout(fits, need_size: int = 0):
    # Prefer a uniform flag field, then the largest size capacity that still holds need_size.
    good = [f for f in fits if f["flags"] is not None and need_size <= f["capacity"]]
    if not good: return None
    return max(good, key=lambda f: f["capacity"])

def make_sf(layout: dict, raw_size: int, flags: int) -> int:
    if raw_size > layout["capacity"]: raise ArcError(f"size {raw_size} exceeds layout {layout['layout']!r}")
    return ((flags << layout["fshift"]) if layout["fshift"] < 32 else 0) | raw_size

# ---- same()/merge() mirrors, for verify -------------------------------

def same(a: Entry, b: Entry) -> bool:
    return a.type == b.type and a.csize == b.csize and a.sf == b.sf and a.blob == b.blob

def simulate_partial(game: Arc, partial: Arc) -> bool:
    if game.version != partial.version: return False
    shared = sum(1 for ge in game.entries if partial.find(ge.name, ge.type))
    return 0 < shared < len(game.entries)

def simulate_merge(game: Arc, prev: Arc, mod: Arc) -> Arc:
    if game.version != prev.version or game.version != mod.version: raise ArcError("version mismatch")
    res = [Entry(e.name, e.type, e.csize, e.sf, 0, e.blob) for e in prev.entries]
    for me in mod.entries:
        base = game.find(me.name, me.type)
        if base and same(base, me): continue
        r = next((re for re in res if re.type == me.type and re.name == me.name), None)
        if r is None: res.append(Entry(me.name, me.type, me.csize, me.sf, 0, me.blob))
        else: r.csize, r.sf, r.blob = me.csize, me.sf, me.blob
    return Arc(prev.version, res)

# ---- commands ----------------------------------------------------------

def cmd_inspect(args):
    arc = read_arc(Path(args.archive))
    methods = classify(arc)
    kinds = Counter(methods)
    print(f"version={arc.version} entries={len(arc.entries)} methods={dict(kinds)}")
    fits = detect_sf_layout(arc, methods)
    if fits:
        for f in fits:
            print(f"  sf layout {f['layout']:<10} flags={'uniform '+hex(f['flags']) if f['flags'] is not None else 'vary':<12}"
                  f" capacity={f['capacity']:#x}")
    else:
        print("  sf layouts: NONE (sizes disagree with every candidate mask)")
    print()
    want = (args.find or "").lower()
    for e, m in zip(arc.entries, methods):
        if want and want not in e.name.lower(): continue
        raw = len(decompress(e.blob, m)) if m != "none" else e.csize
        print(f"  {e.name[:44]:<44} type={e.type:#010x} {m:<5} csize={e.csize:>9} sf={e.sf:#010x} raw={raw:>9}")
    return 0

def cmd_self_test(args):
    arc = read_arc(Path(args.archive))
    for m in _METHODS:
        ok = sum(1 for e in arc.entries if _roundtrips(e.blob, m))
        print(f"  {m:<8} round-trips: {ok}/{len(arc.entries)}")
    return 0

def cmd_build(args):
    game = read_arc(Path(args.game))
    comp = args.compression
    if comp != "zlib":
        print(f"[build] WARNING: compression={comp}; the game's inflate() is zlib 1.2.8 and expects zlib streams. "
              f"Entries written as {comp} will fail to inflate in-game.", file=sys.stderr)
    methods = classify(game)
    if comp == "auto":
        comp = "zlib" if all(m == "zlib" for m in methods) else Counter(methods).most_common(1)[0][0]
    print(f"[build] compression: {comp}")

    fits = detect_sf_layout(game, methods)
    layout = None if args.sf_layout == "auto" else next((f for f in fits if f["layout"] == args.sf_layout), None)
    if args.sf_layout != "auto" and not layout:
        raise ArcError(f"--sf-layout {args.sf_layout!r} does not fit this archive")
    if layout is None and fits:
        layout = choose_layout(fits)
        if layout:
            print(f"[build] sf layout: {layout['layout']} flags=0x{layout['flags']:x} (detected; verify in-game for resizes/additions)")
    if not fits:
        print("[build] sf layout: UNKNOWN — resizes/additions cannot be encoded; same-size replacements still fine")

    types = {}
    for spec in args.type:
        name, _, ts = spec.partition("=")
        if not ts: raise ArcError(f"--type needs NAME=TYPE: {spec!r}")
        types[name] = int(ts, 0)

    partial, n_rep, n_add = [], 0, 0
    for spec in args.replace:
        name, _, host = spec.partition("=")
        if not host: raise ArcError(f"--replace needs NAME=PATH: {spec!r}")
        t = types.pop(name, None)
        matches = [e for e in game.entries if e.name == name and (t is None or e.type == t)]
        if not matches: raise ArcError(f"--replace: {name!r} not in game")
        if len(matches) > 1:
            raise ArcError(f"--replace: {name!r} ambiguous; use --type {name}=0xNN (types {[hex(x.type) for x in matches]})")
        orig = matches[0]
        m = methods[game.entries.index(orig)]
        raw_old = decompress(orig.blob, m) if m != "none" else orig.blob
        raw_new = Path(host).read_bytes()
        if raw_new == raw_old:
            print(f"[build] {name}: unchanged, skipped"); continue
        new_blob = compress(raw_new, comp)
        if len(raw_new) == len(raw_old):
            new_sf = orig.sf  # (size and flags unchanged: always safe)
        else:
            if not args.allow_resize: raise ArcError(f"--replace: {name}: raw {len(raw_old)} -> {len(raw_new)}; --allow-resize")
            if not layout: raise ArcError(f"--replace: {name}: size changed but sf layout unknown; --sf-layout")
            _, flags = layout["smask"], layout["fshift"]  # (flags from the chosen layout)
            new_sf = make_sf(layout, len(raw_new), layout["flags"])
        partial.append(Entry(name, orig.type, len(new_blob), new_sf, 0, new_blob))
        n_rep += 1
        print(f"[build] replace {name}: raw {len(raw_old)}->{len(raw_new)}, stored {orig.csize}->{len(new_blob)}")

    for spec in args.add:
        name, _, host = spec.partition("=")
        if not host: raise ArcError(f"--add needs NAME=PATH: {spec!r}")
        if name not in types: raise ArcError(f"--add: --type {name}=0xNN required")
        t = types.pop(name)
        if game.find(name, t): raise ArcError(f"--add: {name!r} type {t:#x} already in game; use --replace")
        if any(e.name == name and e.type == t for e in partial): raise ArcError(f"--add: duplicate {name!r}")
        if not layout: raise ArcError(f"--add: sf layout unknown; --sf-layout")
        raw = Path(host).read_bytes()
        blob = compress(raw, comp)
        sf = make_sf(layout, len(raw), layout["flags"])
        partial.append(Entry(name, t, len(blob), sf, 0, blob))
        n_add += 1
        print(f"[build] add {name} type={t:#x}: raw {len(raw)}, stored {len(blob)}, sf={sf:#x}")

    if types: raise ArcError(f"--type for unknown names: {list(types)}")
    if not partial: raise ArcError("nothing to write")

    shared = sum(1 for ge in game.entries if any(pe.name == ge.name and pe.type == ge.type for pe in partial))
    lacks = len(game.entries) - shared
    if shared == 0 or lacks == 0:
        why = "shares no game entry" if shared == 0 else "covers every game entry"
        print(f"[build] WARNING: partial {why}; arc_partial() is false -> merge() will REPLACE, not merge")
        if not args.force: raise ArcError("refusing to write; --force to override")
    else:
        print(f"[build] arc_partial() true: {shared}/{len(game.entries)} game entries kept, {len(partial)} partial entries")

    if args.dry_run:
        print(f"[build] dry run: {len(partial)} entries ({n_rep} replaced, {n_add} added)")
        for e in partial:
            print(f"  {e.name!r} type={e.type:#x} csize={e.csize} sf={e.sf:#x}")
        return 0
    write_arc(Arc(game.version, partial), Path(args.output))
    read_arc(Path(args.output))  # sanity check
    print(f"[build] wrote {len(partial)} entries to {args.output}")
    return 0

def cmd_verify(args):
    game = read_arc(Path(args.game)); part = read_arc(Path(args.partial))
    if game.version != part.version:
        print(f"[verify] FAIL: version mismatch (game {game.version}, partial {part.version})"); return 1
    if not simulate_partial(game, part):
        shared = sum(1 for ge in game.entries if any(pe.name == ge.name and pe.type == ge.type for pe in part.entries))
        print(f"[verify] FAIL: arc_partial() false ({'no shared' if shared == 0 else 'covers all'}); merge() REPLACES"); return 1
    merged = simulate_merge(game, game, part)
    print(f"[verify] OK: arc_merge() -> {len(merged.entries)} entries (game {len(game.entries)}, partial {len(part.entries)})")
    methods = classify(game)
    for pe in part.entries:
        if not any(_roundtrips(pe.blob, m) for m in _METHODS) and pe.csize != 0:
            print(f"[verify] WARNING: {pe.name!r} is not a valid zlib stream (the game's inflate will fail)")
    return 0

def _nesting_from_romfs(arc_path: Path) -> Path:
    # Path components after the 'romfs' directory (any case), incl. the arc filename.
    parts = arc_path.parts
    low = [p.lower() for p in parts]
    if "romfs" not in low:
        return Path(arc_path.name)
    return Path(*parts[low.index("romfs") + 1:])

def _norm(name: str) -> str:
    # Entry name normalized for matching: forward slashes, no empty components.
    # Real MHGU arcs store entry names with BACKSLASHES (sound\se\pl\vo\...),
    # so matching must treat / and \ as the same separator.
    return "/".join(p for p in name.replace("\\", "/").split("/") if p)

def _describe_candidates(arc: Arc, needle: str, limit: int = 10) -> str:
    # For the no-match error: show real entry names so the user can pass --match.
    low = needle.lower()
    hits = [e.name for e in arc.entries if low in _norm(e.name).lower()]
    if hits:
        shown = hits[:limit]
        more = f" ... and {len(hits) - limit} more" if len(hits) > limit else ""
        return "names containing that filename:\n    " + "\n    ".join(repr(n) for n in shown) + more
    samples = [e.name for e in arc.entries[:5]]
    return "sample entry names:\n    " + "\n    ".join(repr(n) for n in samples)

# ---- output safety -----------------------------------------------------

def _inside(parent: Path, child: Path) -> bool:
    # True when child resolves inside parent (or equals it).
    pr, cr = parent.resolve(), child.resolve()
    return pr in cr.parents or cr == pr

def _ensure_no_input_overwrite(dst: Path, inputs) -> None:
    # Refuse to write an output over any input file - outputs must never
    # clobber or delete an original .arc or a source file.
    dr = dst.resolve()
    for p in inputs:
        if dr == Path(p).resolve():
            raise ArcError(f"refusing to overwrite an input file: {dst}")

# ---- archive inputs ----------------------------------------------------

_ARCHIVE_EXTS = (".zip", ".7z")
_extract_seq = 0

def _fresh_dir(tmp_root: Path, tag: str) -> Path:
    global _extract_seq
    _extract_seq += 1
    d = tmp_root / f"{tag}{_extract_seq}"
    d.mkdir(parents=True, exist_ok=True)
    return d

_7Z_MODE: Optional[str] = None  # None=undecided, ""=unavailable, "py7zr"|"exe"
_7Z_EXE: Optional[str] = None

def _resolve_7z() -> bool:
    global _7Z_MODE, _7Z_EXE
    if _7Z_MODE is not None:
        return _7Z_MODE != ""
    try:
        import py7zr  # noqa: F401
        _7Z_MODE = "py7zr"
        return True
    except ImportError:
        pass
    for cand in (shutil.which("7z"), shutil.which("7za"),
                 r"C:\Program Files\7-Zip\7z.exe",
                 r"C:\Program Files (x86)\7-Zip\7z.exe"):
        if cand and Path(cand).is_file():
            _7Z_MODE, _7Z_EXE = "exe", cand
            return True
    _7Z_MODE = ""
    return False

def _extract_into(zp: Path, dest: Path) -> None:
    # Extract one archive's members into dest (zip via stdlib, 7z via 7-Zip/py7zr).
    dest.mkdir(parents=True, exist_ok=True)
    if zp.suffix.lower() == ".zip":
        with zipfile.ZipFile(zp) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                target = dest / info.filename
                if dest.resolve() not in target.resolve().parents:
                    print(f"[trim] SKIP  {zp.name}: unsafe zip member {info.filename!r} (path traversal)")
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    else:  # .7z
        if not _resolve_7z():
            raise ArcError("trim: .7z needs 7-Zip installed or 'pip install py7zr'")
        if _7Z_MODE == "py7zr":
            import py7zr
            with py7zr.SevenZipFile(zp) as z:
                z.extractall(dest)
        else:
            subprocess.run([_7Z_EXE, "x", "-y", f"-o{dest}", str(zp)],
                           check=True, capture_output=True)

def _extract_members(zp: Path, tmp_root: Path, depth: int):
    # Extract one archive into a fresh temp dir and yield every contained file as
    # (real_path, virtual_path), recursing into nested .zip/.7z archives. virtual_path
    # is the member path inside the archive (its folder nesting).
    dest = _fresh_dir(tmp_root, "x")
    _extract_into(zp, dest)
    yield from _walk_tree(dest, dest, tmp_root, depth)

def _walk_tree(root: Path, vbase: Path, tmp_root: Path, depth: int):
    # Yield (real_path, virtual_path) for every file under root; virtual_path is
    # relative to vbase. Nested archives are expanded, depth-bounded.
    for p in sorted(root.iterdir()):
        if p.is_dir():
            yield from _walk_tree(p, vbase, tmp_root, depth)
        elif p.suffix.lower() in _ARCHIVE_EXTS and depth < 5:
            yield from _extract_members(p, tmp_root, depth + 1)
        else:
            yield (p, str(p.relative_to(vbase)))

# ---- tree anchoring ----------------------------------------------------
#
# A tree may be handed over at any level: the romfs folder, the nativeNX
# folder inside it, or the plain contents of nativeNX (arc/, sound/, ...).
# A mod can also WRAP another mod - an "HD" pack inside a mod folder carries
# its own romfs\nativeNX again, so the wrapper pair can appear a second time
# deeper down. Anchoring therefore takes the LAST romfs level, not the first
# one; with only the first level removed, a nested tree keys as
# 'HD/romfs/nativeNX/arc/...' and matches nothing, which silently turns a
# trim into "copy every full arc whole".
# Nothing assumes an 'arc' folder: every .arc anywhere under the root counts.

_WRAPPER_DIRS = {"romfs", "nativenx"}  # levels a dropped tree may or may not include (lowercase!)

def _split_rel(rel: str):
    return [p for p in rel.replace("\\", "/").split("/") if p]

def _anchor_parts(parts):
    # Game-relative parts of an arc path. Wrapper levels are recognised as the
    # pair 'romfs/nativeNX', never as a lone folder named 'romfs' - arcs can carry
    # such a folder deeper down in their real names, and cutting there would make
    # two different arcs key alike. A mod that wrapped another mod repeats that
    # pair below the top, so the LAST pair wins.
    parts = list(parts)
    while parts and parts[0].lower() in _WRAPPER_DIRS:  # the level it was dropped at
        parts.pop(0)
    last = None
    for i in range(len(parts) - 1):
        if parts[i].lower() == "romfs" and parts[i + 1].lower() == "nativenx":
            last = i
    if last is not None:
        parts = parts[last + 2:]
        while parts and parts[0].lower() in _WRAPPER_DIRS:
            parts.pop(0)
    return parts

def _tree_rel(root: Path, arc_abs: Path) -> str:
    # Path of an arc inside a data tree, anchored at the outermost 'romfs' folder
    # when the tree sits below one (so drops at romfs, romfs/nativeNX or deeper all
    # agree), otherwise relative to the root itself.
    rparts = [p.lower() for p in root.resolve().parts]
    aparts = list(arc_abs.resolve().parts)
    if "romfs" in rparts:
        return "/".join(aparts[rparts.index("romfs") + 1:])
    return str(arc_abs.resolve().relative_to(root.resolve())).replace("\\", "/")

def _canon_key(rel: str) -> str:
    # Matching key: the same arc keys identically whether the tree came as
    # romfs/, romfs/nativeNX/, nativeNX/, the contents of nativeNX, or a mod
    # that wrapped another mod (romfs/nativeNX/HD/romfs/nativeNX/...).
    return "/".join(_anchor_parts(_split_rel(rel)))

def _mod_rel(mod_root: Path, arc_abs: Path) -> str:
    # Matching key for a mod arc.
    return _canon_key(_tree_rel(mod_root, arc_abs))

def _game_rel(game_root: Path, arc_abs: Path) -> str:
    # Matching key for a game arc.
    return _canon_key(_tree_rel(game_root, arc_abs))

# last path component of every game key -> keys, so a source can be checked
# against paths the game already has even when its tree starts too deep
def _tail_index(gmap: dict):
    idx = {}
    for k in gmap:
        idx.setdefault(k.rsplit("/", 1)[-1], []).append(k)
    return idx

# the pack that turns up with folders missing from the front (eng/arc/ev/x.arc
# where the game keeps nativeNX/eng/arc/ev/x.arc) and still expects a trim:
# drops leading folders a level at a time and takes the game path only when
# exactly one arc ends that way. returns (path, key, head) or None
def _angry_customer(gmap: dict, tails: dict, parts, noted, tag="trim"):
    for i in range(1, len(parts)):
        if parts[i].lower() in _WRAPPER_DIRS:
            continue
        tail = parts[i:]
        want = "/" + "/".join(tail).lower()
        hits = [k for k in tails.get(tail[-1].lower(), ())
                if k.endswith(want) and k != want[1:]]
        if not hits:
            continue
        if len(hits) == 1:
            k = hits[0]
            head = k[:-len(want)]
            if noted is not None and head not in noted:
                noted.add(head)
                print(f"[{tag}] note: '{'/'.join(tail)}' is in the game as "
                      f"'{head}/{'/'.join(tail)}' - this source is missing '{head}/' in front")
            return gmap[k][0], k, head
        print(f"[{tag}] note: {'/'.join(tail)} fits {len(hits)} game paths "
              f"({', '.join(sorted(hits)[:3])}) - left as a new arc", file=sys.stderr)
        break
    return None

# original for a mod arc: (path, key, head) or (None, None, None). the anchored
# key comes first, then every other plausible anchoring, so a tree nested one
# level too deep still resolves; head stays None unless the source was dropped
# without its leading folders, in which case the game supplies them
def _lookup_original(gmap: dict, mod_root: Path, arc_abs: Path, tails=None, noted=None, tag="trim"):
    rel = _tree_rel(mod_root, arc_abs)
    parts = _split_rel(rel)
    cands = [_canon_key(rel)]
    # v2 trees keep a mod's partials under partial/<name>/: the namespace has to
    # come off before the arc can be matched to the game's copy
    anchored = _anchor_parts(parts)
    if len(anchored) >= 2 and anchored[0].lower() == "partial":
        tail = "/".join(anchored[2:])
        if tail and tail not in cands:
            cands.append(tail)
    # a nested wrapper can also be read from any deeper boundary: try each
    for j in range(len(parts) - 1, -1, -1):
        if parts[j].lower() in _WRAPPER_DIRS:
            tail = "/".join(parts[j + 1:])
            if tail and tail not in cands:
                cands.append(tail)
    whole = "/".join(parts)
    if whole and whole not in cands:
        cands.append(whole)
    for k in cands:
        hit = gmap.get(k.lower())
        if hit:
            return hit[0], k, None
    # nothing where the source claims: it may start below the real tree
    if tails and parts and parts[0].lower() not in _WRAPPER_DIRS:
        return _angry_customer(gmap, tails, parts, noted, tag) or (None, None, None)
    return None, None, None

def _warn_nested(root: Path, arcs, tag: str) -> None:
    # Say so once when the source repeats the romfs/nativeNX wrapper (a mod that
    # wrapped another mod). Silent in the normal case.
    for a in arcs:
        parts = _split_rel(_tree_rel(root, a))
        if sum(1 for p in parts if p.lower() == "romfs") > 1:
            print(f"[{tag}] note: source tree is nested (romfs/nativeNX appears more than "
                  f"once) - anchoring on the deepest romfs level")
            return

def _nesting_of(root: Path, arc_abs: Path, tag: str = "") -> str:
    # Output nesting for an arc: nativeNX/<game-relative path>. A tree handed
    # over without any romfs/nativeNX wrapper (just nativeNX's own contents) gets
    # nativeNX re-added, so the partial still lands where the game looks for it.
    rel = _tree_rel(root, arc_abs)
    parts = _split_rel(rel)
    anchored = _anchor_parts(parts)
    # v2 trees namespace each mod's partials under partial/<name>/: that level is
    # bookkeeping, not a path the game has, so it never survives into an output
    if len(anchored) >= 2 and anchored[0].lower() == "partial":
        anchored = anchored[2:]
    if not anchored:
        raise ArcError(f"cannot place {arc_abs}: path is all wrapper folders")
    if tag and not any(p.lower() in _WRAPPER_DIRS for p in parts):
        print(f"[{tag}] note: {root} has no romfs/nativeNX wrapper - "
              f"nesting under nativeNX/{'/'.join(anchored)}", file=sys.stderr)
    return "/".join(["nativeNX"] + anchored)

def _rel_under_nx(nesting: str) -> str:
    # nativeNX/arc/x.arc -> arc/x.arc (the path the game itself uses).
    parts = _split_rel(nesting)
    if parts and parts[0].lower() == "nativenx":
        parts = parts[1:]
    return "/".join(parts)

def _dest(out_root: Path, name: str, nesting: str, partial: bool, flat: bool = False) -> Path:
    # Where one output file lands inside a mod folder.
    #
    # partial=True : an arc the game already has, trimmed to its differences ->
    # romfs/nativeNX/partial/<name>/<path under nativeNX>. The mod's own
    # name is repeated so several mods' partials can share one tree
    # without two of them writing over the same arc.
    # partial=False: an arc the game does not have, shipped whole ->
    # romfs/nativeNX/<path under nativeNX> (the game must find a file it
    # did not have at that exact path).
    # flat=True    : the pre-v2 layout, <nesting> for both (--flat).
    if not partial or flat:
        return out_root / "romfs" / nesting
    return out_root / "romfs" / "nativeNX" / "partial" / name / _rel_under_nx(nesting)

# loose files: everything that is not a mod arc. Forge plugins live here
# (nativeNX/plugins/<name>.nro + .ini), as do mod manifests - every step used to
# drop them on the floor because it only ever looked for '*.arc'.
_EXEFS = "exefs"  # loader-owned: a mod that ships one is a fork, never copied

# suffixes that are never arc entries. Stem matching ignores the extension, so a
# plugin sharing an entry's stem (em001_00.nro vs area_link\em001_00) would be
# found and shoved into an arc; these never enter the match at all.
_NOT_ENTRY_SUFFIXES = {".nro", ".nss", ".nso", ".nsp", ".nca", ".elf", ".kip",
                       ".ini", ".json", ".yml", ".yaml", ".toml", ".md", ".txt",
                       ".log", ".bat", ".cmd", ".ps1", ".sh", ".pchtxt", ".ips",
                       ".forge"}

def _loose_files(root: Path):
    # (path, reason) for every file that is not a mod arc. reason None: pass it
    # through; 'exefs': refuse it.
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        parts = [x.lower() for x in p.relative_to(root).parts]
        if _EXEFS in parts:
            yield p, _EXEFS
        elif p.suffix.lower() != ".arc":
            yield p, None

def _scan_entries(path: Path):
    # Read only the entry table of an arc (fast index pass for bulk).
    try:
        with open(path, "rb") as f:
            hdr = f.read(12)
            if len(hdr) < 12 or hdr[:4] != b"ARC\0":
                return None
            count = struct.unpack_from("<H", hdr, 6)[0]
            f.seek(12)
            body = f.read(count * 80)
    except OSError:
        return None
    if len(body) != count * 80:
        return None
    ents = []
    for i in range(count):
        p = i * 80
        name = body[p:p + 64].split(b"\0")[0].decode("latin-1")
        typ = struct.unpack_from("<I", body, p + 64)[0]
        ents.append((name, typ))
    return ents

def _bulk_worker(task):
    rel, arc_path, items, comp_mode, sf_layout_arg = task
    arc = read_arc(Path(arc_path))
    methods = classify(arc)
    fits = detect_sf_layout(arc, methods)
    if sf_layout_arg != "auto":
        layout = next((f for f in fits if f["layout"] == sf_layout_arg), None)
        if not layout:
            raise ArcError(f"--sf-layout {sf_layout_arg!r} does not fit {rel}")
    else:
        layout = choose_layout(fits) if fits else None
    pos_by_key = {}
    for i, e in enumerate(arc.entries):
        pos_by_key.setdefault((_norm(e.name), e.type), []).append(i)
    keep, n_inj, n_skip, consumed_all = [], 0, 0, set()
    msgs = []
    for fp, name, typ in items:
        key = (_norm(name), typ)
        cands = pos_by_key.get(key)
        if not cands:
            n_skip += 1
            why = ("already targeted by another file" if key in consumed_all
                   else f"entry {name!r} type={typ:#x} not present in {rel}")
            msgs.append(f"[bulk] SKIP  {Path(fp).name}: {why}")
            continue
        consumed_all.add(key)
        pos = cands.pop(0)
        e = arc.entries[pos]
        raw = Path(fp).read_bytes()
        oldraw = decompress(e.blob, methods[pos]) if methods[pos] != "none" else e.blob
        method = ("none" if methods[pos] == "none" else "zlib") if comp_mode == "auto" else comp_mode
        blob = compress(raw, method)
        if len(raw) == len(oldraw):
            sf = e.sf
        elif layout:
            sf = make_sf(layout, len(raw), layout["flags"])
        else:
            n_skip += 1
            msgs.append(f"[bulk] SKIP  {Path(fp).name}: size changed but sf layout unknown for {rel}; --sf-layout")
            continue
        keep.append(Entry(e.name, e.type, len(blob), sf, 0, blob))
        n_inj += 1
    out_bytes = arc_bytes(Arc(arc.version, keep)) if keep else None
    return (rel, out_bytes, n_inj, n_skip, msgs)

def cmd_bulk(args):
    # Bulk inject: a folder of replacement files, or a single .zip/.7z archive,
    # (any type) -> partial arcs for every affected game arc. Files may mirror the
    # entry path (sound/se/pl/vo/...) or be loose (matched by filename stem);
    # --arc restricts matching to one arc when a name exists in several.
    game_root, files_root = Path(args.game), Path(args.files)
    if not game_root.is_dir(): raise ArcError(f"bulk: game root not found: {game_root}")
    is_archive = files_root.is_file() and files_root.suffix.lower() in _ARCHIVE_EXTS
    if not files_root.is_dir() and not is_archive:
        raise ArcError(f"bulk: files root not found (need a folder, or a .zip/.7z file): {files_root}")
    restrict = _norm(args.arc).lower() if args.arc else None
    by_path, by_stem = {}, {}
    index, out_by_rel = {}, {}
    for a in sorted(p for p in game_root.rglob("*.arc") if p.is_file()):
        rel = str(a.relative_to(game_root)).replace("\\", "/")
        rel_l = rel.lower()
        out_rel = _nesting_of(game_root, a, tag="bulk")
        if restrict and rel_l != restrict and out_rel.lower() != restrict:
            continue
        ents = _scan_entries(a)
        if ents is None:
            continue
        index[rel_l] = ents
        out_by_rel[rel_l] = out_rel
        for name, typ in ents:
            nl = _norm(name).lower()
            by_path.setdefault(nl, []).append((rel, name, typ))
            by_stem.setdefault(nl.split("/")[-1].split(".")[0], []).append((rel, name, typ))
    if not index:
        raise ArcError(f"bulk: no .arc files {'(matching --arc ' + args.arc + ') ' if args.arc else ''}under the game root")
    tmp_root = Path(tempfile.mkdtemp(prefix="arcbulk_"))
    try:
        if is_archive:
            files = list(_extract_members(files_root, tmp_root, 0))
            if not files:
                raise ArcError(f"bulk: archive contains no files: {files_root}")
        else:
            files = list(_walk_tree(files_root, files_root, tmp_root, 0))
            if not files:
                raise ArcError(f"bulk: no files under {files_root}")
        if any(fp.suffix.lower() == ".arc" for fp, _ in files):
            raise ArcError(
                "bulk: the input contains full .arc files (a mod tree like "
                "romfs/nativeNX/arc/...). arc-bulk injects loose replacement files "
                "into arcs; it does not diff full arcs. To extract the differences "
                "from a full-arc mod, use arc-trim.bat - drop the game romfs root "
                "AND this folder/archive onto it.")
        # archives are often wrapped in a mod-named root folder - record a common
        # leading directory so path matching also works without that wrapper
        vparts = [tuple(v.replace("\\", "/").split("/")) for _, v in files]
        common = 0
        if vparts:
            first = vparts[0]
            maxc = min(len(p) for p in vparts)
            while common < maxc and all(p[common] == first[common] for p in vparts):
                common += 1
        assignments = {}
        unmatched, ambiguous, passthrough = [], [], []
        for fp, vrel in files:
            parts = [p for p in vrel.replace("\\", "/").split("/") if p]
            leaf_stem = Path(parts[-1]).stem.lower()
            # a plugin or a manifest sharing an entry's stem must never be matched
            # into an arc: stem matching ignores the extension, so this is the one
            # place where a .nro could otherwise end up inside em001_00
            if fp.suffix.lower() in _NOT_ENTRY_SUFFIXES:
                if len(parts) > 1:
                    passthrough.append((fp, vrel))
                    print(f"[bulk] COPY  {vrel}  (never an arc entry - copied as a file)")
                else:
                    print(f"[bulk] SKIP  {vrel}: a bare {fp.suffix} file carries no folder "
                          f"path, so there is nowhere to put it")
                continue
            cands = []
            if len(parts) > 1:  # file mirrors the entry path: sound/se/pl/vo/f01/wav/f01_00.mca
                cands += by_path.get("/".join(parts[:-1] + [leaf_stem]).lower(), [])
                if common and len(parts) - common >= 2:  # also without the shared wrapper dir
                    stripped = parts[common:]
                    cands += by_path.get("/".join(stripped[:-1] + [leaf_stem]).lower(), [])
            cands += by_stem.get(leaf_stem, [])
            uniq, seen = [], set()
            for c in cands:
                if c not in seen:
                    seen.add(c); uniq.append(c)
            if not uniq:
                if len(parts) > 1:  # a file with a tree of its own: keep it, path intact
                    passthrough.append((fp, vrel))
                    print(f"[bulk] COPY  {vrel}  (no arc entry matches - copied as a file)")
                else:
                    unmatched.append((vrel, "no entry found"))
            elif len(uniq) > 1:
                ambiguous.append((vrel, uniq))
            else:
                rel, name, typ = uniq[0]
                assignments.setdefault(rel, []).append((fp, name, typ))
        if getattr(args, "no_passthrough", False):
            passthrough = []
        for f, why in unmatched:
            print(f"[bulk] SKIP  {f}: {why}")
        for f, cs in ambiguous:
            shown = ", ".join(f"{c[1]!r} in {c[0]}" for c in cs[:4])
            print(f"[bulk] SKIP  {f}: ambiguous ({shown}) - restrict with --arc or mirror the entry path in the files folder")
        if not assignments and not passthrough:
            raise ArcError("bulk: nothing matched; see skips above")
        out_root = Path(args.out) if args.out else Path.cwd() / "mods" / (args.name or _mod_out_name(files_root))
        if _inside(game_root, out_root):
            raise ArcError(f"bulk: refusing to write inside the game romfs root: {out_root} "
                           f"(output must never touch the original arcs)")
        all_inputs = [game_root / rel for rel in index] + [fp for fp, _ in files]
        tot = dict(arcs=0, injected=0, skipped=0, bytes_out=0, loose=0)
        jobs = args.jobs or os.cpu_count() or 1
        tasks = []
        for rel, items in sorted(assignments.items()):
            dst = out_root / "romfs" / out_by_rel[rel.lower()]
            _ensure_no_input_overwrite(dst, all_inputs)  # fail fast, before any heavy work
            tasks.append((rel, str(game_root / rel), items, args.compression, args.sf_layout))
        if tasks:
            with ProcessPoolExecutor(max_workers=jobs) as ex:
                for rel, out_bytes, n_inj, n_skip, msgs in ex.map(_bulk_worker, tasks, chunksize=1):
                    for msg in msgs: print(msg)
                    if out_bytes is None:
                        continue
                    dst = out_root / "romfs" / out_by_rel[rel.lower()]
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if not args.dry_run:
                        dst.write_bytes(out_bytes)
                        read_arc(dst)
                        tot["bytes_out"] += dst.stat().st_size
                    tot["arcs"] += 1; tot["injected"] += n_inj; tot["skipped"] += n_skip
                    print(f"[bulk] {rel}: {n_inj} injected, {n_skip} skipped -> {dst}")
        # loose files that are not arc content (plugins, manifests): copied with their
        # own folder path, so a forge plugin dropped in the same batch still arrives
        for fp, vrel in passthrough:
            rel = "/".join(["nativeNX"] + _anchor_parts(_split_rel(vrel)))
            dst = out_root / "romfs" / rel
            _ensure_no_input_overwrite(dst, [fp])
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not args.dry_run:
                shutil.copyfile(fp, dst)
                tot["bytes_out"] += dst.stat().st_size
            tot["loose"] += 1
            print(f"[bulk] kept {rel}")
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    print(f"[bulk] done: {tot['arcs']} arcs, {tot['injected']} entries injected, "
          f"{tot['skipped']} skipped" + (f", {tot['loose']} loose file(s) copied" if tot["loose"] else ""))
    if tot["bytes_out"]:
        print(f"[bulk] output: {out_root} ({tot['bytes_out']} bytes) — copy into the game's data directory")
    return 0

def _sanitize_name(s: str) -> str:
    # Folder-name-safe version of a mod name; '' -> the 'MyMods' fallback.
    s = s.strip().lstrip(". ")
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", s).strip(" .")
    return s or "MyMods"

def _mod_out_name(src: Path) -> str:
    # Output folder name for one mod source, in priority order:
    # .zip/.7z -> the archive's own name (stem);
    # a mod folder -> the name of the folder that sits 1 level above its romfs dir;
    # any other folder -> the folder's own name;
    # fallback -> 'MyMods'.
    if src.is_file() and src.suffix.lower() in _ARCHIVE_EXTS:
        return _sanitize_name(src.stem)
    parts = src.resolve().parts
    for i, p in enumerate(parts):
        if p.lower() == "romfs" and i > 0:
            return _sanitize_name(parts[i - 1])
    return _sanitize_name(src.name)

def _unique_name(name: str, used: set) -> str:
    # De-duplicate output folder names (two 'mod.zip' sources -> mod, mod_2).
    base, i = name, 2
    while name.lower() in used:
        name, i = f"{base}_{i}", i + 1
    used.add(name.lower())
    return name

_MAX_SOURCE_DEPTH = 4  # a dropped tree may keep its romfs a few folders down

# any 'romfs' under this one (bounded), not just a direct child
def _holds_romfs(p: Path, depth=0) -> bool:
    if depth > _MAX_SOURCE_DEPTH:
        return False
    try:
        kids = sorted(p.iterdir())
    except OSError:
        return False
    for c in kids:
        if c.is_dir() and (c.name.lower() == "romfs" or _holds_romfs(c, depth + 1)):
            return True
    return False

# what marks a folder as the top of a data tree: romfs, or nativeNX straight inside
def _tree_marker(p: Path) -> bool:
    try:
        return any(c.is_dir() and c.name.lower() in ("romfs", "nativenx") for c in p.iterdir())
    except OSError:
        return False

def _is_mod_root(p: Path) -> bool:
    return _tree_marker(p) or _holds_romfs(p)

def _iter_mod_sources(path: Path):
    # archive -> itself; a tree (wrapper marker or arcs of its own) -> itself;
    # otherwise one level of children, where a child carrying a mod is queued
    # rather than skipped, however deep its romfs ended up
    p = Path(path)
    if p.is_file():
        if p.suffix.lower() in _ARCHIVE_EXTS:
            yield p
        return
    if not p.is_dir():
        return
    try:
        kids = sorted(p.iterdir())
    except OSError:
        return
    if _tree_marker(p) or any(c.is_file() and c.suffix.lower() == ".arc" for c in kids):
        yield p
        return
    n = 0
    for c in kids:
        if c.is_file() and c.suffix.lower() in _ARCHIVE_EXTS:
            yield c; n += 1
        elif c.is_dir() and _is_mod_root(c):
            yield c; n += 1
    if not n:
        yield p  # unknown folder: let _trim_one report precisely why it is not usable

def _extract_mod_archive(src: Path) -> Path:
    # Extract a mod archive into a temp dir (auto-cleaned at exit); returns the root.
    tmp = Path(tempfile.mkdtemp(prefix="arcmod_"))
    atexit.register(shutil.rmtree, tmp, ignore_errors=True)
    _extract_into(src, tmp / "x")
    return tmp / "x"

def _write_inject(args, arc: Arc, partial, arc_path: Path) -> int:
    if args.out:
        out = Path(args.out)
    else:
        nesting = _nesting_from_romfs(arc_path)
        if "romfs" not in [p.lower() for p in arc_path.parts]:
            print(f"[inject] WARNING: no 'romfs' in {arc_path}; nesting assumed to be just the filename",
                  file=sys.stderr)
        print(f"[inject] romfs nesting: {nesting}")
        out = Path.cwd() / "mods" / args.mod / "romfs" / nesting
    _ensure_no_input_overwrite(out, [arc_path, Path(args.file)])
    write_arc(Arc(arc.version, partial), out)
    read_arc(out)  # sanity check
    print(f"[inject] wrote {len(partial)} entry to {out}")
    return 0

def cmd_inject(args):
    arc_path, file_path = Path(args.arc), Path(args.file)
    if not arc_path.is_file(): raise ArcError(f"inject: arc not found: {arc_path}")
    if not file_path.is_file(): raise ArcError(f"inject: file not found: {file_path}")
    if arc_path.suffix.lower() != ".arc" and file_path.suffix.lower() == ".arc":
        arc_path, file_path = file_path, arc_path  # tolerate either drop order
    if args.match is None and arc_path.suffix.lower() == ".arc" and file_path.suffix.lower() == ".arc":
        raise ArcError("inject: both dropped files are .arc; drag one .arc and one file to add "
                       "(or pass --match to inject an .arc on purpose)")

    arc = read_arc(arc_path)
    methods = classify(arc)
    comp = args.compression
    if comp == "auto":
        comp = "zlib" if all(m == "zlib" for m in methods) else Counter(methods).most_common(1)[0][0]
    print(f"[inject] compression: {comp}")

    fits = detect_sf_layout(arc, methods)
    layout = None if args.sf_layout == "auto" else next((f for f in fits if f["layout"] == args.sf_layout), None)
    if args.sf_layout != "auto" and not layout:
        raise ArcError(f"--sf-layout {args.sf_layout!r} does not fit this archive")
    if layout is None and fits:
        layout = choose_layout(fits)
        if layout:
            print(f"[inject] sf layout: {layout['layout']} flags=0x{layout['flags']:x}")
    if not layout:
        print("[inject] sf layout: UNKNOWN - same-size replacements only; resizes/additions need --sf-layout")

    raw_new = file_path.read_bytes()
    t_arg = int(args.type, 0) if args.type else None

    if args.match:
        cands = [e for e in arc.entries if _norm(e.name) == _norm(args.match)]
        if t_arg is not None:
            cands = [e for e in cands if e.type == t_arg]
        if not cands:
            existing = [e for e in arc.entries if _norm(e.name) == _norm(args.match)]
            if existing:
                raise ArcError(f"inject: {args.match!r} exists with types "
                               f"{[hex(e.type) for e in existing]}; --type {hex(t_arg) if t_arg is not None else '?'} matches none")
            if t_arg is None:
                raise ArcError(f"inject: {args.match!r} not in arc; add a new entry with --match and --type 0xNN")
            if not layout:
                raise ArcError(f"inject: add {args.match!r}: sf layout unknown; --sf-layout")
            blob = compress(raw_new, comp)
            partial = [Entry(args.match, t_arg, len(blob), make_sf(layout, len(raw_new), layout["flags"]), 0, blob)]
            print(f"[inject] add {args.match} type={t_arg:#x}: raw {len(raw_new)}, stored {len(blob)}")
            return _write_inject(args, arc, partial, arc_path)
        if len(cands) > 1:
            raise ArcError(f"inject: {args.match!r} ambiguous: types {[hex(e.type) for e in cands]}; pass --type")
        orig = cands[0]
    else:
        fn = file_path.name.lower()
        fn_stem = Path(file_path.name).stem.lower()
        cands = [e for e in arc.entries
                 if Path(_norm(e.name).split("/")[-1].lower()).stem == fn_stem]
        if not cands:
            raise ArcError(f"inject: no entry in {arc_path.name} matches {file_path.name!r} "
                           f"(matched by filename or filename without extension).\n"
                           f"  {_describe_candidates(arc, file_path.name)}\n"
                           f"  pass --match <full/path/inside/arc> (or --match + --type 0xNN for a new entry)")
        if len(cands) > 1:
            names = ", ".join(f"{e.name} (type={e.type:#x})" for e in cands)
            raise ArcError(f"inject: {len(cands)} entries match {file_path.name!r}: {names}; "
                           f"pass --match <full/path/inside/arc>")
        orig = cands[0]

    m = methods[arc.entries.index(orig)]
    raw_old = decompress(orig.blob, m) if m != "none" else orig.blob
    if raw_new == raw_old:
        print(f"[inject] {orig.name}: unchanged, skipped")
        return 0
    blob = compress(raw_new, comp)
    if len(raw_new) == len(raw_old):
        sf = orig.sf
    else:
        if not layout:
            raise ArcError(f"inject: {orig.name}: raw {len(raw_old)} -> {len(raw_new)} but sf layout unknown; --sf-layout")
        sf = make_sf(layout, len(raw_new), layout["flags"])
    partial = [Entry(orig.name, orig.type, len(blob), sf, 0, blob)]
    print(f"[inject] {orig.name}: raw {len(raw_old)}->{len(raw_new)}, stored {len(blob)}, sf={sf:#x}")
    return _write_inject(args, arc, partial, arc_path)

def _trim_worker(task):
    # Diff one (mod arc, game arc) pair in a worker process. task: (mod_path, game_path, rel).
    # Returns (rel, partial_bytes_or_None, stats, messages) so the parent process owns all
    # writes. Byte-identical entries skip decompression entirely.
    m_path, o_path, rel = task
    m, o = Path(m_path), Path(o_path)
    marc, oarc = read_arc(m), read_arc(o)
    mm, om = classify(marc), classify(oarc)
    # original entries keyed by (normalized name, type); real arcs can hold duplicate
    # names with different types (e.g. the two snd_pl_vo_f01 entries) — consume on match
    omap = {}
    for e in oarc.entries:
        omap.setdefault((_norm(e.name), e.type), []).append(e)
    onames = {}
    for e in oarc.entries:
        onames.setdefault(_norm(e.name), set()).add(e.type)
    partial = []
    n_changed = n_added = n_identical = n_type_changed = 0
    msgs = []
    for e in marc.entries:
        key = (_norm(e.name), e.type)
        cands = omap.get(key)
        if cands is None:
            same_name = onames.get(_norm(e.name))
            if same_name is not None and e.type not in same_name:
                n_type_changed += 1
                msgs.append(f"[trim]   type changed: {e.name!r} {e.type:#x} "
                            f"(original has {sorted(hex(t) for t in same_name)})")
            else:
                n_added += 1
            partial.append(e)
            continue
        oentry = cands.pop(0)
        if e.blob == oentry.blob:
            n_identical += 1  # byte-identical stored payload -> same content, no inflate needed
            continue
        mi, oi = marc.entries.index(e), oarc.entries.index(oentry)
        mth, oth = mm[mi], om[oi]
        mraw = decompress(e.blob, mth) if mth != "none" else e.blob
        oraw = decompress(oentry.blob, oth) if oth != "none" else oentry.blob
        if mraw == oraw:
            n_identical += 1
        else:
            n_changed += 1
            partial.append(e)  # kept verbatim: name, type, sf, compressed bytes
    n_removed = sum(len(lst) for lst in omap.values())
    if n_removed:
        msgs.append(f"[trim]   WARNING: {n_removed} original entr(y/ies) missing from the mod arc "
                    f"— a partial arc cannot express deletions")
    # a path-keyed merge cannot tell two entries that share a name apart, and an added
    # entry needs a slot the game's arc does not have free: both silently break playback,
    # so hand over the whole arc instead of a partial that looks fine and plays nothing
    if partial:
        dup = {n for n, types in onames.items() if len(types) > 1}
        sheet_types = {e.type for e in oarc.entries if e.blob[:4] in (b"SBKR", b"SRQR")}
        why = None
        if n_added:
            why = f"{n_added} added entr(y/ies)"
        elif any(e.type in sheet_types for e in partial):
            why = "a changed cue sheet"
        elif dup & {_norm(e.name) for e in partial}:
            why = "entries sharing one name (" + ", ".join(sorted(dup)) + ")"
        if why:
            msgs.append(f"[trim]   {rel}: {why} -> keeping the WHOLE arc; a partial cannot "
                        f"express this without breaking the cue table")
            partial = list(marc.entries)
            note = f"(kept whole: {why})"
            msgs.append(f"[trim] {rel}: {len(marc.entries)} entries -> keep {len(partial)} {note}")
            return (rel, arc_bytes(Arc(marc.version, partial)),
                    (n_changed, n_added, n_identical, n_removed, n_type_changed), msgs)
    note = f"({n_changed} changed, {n_added} added, {n_identical} identical skipped"
    if n_type_changed: note += f", {n_type_changed} re-typed"
    note += ")"
    msgs.append(f"[trim] {rel}: {len(marc.entries)} entries -> keep {len(partial)} {note}")
    out_bytes = arc_bytes(Arc(marc.version, partial)) if partial else None
    return (rel, out_bytes, (n_changed, n_added, n_identical, n_removed, n_type_changed), msgs)

def _trim_one(game_root: Path, mod_src: Path, out_root: Path, args, name: str):
    # Trim one mod source (archive or folder) against the game root into out_root.
    # Returns the per-source totals dict.
    src = Path(mod_src)
    mod_root = _extract_mod_archive(src) if (src.is_file() and src.suffix.lower() in _ARCHIVE_EXTS) else src
    arcs = sorted(p for p in mod_root.rglob("*.arc") if p.is_file())
    if not arcs:
        raise ArcError(f"trim: no .arc files under {mod_root} "
                       f"(not a full-arc mod? use arc-bulk for loose replacement files)")
    if _inside(game_root, out_root):
        raise ArcError(f"trim: refusing to write inside the game romfs root: {out_root} "
                       f"(output must never touch the original arcs)")
    flat = bool(getattr(args, "flat", False))
    claimed = {}  # destination (lower) -> source, so two files never fight over one path

    def claim(dst: Path, origin) -> Path:
        key = str(dst).lower()
        other = claimed.get(key)
        if other is not None and other != origin:
            raise ArcError(f"trim: two files want the same output path\n  {dst}\n"
                           f"  from {other}\n  from {origin}")
        claimed[key] = origin
        return dst

    loose = []
    if not getattr(args, "no_passthrough", False):
        for f, why in _loose_files(mod_root):
            if why == _EXEFS:
                print(f"[trim] SKIP  {f.relative_to(mod_root)}: exefs/ belongs to the "
                      f"loader - a mod must never ship one")
                continue
            loose.append(f)

    gmap = {}
    for o in sorted(p for p in game_root.rglob("*.arc") if p.is_file()):
        gmap.setdefault(_game_rel(game_root, o).lower(), []).append(o)
    tails, noted = _tail_index(gmap), set()
    tot = dict(arcs=0, changed=0, added=0, identical=0, new=0, removed=0, type_changed=0,
               bytes_out=0, rerooted=0, loose=0)
    jobs = args.jobs or os.cpu_count() or 1
    tasks, new_arcs, matched = [], [], 0
    seen_rel = {}
    _warn_nested(mod_root, arcs, "trim")
    for m in arcs:
        o, key, head = _lookup_original(gmap, mod_root, m, tails, noted, "trim")
        if head is not None:
            tot["rerooted"] += 1
        if o is None:
            new_arcs.append((m, _nesting_of(mod_root, m)))
            continue
        matched += 1
        rel = _nesting_of(game_root, o)  # nest by where the original really lives
        if rel.lower() in seen_rel:
            print(f"[trim] note: {rel} occurs twice in the source - "
                  f"using the first copy ({m.name}), skipping "
                  f"{seen_rel[rel.lower()].name}")
            continue
        seen_rel[rel.lower()] = m
        dst = claim(_dest(out_root, name, rel, partial=True, flat=flat), m)
        _ensure_no_input_overwrite(dst, [m, o])  # fail fast, before any heavy work
        tasks.append((str(m), str(o), rel))
    for m, rel in new_arcs:  # brand-new arc: no original to diff against, ship it whole
        dst = claim(_dest(out_root, name, rel, partial=False, flat=flat), m)
        _ensure_no_input_overwrite(dst, [m])
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not args.dry_run:
            dst.write_bytes(m.read_bytes())
            read_arc(dst)
        tot["new"] += 1; tot["arcs"] += 1; tot["bytes_out"] += m.stat().st_size
        print(f"[trim] NEW   {rel}  (no original; copied whole)")
    if tasks:
        with ProcessPoolExecutor(max_workers=jobs) as ex:
            for rel, out_bytes, stats, msgs in ex.map(_trim_worker, tasks, chunksize=1):
                n_changed, n_added, n_identical, n_removed, n_type_changed = stats
                tot["arcs"] += 1; tot["changed"] += n_changed; tot["added"] += n_added
                tot["identical"] += n_identical; tot["removed"] += n_removed; tot["type_changed"] += n_type_changed
                for msg in msgs: print(msg)
                if out_bytes is None:
                    continue  # no differences -> this arc needs no mod file at all
                dst = _dest(out_root, name, rel, partial=True, flat=flat)
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not args.dry_run:
                    dst.write_bytes(out_bytes)
                    read_arc(dst)  # sanity check
                    tot["bytes_out"] += dst.stat().st_size
    # everything that is not an arc: plugins, manifests, any loose file the mod ships.
    # Copied verbatim, same tree, so a forge plugin travelling with an asset mod
    # still arrives instead of vanishing between trim and the game.
    if not getattr(args, "no_passthrough", False):
        for f in loose:
            rel = _nesting_of(mod_root, f, "trim")
            dst = claim(out_root / "romfs" / rel, f)
            _ensure_no_input_overwrite(dst, [f])
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not args.dry_run:
                shutil.copyfile(f, dst)
                tot["bytes_out"] += f.stat().st_size
            tot["loose"] += 1
            print(f"[trim] COPY  {rel}")
    if tot["arcs"] and tot["new"] == tot["arcs"]:
        print(f"[trim] WARNING: all {tot['arcs']} arcs were copied whole - nothing matched an original. "
              f"That output is a pack of FULL arcs, not a partial mod: check the game root "
              f"(first argument) and the folder nesting before shipping it")
    print(f"[trim] done: {tot['arcs']} arcs, {tot['changed']} changed, {tot['added']} added, "
          f"{tot['identical']} identical dropped, {tot['new']} new arcs, "
          f"{tot['removed']} removed-unexpressible, {tot['type_changed']} re-typed"
          + (f", {tot['loose']} loose file(s) copied" if tot["loose"] else ""))
    if tot["rerooted"]:
        print(f"[trim] note: {tot['rerooted']} arc(s) sat lower down the game tree than this "
              f"source does - matched anyway, but that pack is missing folders in front")
    if tot["bytes_out"]:
        print(f"[trim] output: {out_root} ({tot['bytes_out']} bytes) — copy this into the game's data directory")
    return tot

def cmd_trim(args):
    # Diff one or more mod sources of FULL arcs against the game's originals; write
    # partial arcs containing only changed/added entries (identical entries are
    # dropped). MOD may be one or more .zip/.7z archives or mod folders, or a folder
    # containing several of them - every source is queued and gets its own output
    # folder named after it (archive name / the folder 1 level above its romfs /
    # 'MyMods' as fallback). The game root is dropped once and reused for all.
    game_root = Path(args.game)
    if not game_root.is_dir(): raise ArcError(f"trim: game root not found: {game_root}")
    sources = []
    for p in args.mod:
        sources.extend(_iter_mod_sources(Path(p)))
    if not sources:
        raise ArcError("trim: no mod sources found (need .zip/.7z archives or mod folders)")
    used, named = set(), []
    for s in sources:
        # --name only makes sense for a single source (several sources each keep
        # their own name); ignoring it silently would be worse than honouring it
        base = args.name if (args.name and len(sources) == 1) else _mod_out_name(s)
        named.append((s, _unique_name(base, used)))
    multi = len(named) > 1
    out_parent = Path(args.out) if args.out else Path.cwd() / "mods"
    grand = dict(arcs=0, changed=0, added=0, identical=0, new=0, removed=0, type_changed=0,
                 bytes_out=0, rerooted=0, loose=0)
    ok = fail = 0
    for src, name in named:
        out_root = out_parent / name if multi else (out_parent if args.out else out_parent / name)
        print(f"[trim] === source: {name} ({src}) ===")
        try:
            tot = _trim_one(game_root, src, out_root, args, name)
        except ArcError as e:
            fail += 1
            print(f"[trim] ERROR  {name}: {e}", file=sys.stderr)
            continue
        ok += 1
        for k in grand: grand[k] += tot[k]
    if multi:
        print(f"[trim] all sources done: {ok} ok, {fail} failed — totals: "
              f"{grand['arcs']} arcs, {grand['changed']} changed, {grand['added']} added, "
              f"{grand['identical']} identical dropped, {grand['new']} new arcs, "
              f"{grand['loose']} loose file(s) copied")
    return 2 if (fail and not ok) else 0

def _merge_worker(task):
    # Overlay one partial mod arc onto its game original in a worker process.
    # task: (mod_path, game_path, rel). Returns (rel, full_bytes, stats, messages).
    m_path, o_path, rel = task
    m, o = Path(m_path), Path(o_path)
    oarc, marc = read_arc(o), read_arc(m)
    out_entries = list(oarc.entries)
    pos_by_key = {}
    for i, e in enumerate(oarc.entries):
        pos_by_key.setdefault((_norm(e.name), e.type), []).append(i)
    n_replaced = n_added = 0
    for e in marc.entries:
        cands = pos_by_key.get((_norm(e.name), e.type))
        if cands:
            out_entries[cands.pop(0)] = e  # overlay mod entry verbatim (blob, sf kept)
            n_replaced += 1
        else:
            out_entries.append(e)
            n_added += 1
    out_bytes = arc_bytes(Arc(oarc.version, out_entries))  # keep the game's version
    msgs = [f"[merge] {rel}: {len(oarc.entries)} orig entries -> {len(out_entries)} "
            f"({n_replaced} replaced, {n_added} added)"]
    return (rel, out_bytes, (n_replaced, n_added), msgs)

def cmd_merge(args):
    # Inverse of 'trim': overlay partial mod arcs onto the game's full arcs and
    # write back FULL arcs - every original entry, with the mod's entries replacing
    # matching ones and new ones appended. The mod input may be a folder OR a single
    # .zip/.7z archive.
    game_root, mod_root = Path(args.game), Path(args.mod)
    if not game_root.is_dir(): raise ArcError(f"merge: game root not found: {game_root}")
    is_archive = mod_root.is_file() and mod_root.suffix.lower() in _ARCHIVE_EXTS
    if not mod_root.is_dir() and not is_archive:
        raise ArcError(f"merge: mod root not found (need a folder, or a .zip/.7z file): {mod_root}")
    if is_archive:
        tmp = Path(tempfile.mkdtemp(prefix="arcmerge_"))
        atexit.register(shutil.rmtree, tmp, ignore_errors=True)
        dest = tmp / "x"
        _extract_into(mod_root, dest)
        mod_root = dest
    arcs = sorted(p for p in mod_root.rglob("*.arc") if p.is_file())
    if not arcs:
        raise ArcError(f"merge: no .arc files under {mod_root}")
    if args.out:
        out_root = Path(args.out)
    else:
        name = args.name or _mod_out_name(mod_root)
        out_root = Path.cwd() / "mods" / name
        if _inside(mod_root, out_root) or _inside(out_root, mod_root):
            # the default name is the input tree itself (regrowing a folder that
            # arc-trim wrote into mods\) - write beside it instead of into it
            out_root = Path.cwd() / "mods" / (name + "-full")
            print(f"[merge] note: '{name}' is the input tree - writing to "
                  f"'{out_root.name}' next to it instead")
    if _inside(game_root, out_root):
        raise ArcError(f"merge: refusing to write inside the game romfs root: {out_root} "
                       f"(output must never touch the original arcs)")
    gmap = {}
    for o in sorted(p for p in game_root.rglob("*.arc") if p.is_file()):
        gmap.setdefault(_game_rel(game_root, o).lower(), []).append(o)
    tails, noted = _tail_index(gmap), set()
    tot = dict(arcs=0, replaced=0, added=0, new=0, bytes_out=0, loose=0)
    jobs = args.jobs or os.cpu_count() or 1
    tasks, new_arcs, matched = [], [], 0
    seen_rel = {}
    claimed = {}

    def claim(dst: Path, origin) -> Path:
        key = str(dst).lower()
        other = claimed.get(key)
        if other is not None and other != origin:
            raise ArcError(f"merge: two files want the same output path\n  {dst}\n"
                           f"  from {other}\n  from {origin}")
        claimed[key] = origin
        return dst

    loose = []
    if not getattr(args, "no_passthrough", False):
        for f, why in _loose_files(mod_root):
            if why == _EXEFS:
                print(f"[merge] SKIP  {f.relative_to(mod_root)}: exefs/ belongs to the "
                      f"loader - a mod must never ship one")
                continue
            loose.append(f)
    _warn_nested(mod_root, arcs, "merge")
    for m in arcs:
        o, key, head = _lookup_original(gmap, mod_root, m, tails, noted, "merge")
        if o is None:
            new_arcs.append((m, _nesting_of(mod_root, m)))
            continue
        matched += 1
        rel = _nesting_of(game_root, o)  # nest by where the original really lives
        if rel.lower() in seen_rel:
            print(f"[merge] note: {rel} occurs twice in the source - "
                  f"using the first copy ({m.name}), skipping "
                  f"{seen_rel[rel.lower()].name}")
            continue
        seen_rel[rel.lower()] = m
        dst = claim(out_root / "romfs" / rel, m)
        _ensure_no_input_overwrite(dst, [o, m])  # fail fast, before any heavy work
        tasks.append((str(m), str(o), rel))
    for m, rel in new_arcs:  # no original: this partial IS the whole arc
        dst = claim(out_root / "romfs" / rel, m)
        _ensure_no_input_overwrite(dst, [m])
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not args.dry_run:
            dst.write_bytes(m.read_bytes())
            read_arc(dst)
        tot["new"] += 1; tot["arcs"] += 1; tot["bytes_out"] += m.stat().st_size
        print(f"[merge] NEW   {rel}  (no original; copied whole)")
    if tasks:
        with ProcessPoolExecutor(max_workers=jobs) as ex:
            for rel, out_bytes, stats, msgs in ex.map(_merge_worker, tasks, chunksize=1):
                n_replaced, n_added = stats
                tot["arcs"] += 1; tot["replaced"] += n_replaced; tot["added"] += n_added
                for msg in msgs: print(msg)
                dst = out_root / "romfs" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not args.dry_run:
                    dst.write_bytes(out_bytes)
                    read_arc(dst)  # sanity check
                    tot["bytes_out"] += dst.stat().st_size
    # plugins and other loose files travel with the mod: a regrow that silently
    # dropped its .nro would hand back an asset pack with the plugin missing
    if not getattr(args, "no_passthrough", False):
        for f in loose:
            rel = _nesting_of(mod_root, f, "merge")
            dst = claim(out_root / "romfs" / rel, f)
            _ensure_no_input_overwrite(dst, [f])
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not args.dry_run:
                shutil.copyfile(f, dst)
                tot["bytes_out"] += f.stat().st_size
            tot["loose"] += 1
            print(f"[merge] COPY  {rel}")
    if tot["arcs"] and tot["new"] == tot["arcs"]:
        print(f"[merge] WARNING: all {tot['arcs']} arcs were copied whole - nothing matched an original. "
              f"Check the game root (first argument) and the folder nesting")
    print(f"[merge] done: {tot['arcs']} arcs, {tot['replaced']} replaced, {tot['added']} added, "
          f"{tot['new']} new arcs" + (f", {tot['loose']} loose file(s) copied" if tot["loose"] else ""))
    if tot["bytes_out"]:
        print(f"[merge] output: {out_root} ({tot['bytes_out']} bytes) — full arcs ready for distribution")
    return 0

# ---- comb: re-part mods written by the pre-v2 layout -------------------

def _nx_base(arc_abs: Path, sub: list):
    # (folder that stands in for nativeNX, path under it) for one arc.
    #
    # Returns the tree's own nativeNX folder when the arc really sits below one;
    # a tree handed over as bare nativeNX contents (arc/, sound/, ...) has no such
    # folder, so the arc's own parent level is used and nativeNX is invented.
    d = arc_abs
    for _ in sub:
        d = d.parent
    return (d if d.name.lower() == "nativenx" else d / "nativeNX")

def _prune_empty(d: Path, stop: Path) -> None:
    # Delete d upwards while it is empty, never touching stop itself.
    stop = stop.resolve()
    d = d.resolve()
    while d != stop and _inside(stop, d):
        try:
            if any(d.iterdir()):
                return
        except OSError:
            return
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent

def _comb_one(game_root: Path, src: Path, out_root, args, name_override=None):
    # Move one mod's old-layout partials into nativeNX/partial/<name>/.
    #
    # Old layout: a trimmed partial sat at the same path as the game's arc, so the
    # only way to tell a partial from a complete arc is the entry table - a partial
    # is missing entries the game has (that is also exactly how the runtime decides
    # `arc_partial()`). Complete arcs and arcs the game does not have are left
    # where they are: moving those would hide them from the loader.
    archive = src.is_file() and src.suffix.lower() in _ARCHIVE_EXTS
    if archive and out_root is None:
        raise ArcError(f"comb: {src.name} is an archive - pass --out <folder> so the "
                       f"combed tree has somewhere to land")
    work = _extract_mod_archive(src) if archive else src
    if not work.is_dir():
        raise ArcError(f"comb: mod folder not found: {work}")
    arcs = sorted(p for p in work.rglob("*.arc") if p.is_file())
    if not arcs:
        raise ArcError(f"comb: no .arc files under {work}")
    name = name_override or _mod_out_name(src if archive else work)
    gmap = {}
    for o in sorted(p for p in game_root.rglob("*.arc") if p.is_file()):
        gmap.setdefault(_game_rel(game_root, o).lower(), []).append(o)
    tails, noted = _tail_index(gmap), set()
    tot = dict(moved=0, already=0, full=0, new=0, dup=0, skip=0, bytes=0)
    _warn_nested(work, arcs, "comb")
    for m in arcs:
        shown = _tree_rel(work, m)
        anchored = _anchor_parts(_split_rel(_tree_rel(work, m)))
        if anchored and anchored[0].lower() == "partial":
            tot["already"] += 1
            print(f"[comb] ok    {shown}: already in partial/<name>/")
            continue
        g, key, head = _lookup_original(gmap, work, m, tails, noted, "comb")
        if g is None:
            tot["new"] += 1
            print(f"[comb] keep  {shown}: the game has no arc at that path - "
                  f"a new arc, not a partial")
            continue
        gm, mm = read_arc_table(g), read_arc_table(m)
        if gm.version != mm.version:
            tot["skip"] += 1
            print(f"[comb] SKIP  {shown}: arc version {mm.version} vs the game's "
                  f"{gm.version} - not touching it")
            continue
        if len(mm.entries) >= len(gm.entries):
            tot["full"] += 1
            print(f"[comb] keep  {shown}: full arc ({len(mm.entries)} of the game's "
                  f"{len(gm.entries)} entries) - the loader needs this one at that path")
            continue
        if not mm.entries:
            tot["skip"] += 1
            print(f"[comb] SKIP  {shown}: empty entry table - not a usable partial")
            continue
        extra = sum(1 for e in mm.entries if not gm.find(e.name, e.type))
        dst = _nx_base(m, anchored) / "partial" / name / "/".join(anchored)
        dupe = False
        if dst.exists():
            try:
                dupe = dst.read_bytes() == m.read_bytes()
            except OSError:
                dupe = False
            if not dupe:
                tot["skip"] += 1
                print(f"[comb] SKIP  {shown}: {dst.relative_to(work)} already exists and "
                      f"differs - leaving both alone", file=sys.stderr)
                continue
            tot["dup"] += 1
        dst.parent.mkdir(parents=True, exist_ok=True)
        size = m.stat().st_size
        if not args.dry_run:
            if dupe and not args.copy:
                m.unlink()  # the new path already holds this byte-for-byte
            elif args.copy:
                shutil.copyfile(m, dst)
            else:
                shutil.move(str(m), str(dst))
            if not args.copy:
                _prune_empty(m.parent, work)
        tot["moved"] += 1
        tot["bytes"] += size
        print(f"[comb] {'would move' if args.dry_run else 'move'}  {shown}  ->  "
              f"{dst.relative_to(work) if _inside(work, dst) else dst}"
              + (f"   (also has {extra} entries the game lacks - moved anyway)" if extra else ""))
    if archive:
        # an archive cannot be re-parted in place: the combed tree is the output.
        # an archive usually wraps everything in one folder named after the pack -
        # that folder IS the mod folder --out already named, so its contents go
        # straight into --out instead of landing one level too deep
        src_tree = work
        kids = [k for k in work.iterdir()] if work.is_dir() else []
        if len(kids) == 1 and kids[0].is_dir():
            src_tree = kids[0]
        if not args.dry_run:
            if Path(out_root).exists() and any(Path(out_root).iterdir()):
                print(f"[comb] note: {out_root} already has files - adding into it")
            shutil.copytree(src_tree, out_root, dirs_exist_ok=True)
        print(f"[comb] wrote {out_root}")
    print(f"[comb] done: {tot['moved']} moved, {tot['already']} already v2, "
          f"{tot['full']} full arcs kept, {tot['new']} new arcs kept, "
          f"{tot['dup']} duplicate copies, {tot['skip']} skipped")
    return tot

def cmd_comb(args):
    # Re-part mods built by the pre-v2 layout: a trimmed partial sat at the same
    # path as the game's arc; move it to nativeNX/partial/<name>/<path> so several
    # mods can share one tree. Complete arcs stay put - the loader has to find
    # those at the real path. Folders are re-parted in place, .zip/.7z need --out.
    game_root = Path(args.game)
    if not game_root.is_dir(): raise ArcError(f"comb: game root not found: {game_root}")
    sources = []
    for p in args.mod:
        sources.extend(_iter_mod_sources(Path(p)))
    if not sources:
        raise ArcError("comb: no mod sources found (need .zip/.7z archives or mod folders)")
    out_root = Path(args.out) if args.out else None
    # --name only makes sense for one source: several mods sharing one partial
    # folder would land on each other's files
    override = args.name if (args.name and len(sources) == 1) else None
    grand = dict(moved=0, already=0, full=0, new=0, dup=0, skip=0, bytes=0)
    ok = fail = 0
    for src in sources:
        print(f"[comb] === source: {src} ===")
        try:
            tot = _comb_one(game_root, src, out_root, args, override)
        except ArcError as e:
            fail += 1
            print(f"[comb] ERROR  {src}: {e}", file=sys.stderr)
            continue
        ok += 1
        for k in grand: grand[k] += tot[k]
    if len(sources) > 1:
        print(f"[comb] all sources done: {ok} ok, {fail} failed — totals: "
              f"{grand['moved']} moved, {grand['already']} already v2, "
              f"{grand['full']} full arcs kept")
    return 2 if (fail and not ok) else 0

# ---- interactive menu (what a bare double-click on the exe does) --------

_SUBCMDS = {"inspect", "self-test", "build", "verify", "inject", "bulk", "trim", "merge", "comb"}

_MENU_ACTS = {
    "1": ("FADE", " one replacement file into one arc -> 1 partial arc"),
    "2": ("CLIPPERS", " loose files, a folder or .zip/.7z -> partial arcs"),
    "3": ("TRIM", " a tree of FULL .arc files -> partials (only what differs)"),
    "4": ("REGROW", " partial arcs -> FULL arcs (merge)"),
    "5": ("COMB", " an old trimmed mod -> the partial/<name>/ layout"),
}

def _settle_cwd():
    # Double-clicked exe: keep mods\\ next to the exe, not in Explorer's cwd.
    if getattr(sys, "frozen", False):
        try:
            os.chdir(Path(sys.executable).parent)
        except OSError:
            pass

def _ask(text, default=None):
    hint = f" [{default}]" if default else ""
    sys.stdout.flush()  # keep prompts after the run's own output, even when redirected
    raw = input(f"{text}{hint}: ").strip()
    raw = raw.strip('"').strip("'").strip()  # dragging a file in pastes quotes
    if not raw:
        return default
    return os.path.expandvars(os.path.expanduser(raw))

def _ask_path(text, kind=None):
    while True:
        p = _ask(text)
        if not p:
            print("  need a path - drag it into this window, or type it")
            continue
        pp = Path(p)
        if not pp.exists():
            print(f"  not found: {pp}")
            continue
        if kind == "file" and not pp.is_file():
            print(f"  that is a folder - a file is needed: {pp}")
            continue
        if kind == "dir" and not pp.is_dir():
            print(f"  that is a file - a folder is needed: {pp}")
            continue
        return str(pp)

def _ns(**kw):
    base = dict(arc=None, files=None, match=None, type=None, mod="MyMod", out=None,
                name=None, compression="auto", sf_layout="auto", jobs=0, dry_run=False,
                flat=False, no_passthrough=False, copy=False)
    base.update(kw)
    return argparse.Namespace(**base)

def _run_fade():
    print("\n[FADE] one replacement file into one arc")
    arc = _ask_path("  original game .arc", "file")
    fil = _ask_path("  replacement file (its name must match an entry)", "file")
    mod = _ask("  output mod folder name", "MyMod")
    return cmd_inject(_ns(arc=arc, file=fil, mod=mod))

def _run_clippers():
    print("\n[CLIPPERS] loose replacement files -> partial arcs")
    game = _ask_path("  game romfs root, or the nativeNX folder inside it", "dir")
    files = _ask_path("  replacement files: a folder, or one .zip/.7z")
    return cmd_bulk(_ns(game=game, files=files))

def _run_trim():
    print("\n[TRIM] a tree of FULL .arc files -> partial arcs")
    game = _ask_path("  game romfs root, or the nativeNX folder inside it", "dir")
    print("  mod sources: .zip/.7z archives or mod folders, one per line;")
    print("  any .arc anywhere inside a source counts - not only nativeNX\\arc")
    print("  an empty line starts the run")
    mods = []
    while True:
        p = _ask(f"  mod source #{len(mods) + 1} (empty = start)")
        if not p:
            if mods:
                break
            print("  need at least one mod source")
            continue
        pp = Path(p)
        if not pp.exists():
            print(f"  not found: {pp}")
            continue
        mods.append(str(pp))
    return cmd_trim(_ns(game=game, mod=mods))

def _run_regrow():
    print("\n[REGROW] partial arcs -> FULL arcs")
    game = _ask_path("  game romfs root, or the nativeNX folder inside it", "dir")
    mod = _ask_path("  partial mod tree (a folder) or .zip/.7z")
    # default to a fresh folder name: regrowing the output of TRIM would otherwise
    # want to write straight back over it (and the tool refuses to)
    name = _ask("  output mod folder name", f"{_mod_out_name(Path(mod))}-full")
    return cmd_merge(_ns(game=game, mod=mod, name=name))

def _run_comb():
    print("\n[COMB] an old trimmed mod -> the partial/<name>/ layout")
    game = _ask_path("  game romfs root, or the nativeNX folder inside it", "dir")
    print("  mod sources: old trimmed mod folders or .zip/.7z, one per line;")
    print("  a folder of several mods is fine. A folder is re-parted in place.")
    print("  an empty line starts the run")
    mods = []
    while True:
        p = _ask(f"  mod source #{len(mods) + 1} (empty = start)")
        if not p:
            if mods:
                break
            print("  need at least one mod source")
            continue
        pp = Path(p)
        if not pp.exists():
            print(f"  not found: {pp}")
            continue
        mods.append(str(pp))
    nam = _ask("  folder name to nest partials under (blank = each mod's own name)")
    return cmd_comb(_ns(game=game, mod=mods, name=nam or None))

def _print_menu():
    print()
    print("=" * 66)
    print(" MHGU arcBarber - pick a cut")
    print("=" * 66)
    for k, (name, desc) in _MENU_ACTS.items():
        print(f"  {k}  {name:<9}{desc}")
    print("  0  exit")
    print("=" * 66)

def _pick_act():
    while True:
        _print_menu()
        sys.stdout.flush()
        c = input("  number: ").strip().lower()
        if c in ("", "0", "q", "quit", "exit"):
            return None
        if c in _MENU_ACTS:
            return c
        print("  pick 1, 2, 3, 4, 5 - or 0 to quit")

def _after(rc):
    while True:
        print()
        print("-" * 66)
        print("  done." if rc == 0 else "  stopped with an error (see above).")
        print("  1  again   - same kind of cut, new inputs")
        print("  2  switch  - choose another kind of cut")
        print("  3  exit")
        sys.stdout.flush()
        c = input("  what next? ").strip().lower()
        if c in ("", "3", "q", "quit", "exit"):
            return "exit"
        if c in ("1", "again"):
            return "again"
        if c in ("2", "switch"):
            return "switch"
        print("  pick 1, 2 or 3")

def interactive():
    # Bare double-click entry point: pick a cut, run it, then offer
    # same-cut-again / switch-cut / exit until the user quits.
    _settle_cwd()
    runners = {"1": _run_fade, "2": _run_clippers, "3": _run_trim, "4": _run_regrow,
               "5": _run_comb}
    print()
    print("Drag a file or folder into this window to paste its path, then Enter.")
    act = None
    while True:
        try:
            if act is None:
                act = _pick_act()
                if act is None:
                    print("  bye.")
                    return 0
            rc = runners[act]()
        except (KeyboardInterrupt, EOFError):
            print("\n  bye.")
            return 0
        except ArcError as e:
            sys.stdout.flush()
            print(f"error: {e}", file=sys.stderr)
            rc = 2
        except Exception as e:  # bad input must never close the menu
            sys.stdout.flush()
            print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
            rc = 2
        try:
            nxt = _after(rc)
        except (KeyboardInterrupt, EOFError):
            print("\n  bye.")
            return 0
        if nxt == "exit":
            print("  bye.")
            return 0
        if nxt == "switch":
            act = None

def main():
    argv = sys.argv[1:]
    wrong = argv and argv[0] not in _SUBCMDS and argv[0] not in ("-h", "--help")
    if not argv or wrong:
        if wrong:
            print(f"note: '{argv[0]}' is not a mode - opening the menu instead.",
                  file=sys.stderr)
        return interactive()
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("inspect"); p.add_argument("archive"); p.add_argument("--find"); p.set_defaults(fn=cmd_inspect)
    p = sub.add_parser("self-test"); p.add_argument("archive"); p.set_defaults(fn=cmd_self_test)
    p = sub.add_parser("build")
    p.add_argument("--game", required=True); p.add_argument("--output", required=True)
    p.add_argument("--replace", action="append", default=[]); p.add_argument("--add", action="append", default=[])
    p.add_argument("--type", action="append", default=[], metavar="NAME=TYPE")
    p.add_argument("--compression", default="auto", choices=["auto", "zlib", "deflate", "gzip", "none"])
    p.add_argument("--sf-layout", default="auto", choices=list(_SF_LAYOUTS) + ["auto"])
    p.add_argument("--allow-resize", action="store_true"); p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true"); p.set_defaults(fn=cmd_build)
    p = sub.add_parser("verify"); p.add_argument("game"); p.add_argument("partial"); p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("inject", help="one-shot partial .arc: original arc + one file -> ./mods/<mod>/romfs/...")
    p.add_argument("arc"); p.add_argument("file")
    p.add_argument("--match", help="exact path inside the arc (default: match by filename)")
    p.add_argument("--type", help="entry type 0xNN (required to add a brand-new entry)")
    p.add_argument("--mod", default="MyMod", help="mod folder name (default: MyMod)")
    p.add_argument("--out", help="explicit output .arc path (default: ./mods/<mod>/romfs/<nesting>)")
    p.add_argument("--compression", default="auto", choices=["auto", "zlib", "deflate", "gzip", "none"])
    p.add_argument("--sf-layout", default="auto", choices=list(_SF_LAYOUTS) + ["auto"])
    p.set_defaults(fn=cmd_inject)
    p = sub.add_parser("bulk", help="bulk inject: folder of replacement files -> partial arcs for every affected arc")
    p.add_argument("game", help="game romfs root (holds the original .arc files)")
    p.add_argument("files", help="folder of replacement files (any type; loose or mirroring entry paths)")
    p.add_argument("--arc", help="restrict matching to one arc, e.g. nativeNX/arc/player/com/f/vo/01.arc")
    p.add_argument("--out", help="output root (default: ./mods/<name>)")
    p.add_argument("--name", help="output folder name (default: archive name / folder 1 above romfs / MyMods)")
    p.add_argument("--compression", default="auto", choices=["auto", "zlib", "none"])
    p.add_argument("--sf-layout", default="auto", choices=list(_SF_LAYOUTS) + ["auto"])
    p.add_argument("--jobs", type=int, default=0, help="parallel worker processes (default: CPU count)")
    p.add_argument("--no-passthrough", action="store_true",
                   help="drop files that are not .arc content (default: copy them through)")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_bulk)
    p = sub.add_parser("trim", help="diff full mod arcs vs game originals -> partial arcs with only changed/new entries")
    p.add_argument("game", help="game romfs root (holds the original .arc files)")
    p.add_argument("mod", nargs="+", metavar="MOD", help="one or more mod sources: .zip/.7z archives or mod folders, "
                   "or a folder containing several of them (each source gets its own named output folder)")
    p.add_argument("--out", help="output root: single source -> that exact folder; multiple sources -> a parent holding one folder per source (default: ./mods)")
    p.add_argument("--name", help="output folder name for a single source (default: archive name / folder 1 above romfs / MyMods)")
    p.add_argument("--jobs", type=int, default=0, help="parallel worker processes (default: CPU count)")
    p.add_argument("--flat", action="store_true",
                   help="pre-v2 layout: write partials at romfs/<path> instead of "
                        "romfs/nativeNX/partial/<name>/<path>")
    p.add_argument("--no-passthrough", action="store_true",
                   help="do not copy loose files (plugins, manifests) into the output")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_trim)
    p = sub.add_parser("merge", help="inverse of trim: overlay partial mod arcs onto game full arcs -> full arcs")
    p.add_argument("game", help="game romfs root (holds the original .arc files)")
    p.add_argument("mod", help="mod tree root (your PARTIAL .arc files, same relative paths)")
    p.add_argument("--out", help="output root (default: ./mods/<name>)")
    p.add_argument("--name", help="output folder name (default: archive name / folder 1 above romfs / MyMods)")
    p.add_argument("--jobs", type=int, default=0, help="parallel worker processes (default: CPU count)")
    p.add_argument("--no-passthrough", action="store_true",
                   help="do not copy loose files (plugins, manifests) into the output")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_merge)
    p = sub.add_parser("comb", help="re-part an old trimmed mod: partials -> nativeNX/partial/<name>/")
    p.add_argument("game", help="game romfs root (holds the original .arc files)")
    p.add_argument("mod", nargs="+", metavar="MOD", help="old trimmed mod folders or .zip/.7z archives, "
                   "or a folder holding several of them (folders are re-parted in place)")
    p.add_argument("--out", help="where a combed .zip/.7z lands (required for archives)")
    p.add_argument("--name", help="folder to nest partials under (default: each mod's own name)")
    p.add_argument("--copy", action="store_true",
                   help="copy instead of move: leave the old-layout files where they are")
    p.add_argument("--dry-run", action="store_true", help="say what would move, change nothing")
    p.set_defaults(fn=cmd_comb)
    a = ap.parse_args()
    try: return a.fn(a)
    except ArcError as e: print(f"error: {e}", file=sys.stderr); return 2

if __name__ == "__main__":
    # Frozen (PyInstaller) build: the process-pool workers re-execute this exe
    # with "--multiprocessing-fork" in argv. Handle that here, before argparse
    # ever sees the arguments, or every worker dies parsing the CLI.
    multiprocessing.freeze_support()
    sys.exit(main())