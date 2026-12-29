"""`unicode-range` (`<urange>`) parser, formatter, and cascade shadowing compaction (`css-syntax-3` §8)."""

import bisect
import re
from collections.abc import Iterable, Sequence
from typing import Any

from stixis._syntax.tokenizer import CssToken, tokenize_css
from stixis.errors import StixisSyntaxError, StixisValidationError
from stixis.options import DEFAULT_OPTIONS, SerializationOptions

MAX_CODEPOINT = 0x10FFFF

_HEX_RE = re.compile(r"^[0-9A-Fa-f]{1,6}$")
_WILDCARD_RE = re.compile(r"^([0-9A-Fa-f]{0,5})(\?{1,6})$")


def _validate_codepoint(cp: Any, invalid_value: Any) -> int:
    if isinstance(cp, bool) or not isinstance(cp, int) or cp < 0 or cp > MAX_CODEPOINT:
        raise StixisValidationError("unicode-range", "<urange>#", invalid_value)
    return cp


def _parse_urange_body(body: str) -> tuple[int, int] | None:
    """Validate the post-`U+` body of a single `<urange>` item (`css-syntax-3` §8.1)."""
    if not body or any(ch.isspace() for ch in body):
        return None

    if "-" in body:
        parts = body.split("-")
        if len(parts) != 2:
            return None
        start_hex, end_hex = parts
        if not (_HEX_RE.match(start_hex) and _HEX_RE.match(end_hex)):
            return None
        start = int(start_hex, 16)
        end = int(end_hex, 16)
    elif "?" in body:
        m = _WILDCARD_RE.match(body)
        if not m:
            return None
        prefix, qmarks = m.group(1), m.group(2)
        if not (1 <= len(prefix) + len(qmarks) <= 6):
            return None
        start = int(prefix + ("0" * len(qmarks)), 16)
        end = int(prefix + ("F" * len(qmarks)), 16)
    else:
        if not _HEX_RE.match(body):
            return None
        start = end = int(body, 16)

    if start < 0 or end < start or end > MAX_CODEPOINT:
        return None

    return (start, end)


def consume_urange_tokens(
    tokens: Sequence[CssToken],
    pos: int,
) -> tuple[tuple[int, int], int] | None:
    """Consume a single `<urange>` token sequence at `pos` (`css-syntax-3` §8.1)."""
    n = len(tokens)
    if pos + 1 >= n:
        return None
    lead = tokens[pos]
    if lead.kind != "ident" or lead.raw not in ("u", "U"):
        return None

    t1 = tokens[pos + 1]
    if t1.ws_before:
        return None

    cur = pos + 2
    allow_qmarks = False

    if t1.kind == "delim" and t1.value == "+":
        if cur < n and not tokens[cur].ws_before and tokens[cur].kind == "ident":
            cur += 1
        allow_qmarks = True
    elif t1.kind == "dimension":
        allow_qmarks = True
    elif t1.kind == "number":
        if (
            cur < n
            and not tokens[cur].ws_before
            and tokens[cur].kind in ("number", "dimension")
            and tokens[cur].raw.startswith("-")
        ):
            cur += 1
        else:
            allow_qmarks = True
    else:
        return None

    if allow_qmarks:
        while (
            cur < n
            and not tokens[cur].ws_before
            and tokens[cur].kind == "delim"
            and tokens[cur].value == "?"
        ):
            cur += 1

    text = "".join(t.raw for t in tokens[pos + 1 : cur])
    if not text.startswith("+") or len(text) < 2:
        return None
    interval = _parse_urange_body(text[1:])
    if interval is None:
        return None
    return interval, cur


def format_single_urange(
    start: int,
    end: int,
) -> str:
    """Format a validated `(start, end)` inclusive code point interval into canonical `U+XXXX` or `U+XXXX-YYYY`."""
    _validate_codepoint(start, (start, end))
    _validate_codepoint(end, (start, end))
    if end < start:
        raise StixisValidationError("unicode-range", "<urange>#", (start, end))

    if start == end:
        return f"U+{start:X}"
    return f"U+{start:X}-{end:X}"


def serialize_single_urange(
    value: Any,
    *,
    target: str = "<urange>",
) -> str:
    """Validate and format a single `<urange>` CSS string, code point `int`, or `(start, end)` 2-tuple."""
    if isinstance(value, str):
        if not value.strip():
            raise StixisValidationError(target, target, value)
        try:
            tokens = tokenize_css(value)
        except StixisSyntaxError as exc:
            raise StixisValidationError(target, target, value, str(exc)) from exc
        if not tokens:
            raise StixisValidationError(target, target, value)
        consumed = consume_urange_tokens(tokens, 0)
        if consumed is None or consumed[1] != len(tokens):
            raise StixisValidationError(target, target, value)
        start, end = consumed[0]
        return format_single_urange(start, end)
    if isinstance(value, int):
        return format_single_urange(value, value)
    if (
        isinstance(value, tuple)
        and len(value) == 2
        and isinstance(value[0], int)
        and isinstance(value[1], int)
    ):
        return format_single_urange(value[0], value[1])
    raise StixisValidationError(target, target, value)


def _coalesce_codepoint_set(cps: list[int]) -> list[tuple[int, int]]:
    unique_sorted = sorted(set(cps))
    ranges: list[tuple[int, int]] = []
    r_start = r_end = unique_sorted[0]
    for cp in unique_sorted[1:]:
        if cp == r_end + 1:
            r_end = cp
        else:
            ranges.append((r_start, r_end))
            r_start = r_end = cp
    ranges.append((r_start, r_end))
    return ranges


def _merge_intervals(intervals: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    sorted_iv = sorted(intervals)
    merged: list[tuple[int, int]] = [sorted_iv[0]]
    for s, e in sorted_iv[1:]:
        prev_s, prev_e = merged[-1]
        if s <= prev_e + 1:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))
    return merged


def parse_urange(value: Any, *, coalesce: bool = False) -> list[tuple[int, int]]:
    """Parse a CSS `unicode-range` string or structured Python value into a list of `(start, end)` intervals."""
    if isinstance(value, str):
        if not value.strip():
            raise StixisValidationError("unicode-range", "<urange>#", value)
        try:
            tokens = tokenize_css(value)
        except StixisSyntaxError as exc:
            raise StixisValidationError("unicode-range", "<urange>#", value, str(exc)) from exc
        if not tokens:
            raise StixisValidationError("unicode-range", "<urange>#", value)
        segments: list[list[CssToken]] = [[]]
        for tok in tokens:
            if tok.kind == "comma":
                segments.append([])
            else:
                segments[-1].append(tok)
        parsed: list[tuple[int, int]] = []
        for seg in segments:
            if not seg:
                raise StixisValidationError("unicode-range", "<urange>#", value)
            consumed = consume_urange_tokens(seg, 0)
            if consumed is None or consumed[1] != len(seg):
                raise StixisValidationError("unicode-range", "<urange>#", value)
            parsed.append(consumed[0])
        if coalesce and parsed:
            return _merge_intervals(parsed)
        return parsed

    if isinstance(value, bool):
        raise StixisValidationError("unicode-range", "<urange>#", value)

    if isinstance(value, int):
        cp = _validate_codepoint(value, value)
        return [(cp, cp)]

    if (
        isinstance(value, tuple)
        and len(value) == 2
        and isinstance(value[0], int)
        and isinstance(value[1], int)
    ):
        start = _validate_codepoint(value[0], value)
        end = _validate_codepoint(value[1], value)
        if end < start:
            raise StixisValidationError("unicode-range", "<urange>#", value)
        return [(start, end)]

    if isinstance(value, (set, frozenset)):
        if not value:
            raise StixisValidationError("unicode-range", "<urange>#", value)
        return _coalesce_codepoint_set([_validate_codepoint(item, value) for item in value])

    if isinstance(value, Sequence):
        if not value:
            raise StixisValidationError("unicode-range", "<urange>#", value)
        out: list[tuple[int, int]] = []
        int_cps: list[int] = []
        all_plain_ints = True
        for elem in value:
            if isinstance(elem, str):
                all_plain_ints = False
                out.extend(parse_urange(elem, coalesce=coalesce))
            elif isinstance(elem, tuple) and len(elem) == 2:
                all_plain_ints = False
                s = _validate_codepoint(elem[0], value)
                e = _validate_codepoint(elem[1], value)
                if e < s:
                    raise StixisValidationError("unicode-range", "<urange>#", value)
                out.append((s, e))
            elif not isinstance(elem, bool) and isinstance(elem, int):
                cp = _validate_codepoint(elem, value)
                int_cps.append(cp)
                out.append((cp, cp))
            else:
                raise StixisValidationError("unicode-range", "<urange>#", value)
        if all_plain_ints:
            return _coalesce_codepoint_set(int_cps)
        if coalesce:
            return _merge_intervals(out)
        return out

    raise StixisValidationError("unicode-range", "<urange>#", value)


def parse_urange_codepoints(value: Any) -> set[int]:
    """Expand a `unicode-range` value into the set of all covered Unicode code points."""
    intervals = parse_urange(value)
    result: set[int] = set()
    for start, end in intervals:
        result.update(range(start, end + 1))
    return result


def format_urange(
    value: Any,
    *,
    coalesce: bool = False,
    options: SerializationOptions = DEFAULT_OPTIONS,
) -> str:
    """Validate and format a `unicode-range` value into a comma-separated CSS string."""
    intervals = parse_urange(value, coalesce=coalesce)
    return ", ".join(format_single_urange(s, e) for s, e in intervals)


def compact_urange(
    codepoints: Iterable[int],
    forbidden: Iterable[int] = (),
    *,
    max_gap: int = 0x80,
    options: SerializationOptions = DEFAULT_OPTIONS,
) -> str:
    """Compact target code points into minimal `unicode-range` intervals using CSS Cascade Shadowing.

    `max_gap` specifies the maximum number of missing code points between two target code points
    (`cp - prev_end - 1 <= max_gap`) that may be bridged into a single interval when no code point
    in `forbidden` lies inside `(prev_end, cp)`.
    """
    if isinstance(max_gap, bool) or not isinstance(max_gap, int) or max_gap < 0:
        raise StixisValidationError("unicode-range", "<urange>#", max_gap)
    if isinstance(codepoints, (str, bytes)) or not isinstance(codepoints, Iterable):
        raise StixisValidationError("unicode-range", "<urange>#", codepoints)
    if isinstance(forbidden, (str, bytes)) or not isinstance(forbidden, Iterable):
        raise StixisValidationError("unicode-range", "<urange>#", forbidden)

    raw_cps = {_validate_codepoint(cp, cp) for cp in codepoints}
    if not raw_cps:
        raise StixisValidationError("unicode-range", "<urange>#", codepoints)
    cps = sorted(raw_cps)

    forbidden_sorted = sorted(_validate_codepoint(fcp, fcp) for fcp in forbidden)

    intervals: list[tuple[int, int]] = []
    cur_start = cur_end = cps[0]

    for cp in cps[1:]:
        gap = cp - cur_end - 1
        if gap == 0:
            cur_end = cp
            continue
        if gap <= max_gap:
            idx = bisect.bisect_right(forbidden_sorted, cur_end)
            if idx >= len(forbidden_sorted) or forbidden_sorted[idx] >= cp:
                cur_end = cp
                continue
        intervals.append((cur_start, cur_end))
        cur_start = cur_end = cp

    intervals.append((cur_start, cur_end))
    return ", ".join(format_single_urange(s, e) for s, e in intervals)
