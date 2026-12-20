# filtered list reorder projection


def target_for_move(visible_ids, moved_id, index):
    # anchor row and whether to place after it in the visible list
    if moved_id not in visible_ids:
        return None
    moved_at = visible_ids.index(moved_id)
    others = [item for item in visible_ids if item != moved_id]
    if not others:
        return None
    index = int(index)
    if moved_at < index:
        index -= 1
    index = max(0, min(index, len(others)))
    if index < len(others):
        return others[index], False
    return others[-1], True


def project_subset_move(full_ids, visible_ids, moved_id, index):
    # map a filtered drop back onto the canonical full order
    full_ids = list(full_ids)
    if moved_id not in full_ids:
        return full_ids
    target = target_for_move(visible_ids, moved_id, index)
    if target is None:
        return full_ids
    anchor, after = target
    rest = [item for item in full_ids if item != moved_id]
    if anchor not in rest:
        return full_ids
    at = rest.index(anchor) + (1 if after else 0)
    rest.insert(at, moved_id)
    return rest