"""Deletes what left the hubs from the working copy of the hub index (`hub_builder` calls it):
parts that dropped out of a hub, and all parts of a hub that left the record. Both return the
notes of the run."""

import json
import sqlite3

from builtalready.sources.local import hub_index

# if a hub loses more than this share of its parts at once, the selection is broken
DELETION_SHARE = 0.5


def delete_unlisted(connection: sqlite3.Connection, record: str, listed: set[str]) -> list[str]:
    """Delete the parts of a hub that are not in its new part list (a list that dropped from the
    selection, left its family or was deleted)."""
    deleted = delete_stale(connection, [record], listed)
    if deleted < 0:
        return [f"{record}: the selection is empty or shrank too much; old parts were not deleted"]
    if not deleted:
        return []
    return [f"{record}: stale parts deleted: {deleted} (dropped from the selection or the source)"]


def delete_unrecorded(connection: sqlite3.Connection, recorded: set[str]) -> list[str]:
    """Delete all parts of the hubs that are not among the `recorded` names of the hub record."""
    unrecorded = [
        record
        for (record,) in connection.execute("SELECT DISTINCT record FROM hub")
        if record not in recorded
    ]
    if deleted := delete_stale(connection, unrecorded):
        return [f"hub not in the registry: stale parts deleted: {deleted}"]
    return []


def delete_stale(
    connection: sqlite3.Connection, records: list[str], remaining: set[str] | None = None
) -> int:
    """Delete the parts of the hubs of `records` (names in the hub record) that are not in
    `remaining`, and return how many were deleted.

    Without `remaining` all their parts go (a hub that left the record or was dropped). The
    change is committed. If the share to delete is above `DELETION_SHARE`, the selection counts
    as broken (an empty or cut answer): nothing is deleted and -1 is returned."""
    parts = {
        key
        for (key,) in connection.execute(
            "SELECT DISTINCT b.part FROM section b JOIN hub h ON h.name = b.hub "
            "WHERE h.record IN (SELECT value FROM json_each(?))",
            (json.dumps(records),),
        )
    }
    deleted = sorted(parts - (remaining or set()))
    if remaining is not None and len(deleted) > len(parts) * DELETION_SHARE:
        return -1
    for part in deleted:
        hub_index.delete_part(connection, part)
    connection.execute(
        "DELETE FROM hub WHERE record IN (SELECT value FROM json_each(?)) "
        "AND name NOT IN (SELECT hub FROM section)",
        (json.dumps(records),),
    )
    connection.commit()
    return len(deleted)
