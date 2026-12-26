"""Read-only, request-level pagination for the local audit viewer."""


def history_page(db, *, high=None, before=None, limit=25):
    """Call under gate.lock with gate.db; carry high and next into later pages.

    The event log is append-only. The list stays at the opening sequence;
    selecting a row can still load its current receipt independently.
    """
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer between 1 and 100")
    for cursor in (high, before):
        if cursor is not None and (type(cursor) is not int or not 0 <= cursor < 2**63):
            raise ValueError("invalid history cursor")
    if high is None:
        high = db.execute("SELECT COALESCE(MAX(seq), 0) FROM audit").fetchone()[0]

    # Apply the page cursor *after* grouping, or an earlier event for an
    # already displayed request can reappear on a subsequent page.
    rows = db.execute("""
        WITH latest AS (
            SELECT MAX(seq) AS last_seq FROM audit
            WHERE seq <= :high GROUP BY request
        )
        SELECT a.seq, a.request, a.time, a.event
        FROM latest JOIN audit AS a ON a.seq = latest.last_seq
        WHERE :before IS NULL OR a.seq < :before
        ORDER BY a.seq DESC LIMIT :take
    """, {"high": high, "before": before, "take": limit + 1}).fetchall()
    items = [{"request": rid, "time": timestamp, "event": event}
             for _, rid, timestamp, event in rows[:limit]]
    return {"items": items, "high": high,
            "next": rows[limit - 1][0] if len(rows) > limit else None}
