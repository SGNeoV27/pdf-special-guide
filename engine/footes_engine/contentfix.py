"""Small repairs to a page's drawing instructions before MuPDF rewrites them.

When text is removed, MuPDF rewrites the page's content stream. Its rewriter drops line-style
settings (line width and similar) that sit inside a text block (between BT and ET). Some PDF writers
put them there to draw "fake bold" text: regular letters drawn filled and outlined (2 Tr) with a thin
outline (0.225 w). Without the width, the outline falls back to 1 point and every such heading on
the page suddenly looks heavy. Moving those settings to just before the text block draws exactly the
same; an invisible off-page stroke after them makes the rewriter keep them.
"""

from __future__ import annotations

import pymupdf

_LINE_STYLE_OPS = {b"w", b"J", b"j", b"M", b"d"}
_SHOW_OPS = {b"Tj", b"TJ", b"'", b'"'}
_DELIMS = b"()<>[]{}/%"
_WHITE = b" \t\r\n\f\x00"


def _tokens(data: bytes):
    """Yield (start, end, kind) for each token: kind is 'op' for operators, 'obj' otherwise.
    Raises ValueError for content this simple reader doesn't handle (inline images)."""
    i, n = 0, len(data)
    while i < n:
        c = data[i]
        if c in _WHITE:
            i += 1
            continue
        start = i
        if c == 0x25:  # % comment
            while i < n and data[i] not in b"\r\n":
                i += 1
            continue
        if c == 0x28:  # ( literal string )
            depth = 0
            while i < n:
                ch = data[i]
                if ch == 0x5C:  # backslash escape
                    i += 2
                    continue
                if ch == 0x28:
                    depth += 1
                elif ch == 0x29:
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
            yield start, i, "obj"
            continue
        if c == 0x3C:  # < hex > or << dict >>
            if i + 1 < n and data[i + 1] == 0x3C:
                depth = 0
                while i < n:
                    if data[i:i + 2] == b"<<":
                        depth += 1
                        i += 2
                    elif data[i:i + 2] == b">>":
                        depth -= 1
                        i += 2
                        if depth == 0:
                            break
                    else:
                        i += 1
            else:
                end = data.find(b">", i)
                i = n if end < 0 else end + 1
            yield start, i, "obj"
            continue
        if c in b"[]":
            i += 1
            yield start, i, "obj"
            continue
        if c == 0x2F:  # /Name
            i += 1
            while i < n and data[i] not in _WHITE and data[i] not in _DELIMS:
                i += 1
            yield start, i, "obj"
            continue
        while i < n and data[i] not in _WHITE and data[i] not in _DELIMS:
            i += 1
        if i == start:  # stray delimiter such as ')' or '>'
            i += 1
            yield start, i, "obj"
            continue
        word = data[start:i]
        if word == b"BI":
            raise ValueError("inline image")
        kind = "obj" if (word[:1].isdigit() or word[:1] in b"+-.") or word in (b"true", b"false", b"null") else "op"
        yield start, i, kind


def hoist(data: bytes) -> bytes | None:
    """Move line-style settings out of text blocks. Returns new bytes, or None if nothing changed
    or the content is unusual enough to leave alone."""
    try:
        toks = list(_tokens(data))
    except ValueError:
        return None
    moves: list[tuple[int, int, int]] = []  # (bt_start, op_seq_start, op_seq_end)
    operands_start = None
    bt_at = None
    shown = False
    count = 0
    pending: list[tuple[int, int]] = []
    for start, end, kind in toks:
        if kind == "obj":
            if operands_start is None:
                operands_start = start
            continue
        op = data[start:end]
        seq_start = operands_start if operands_start is not None else start
        operands_start = None
        if op == b"BT":
            if bt_at is not None:
                return None  # nested BT: leave alone
            bt_at, shown, count, pending = start, False, 0, []
        elif op == b"ET":
            if bt_at is not None and pending and count == len(pending):
                moves.extend((bt_at, a, b) for a, b in pending)
            bt_at = None
        elif bt_at is not None:
            if op in _SHOW_OPS:
                shown = True
            elif op in _LINE_STYLE_OPS:
                count += 1
                if not shown:
                    pending.append((seq_start, end))
    if not moves:
        return None
    out = bytearray()
    pos = 0
    by_bt: dict[int, list[tuple[int, int]]] = {}
    for bt, a, b in moves:
        by_bt.setdefault(bt, []).append((a, b))
    cut = sorted((a, b) for _, a, b in moves)
    events = sorted([(bt, "bt") for bt in by_bt] + [(a, "cut") for a, _ in cut])
    ends = dict(cut)
    for at, what in events:
        out += data[pos:at]
        if what == "bt":
            # The invisible, off-page stroke makes MuPDF's rewriter keep the settings: it only writes
            # line styles out when something is stroked, and doesn't count outlined text.
            out += b" ".join(data[a:b] for a, b in by_bt[at]) + b" -10000 -10000 m -10000 -10000 l S\n"
            pos = at
        else:
            pos = ends[at]
    out += data[pos:]
    return bytes(out)


def protect_line_styles(page: pymupdf.Page) -> None:
    doc = page.parent
    for xref in page.get_contents():
        data = doc.xref_stream(xref)
        if not data or b"BT" not in data:
            continue
        new = hoist(data)
        if new is not None:
            doc.update_stream(xref, new)
