# user folders over the flat load order

import secrets

MAX_DEPTH = 3


def new_state():
    return {"folders": [], "assign": {}}


def _normalize_parents(folders):
    by_id = {folder["id"]: folder for folder in folders}
    parents = {folder["id"]: (folder["parent"]
                              if folder["parent"] in by_id else None)
               for folder in folders}
    # break loops first
    for folder_id in list(parents):
        seen = [folder_id]
        cursor = parents[folder_id]
        while cursor is not None:
            if cursor in seen:
                parents[folder_id] = None
                break
            seen.append(cursor)
            cursor = parents.get(cursor)
    # clamp chains deeper than the limit to the ancestor at the limit
    for folder_id in list(parents):
        chain = []
        cursor = parents[folder_id]
        while cursor is not None and len(chain) <= MAX_DEPTH:
            chain.append(cursor)
            cursor = parents.get(cursor)
        if len(chain) > MAX_DEPTH - 1:
            parents[folder_id] = chain[MAX_DEPTH - 2]
    return parents


def clean_state(raw):
    # well-formed folders and assignments only; bad data never breaks the list
    state = new_state()
    if not isinstance(raw, dict):
        return state
    folders = []
    seen = set()
    for item in raw.get("folders") or ():
        if not isinstance(item, dict):
            continue
        folder_id = str(item.get("id") or "")
        name = str(item.get("name") or "").strip()
        if not folder_id or not name or folder_id in seen:
            continue
        seen.add(folder_id)
        folder = {
            "id": folder_id,
            "name": name,
            "parent": str(item.get("parent") or "") or None,
            "collapsed": bool(item.get("collapsed")),
        }
        preset = item.get("preset")
        if isinstance(preset, str) and preset.strip():
            folder["preset"] = preset.strip()
        slot = item.get("slot")
        if isinstance(slot, int) and not isinstance(slot, bool) and slot >= 0:
            folder["slot"] = slot
        if "anchor" in item:
            anchor = item["anchor"]
            folder["anchor"] = str(anchor) if anchor else None
        folders.append(folder)
    parents = _normalize_parents(folders)
    for folder in folders:
        folder["parent"] = parents[folder["id"]]
    assign = {}
    raw_assign = raw.get("assign")
    if isinstance(raw_assign, dict):
        for mod_id, folder_id in raw_assign.items():
            folder_id = str(folder_id or "")
            if folder_id in seen:
                assign[str(mod_id)] = folder_id
    state["folders"] = folders
    state["assign"] = assign
    return state


def find_folder(state, folder_id):
    for folder in state.get("folders") or ():
        if folder["id"] == folder_id:
            return folder
    return None


def folder_depth(state, folder_id):
    # 1 for a top-level folder, 0 when missing
    by_id = {folder["id"]: folder for folder in state.get("folders") or ()}
    depth = 0
    cursor = folder_id
    while cursor in by_id and depth <= MAX_DEPTH + 1:
        depth += 1
        cursor = by_id[cursor]["parent"]
    return depth


def subtree_folder_ids(state, folder_id):
    children = {}
    for folder in state.get("folders") or ():
        children.setdefault(folder["parent"], []).append(folder["id"])
    result = set()
    frontier = [folder_id]
    while frontier:
        current = frontier.pop()
        if current in result:
            continue
        result.add(current)
        frontier.extend(children.get(current, ()))
    return result


def subtree_mod_ids(state, flat_ids, folder_id):
    subs = subtree_folder_ids(state, folder_id)
    assign = state.get("assign") or {}
    return [mod_id for mod_id in flat_ids if assign.get(mod_id) in subs]


def _entries(state, flat_ids, parent_id, direct, children, pos, subtree_pos,
             slot_place=None):
    # mods and child folders of one parent, in flat-order position
    entries = []
    for index, mod_id in enumerate(direct.get(parent_id, ())):
        entries.append((0, pos[mod_id], index, "mod", mod_id))
    for order, folder in enumerate(children.get(parent_id, ())):
        first = subtree_pos(folder["id"])
        if first is not None:
            entries.append((0, first, order, "folder", folder))
            continue
        place = slot_place(folder) if slot_place is not None else None
        if place is not None:
            entries.append((0, place, order, "folder", folder))
        else:
            entries.append((1, order, order, "folder", folder))
    entries.sort(key=lambda entry: (entry[0], entry[1], entry[2]))
    return entries


def flatten(state, flat_ids, visible=False, reverse_slots=False):
    # rows in load order; visible=True hides the members of collapsed folders
    state = clean_state(state)
    folders = state["folders"]
    assign = state["assign"]
    by_id = {folder["id"]: folder for folder in folders}
    children = {}
    for folder in folders:
        children.setdefault(folder["parent"], []).append(folder)
    pos = {mod_id: index for index, mod_id in enumerate(flat_ids)}
    direct = {}
    for mod_id in flat_ids:
        folder_id = assign.get(mod_id)
        if folder_id in by_id:
            direct.setdefault(folder_id, []).append(mod_id)
        else:
            direct.setdefault(None, []).append(mod_id)

    cache = {}

    def subtree_hits(folder_id):
        if folder_id not in cache:
            subs = subtree_folder_ids(state, folder_id)
            cache[folder_id] = [pos[mod_id] for mod_id in flat_ids
                                if assign.get(mod_id) in subs
                                and mod_id in pos]
        return cache[folder_id]

    def subtree_pos(folder_id):
        hits = subtree_hits(folder_id)
        return min(hits) if hits else None

    # an empty preset folder still holds its slot among its siblings
    slotted = {}
    for folder in folders:
        if "slot" in folder:
            slot = folder["slot"]
            rank = -slot if reverse_slots else slot
            slotted.setdefault(folder["parent"], []).append(
                (rank, subtree_hits(folder["id"])))

    def anchor_place(folder):
        # manually placed empty folders sit between neighbor sibling blocks
        if "anchor" not in folder:
            return None
        sibs = children.get(folder["parent"], ())
        rank = next((i for i, item in enumerate(sibs)
                     if item["id"] == folder["id"]), 0)
        earlier = [max(subtree_hits(item["id"]))
                   for item in sibs[:rank] if subtree_hits(item["id"])]
        later = [min(subtree_hits(item["id"]))
                 for item in sibs[rank + 1:] if subtree_hits(item["id"])]
        if earlier:
            return max(earlier) + 0.5
        if later:
            return min(later) - 0.5
        if folder["parent"] is not None:
            direct_mods = [pos[mod_id]
                           for mod_id in direct.get(folder["parent"], ())
                           if mod_id in pos]
            if direct_mods:
                return max(direct_mods) + 0.5
        return -0.5

    def slot_place(folder):
        anchored = anchor_place(folder)
        if anchored is not None:
            return anchored
        if "slot" not in folder:
            return None
        slot = folder["slot"]
        rank = -slot if reverse_slots else slot
        parent = folder["parent"]
        siblings = slotted.get(parent, ())
        earlier = [max(hits) for other, hits in siblings
                   if other < rank and hits]
        later = [min(hits) for other, hits in siblings
                 if other > rank and hits]
        if earlier:
            return max(earlier) + 0.5 + rank * 1e-4
        if later:
            return min(later) - 0.5 + rank * 1e-4
        if parent is None:
            return -1.0 + rank * 1e-4
        direct_mods = [pos[mod_id] for mod_id in direct.get(parent, ())
                       if mod_id in pos]
        base = max(direct_mods) if direct_mods else -1.0
        return base + 0.5 + rank * 1e-4

    rows = []

    def emit_folder(folder, depth):
        subs = subtree_folder_ids(state, folder["id"])
        count = sum(1 for mod_id in flat_ids if assign.get(mod_id) in subs)
        rows.append({"kind": "folder", "folder": folder, "depth": depth,
                     "count": count,
                     "collapsed": bool(folder["collapsed"])})
        if visible and folder["collapsed"]:
            return
        for _rank, _place, _order, kind, item in _entries(
                state, flat_ids, folder["id"], direct, children, pos,
                subtree_pos, slot_place=slot_place):
            if kind == "mod":
                rows.append({"kind": "mod", "mod_id": item,
                             "depth": depth + 1})
            else:
                emit_folder(item, depth + 1)

    for _rank, _place, _order, kind, item in _entries(
            state, flat_ids, None, direct, children, pos, subtree_pos,
            slot_place=slot_place):
        if kind == "mod":
            rows.append({"kind": "mod", "mod_id": item, "depth": 0})
        else:
            emit_folder(item, 0)
    return rows


def order_ids(state, flat_ids):
    # mods in the order the tree renders them
    return [row["mod_id"] for row in flatten(state, flat_ids)
            if row["kind"] == "mod"]


def sibling_name_taken(state, name, parent, exclude_id=None):
    key = str(name or "").strip().casefold()
    return any(folder["parent"] == parent and folder["id"] != exclude_id
               and folder["name"].strip().casefold() == key
               for folder in state.get("folders") or ())


def create_folder(state, name, parent=None, mod_ids=()):
    taken = {folder["id"] for folder in state["folders"]}
    folder_id = secrets.token_hex(4)
    while folder_id in taken:
        folder_id = secrets.token_hex(4)
    state["folders"].append({"id": folder_id, "name": str(name).strip(),
                             "parent": parent if find_folder(state, parent) else None,
                             "collapsed": False})
    for mod_id in mod_ids or ():
        state["assign"][mod_id] = folder_id
    return folder_id


def rename_folder(state, folder_id, name):
    folder = find_folder(state, folder_id)
    name = str(name or "").strip()
    if folder is None or not name:
        return False
    if sibling_name_taken(state, name, folder["parent"], exclude_id=folder_id):
        return False
    folder["name"] = name
    return True


def set_collapsed(state, folder_id, collapsed):
    folder = find_folder(state, folder_id)
    if folder is None:
        return False
    folder["collapsed"] = bool(collapsed)
    return True


def delete_folder(state, folder_id):
    # members move up to the parent; the flat order does not change
    folder = find_folder(state, folder_id)
    if folder is None:
        return None
    parent = folder["parent"]
    state["folders"] = [item for item in state["folders"]
                        if item["id"] != folder_id]
    for item in state["folders"]:
        if item["parent"] == folder_id:
            item["parent"] = parent
    assign = state["assign"]
    for mod_id, assigned in list(assign.items()):
        if assigned == folder_id:
            if parent:
                assign[mod_id] = parent
            else:
                assign.pop(mod_id, None)
    return parent


def _anchor_index(ids, anchor_id=None, anchor_after=False, prev_id=None):
    if anchor_id in ids:
        return ids.index(anchor_id) + (1 if anchor_after else 0)
    if prev_id in ids:
        return ids.index(prev_id) + 1
    return len(ids)


def prev_mod_before_folder(state, flat_ids, folder_id):
    # last mod in load order before the folder row, None when it loads first
    rows = flatten(state, flat_ids)
    previous = None
    for row in rows:
        if row["kind"] == "folder" and row["folder"]["id"] == folder_id:
            return previous
        if row["kind"] == "mod":
            previous = row["mod_id"]
    return previous


def move_mod(state, flat_ids, mod_id, target_folder_id, anchor_id=None,
             anchor_after=False, prev_id=None):
    # put one mod into target folder (None = top level) at the anchor
    if mod_id not in flat_ids:
        return list(flat_ids)
    target = target_folder_id if find_folder(state, target_folder_id) else None
    ids = [item for item in flat_ids if item != mod_id]
    index = _anchor_index(ids, anchor_id, anchor_after, prev_id)
    ids.insert(index, mod_id)
    if target:
        state["assign"][mod_id] = target
    else:
        state["assign"].pop(mod_id, None)
    return ids


def assign_mods(state, mod_ids, folder_id):
    target = folder_id if find_folder(state, folder_id) else None
    for mod_id in mod_ids or ():
        if target:
            state["assign"][mod_id] = target
        else:
            state["assign"].pop(mod_id, None)
    return target


def max_relative_depth(state, folder_id):
    children = {}
    for folder in state.get("folders") or ():
        children.setdefault(folder["parent"], []).append(folder["id"])

    def walk(current):
        kids = children.get(current, ())
        return 1 + max((walk(kid) for kid in kids), default=0)

    return walk(folder_id)


def move_folder(state, flat_ids, folder_id, new_parent=None,
                anchor_id=None, anchor_after=False, prev_id=None):
    # move the folder block under new_parent at the anchor; None if invalid
    folder = find_folder(state, folder_id)
    if folder is None:
        return None
    if new_parent is not None and find_folder(state, new_parent) is None:
        new_parent = None
    if new_parent is not None:
        if new_parent == folder_id or new_parent in subtree_folder_ids(
                state, folder_id):
            return None
        parent_depth = folder_depth(state, new_parent)
        if parent_depth + max_relative_depth(state, folder_id) > MAX_DEPTH:
            return None
    block = subtree_mod_ids(state, flat_ids, folder_id)
    block_set = set(block)
    remaining = [item for item in flat_ids if item not in block_set]
    index = _anchor_index(remaining,
                          anchor_id if anchor_id not in block_set else None,
                          anchor_after, prev_id)
    folder["parent"] = new_parent
    return remaining[:index] + block + remaining[index:]


def place_sibling(state, flat_ids, folder_id, new_parent, before_id=None,
                  after_id=None):
    # record manual sibling order in state["folders"] so reload keeps it
    folder = find_folder(state, folder_id)
    if folder is None:
        return
    folder["parent"] = new_parent
    current_ids = [row["folder"]["id"]
                   for row in flatten(state, flat_ids)
                   if row["kind"] == "folder"
                   and row["folder"]["parent"] == new_parent]
    sibs = [item for item in state["folders"]
            if item["parent"] == new_parent and item["id"] != folder_id]
    sibs.sort(key=lambda item: (
        current_ids.index(item["id"]) if item["id"] in current_ids
        else len(current_ids)))
    sib_ids = [item["id"] for item in sibs]
    if before_id in sib_ids:
        index = sib_ids.index(before_id)
    elif after_id in sib_ids:
        index = sib_ids.index(after_id) + 1
    else:
        pos = {mod_id: i for i, mod_id in enumerate(flat_ids)}
        members = subtree_mod_ids(state, flat_ids, folder_id)
        start = min((pos[m] for m in members if m in pos), default=None)
        if start is None:
            index = len(sibs)
        else:
            index = 0
            for item in sibs:
                other_members = subtree_mod_ids(state, flat_ids, item["id"])
                other = min((pos[m] for m in other_members if m in pos),
                            default=None)
                if other is None or other < start:
                    index += 1
    order = list(sibs)
    order.insert(index, folder)
    prev_id = None
    for item in order:
        item["anchor"] = prev_id
        prev_id = item["id"]
    slots = [i for i, item in enumerate(state["folders"])
             if item["parent"] == new_parent]
    for slot_index, item in zip(slots, order):
        state["folders"][slot_index] = item


def project_flat_order(state, ids):
    # wanted flat order if folders can express it, otherwise None
    state = clean_state(state)
    assign = state["assign"]
    ids = list(ids)
    for folder in state["folders"]:
        subs = subtree_folder_ids(state, folder["id"])
        members = [index for index, mod_id in enumerate(ids)
                   if assign.get(mod_id) in subs]
        if len(members) > 1 and members[-1] - members[0] + 1 != len(members):
            return None
    return ids


def ancestor_folder_ids(state, folder_id):
    by_id = {folder["id"]: folder for folder in state.get("folders") or ()}
    chain = []
    seen = set()
    cursor = folder_id
    while cursor in by_id and cursor not in seen:
        seen.add(cursor)
        chain.append(cursor)
        cursor = by_id[cursor].get("parent")
    return chain


def _common_folders(state, first_id, second_id):
    # deepest first: folders whose subtree contains both mods
    assign = state.get("assign") or {}
    first = ancestor_folder_ids(state, assign.get(first_id))
    second = set(ancestor_folder_ids(state, assign.get(second_id)))
    return [folder_id for folder_id in first if folder_id in second]


def fit_moved_mod_to_order(state, flat_ids, moved_id):
    # change only moved_id's folder if possible so folders project this order
    ids = list(flat_ids)
    if moved_id not in ids:
        return project_flat_order(state, ids) is not None
    assign = state.setdefault("assign", {})
    original = assign.get(moved_id)
    at = ids.index(moved_id)
    prev_id = ids[at - 1] if at > 0 else None
    next_id = ids[at + 1] if at + 1 < len(ids) else None
    common = []
    if prev_id is not None and next_id is not None:
        common = _common_folders(state, prev_id, next_id)
    prev_folder = assign.get(prev_id) if prev_id is not None else None
    next_folder = assign.get(next_id) if next_id is not None else None
    candidates = [original, common[0] if common else None, None]
    candidates.extend(common[1:])
    candidates.extend([prev_folder, next_folder])
    candidates.extend(ancestor_folder_ids(state, prev_folder))
    candidates.extend(ancestor_folder_ids(state, next_folder))
    seen = set()
    for candidate in candidates:
        folder_id = candidate if find_folder(state, candidate) else None
        if folder_id in seen:
            continue
        seen.add(folder_id)
        if folder_id is not None:
            assign[moved_id] = folder_id
        else:
            assign.pop(moved_id, None)
        if project_flat_order(state, ids) is not None:
            return True
    # unusual folder trees: keep the exact flat order, demoting conflicts
    assign.pop(moved_id, None)
    trim_to_flat_order(state, ids)
    return project_flat_order(state, ids) is not None


def trim_to_flat_order(state, flat_ids, keep=()):
    # demote mods to top level once their folder block has been interrupted
    folders = {folder["id"] for folder in state.get("folders") or ()}
    assign = state.setdefault("assign", {})
    keep = set(keep)
    active = set()
    closed = set()
    changed = False
    for mod_id in flat_ids:
        if mod_id in keep:
            continue
        chain = ancestor_folder_ids(state, assign.get(mod_id))
        chain = [folder_id for folder_id in chain if folder_id in folders]
        chain_set = set(chain)
        for folder_id in list(active):
            if folder_id not in chain_set:
                active.remove(folder_id)
                closed.add(folder_id)
        if any(folder_id in closed for folder_id in chain):
            assign.pop(mod_id, None)
            changed = True
            closed.update(active)
            active.clear()
            continue
        active.update(chain_set)
    return changed