"""1-to-2 value range (`{1,2}`) serialization for variable font descriptors and properties."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

from stixis._generated.units import LOWER_TO_CANONICAL_UNIT, UNITS_BY_TYPE
from stixis._syntax.serialize import (
    serialize_dimension,
    serialize_number,
    serialize_percentage,
)
from stixis._syntax.tokenizer import CssToken, tokenize_css
from stixis.errors import StixisSyntaxError, StixisValidationError
from stixis.options import DEFAULT_OPTIONS, SerializationOptions
from stixis.values import (
    Dimension,
    Keyword,
    Percentage,
)

ANGLE_UNITS: frozenset[str] = UNITS_BY_TYPE["<angle>"]
ANGLE_UNITS_LOWER: dict[str, str] = LOWER_TO_CANONICAL_UNIT["<angle>"]

FONT_WIDTH_KEYWORDS: frozenset[str] = frozenset(
    {
        "normal",
        "ultra-condensed",
        "extra-condensed",
        "condensed",
        "semi-condensed",
        "semi-expanded",
        "expanded",
        "extra-expanded",
        "ultra-expanded",
    }
)


def _tokenize_value(
    value: str,
    *,
    target: str,
    expected_syntax: str,
) -> list[CssToken]:
    try:
        return tokenize_css(value)
    except StixisSyntaxError as exc:
        raise StixisValidationError(target, expected_syntax, value) from exc


def angle_to_deg(val: float, unit: str) -> float:
    """Convert an angle value in `deg`, `grad`, `rad`, or `turn` to degrees for range validation."""
    u = unit.lower()
    if u == "deg":
        return val
    if u == "grad":
        return val * 0.9
    if u == "rad":
        return val * 180.0 / math.pi
    if u == "turn":
        return val * 360.0
    raise ValueError(f"Unknown angle unit: {unit}")


def serialize_angle_value(
    value: Any,
    *,
    min_deg: float | None = None,
    max_deg: float | None = None,
    target: str = "<angle>",
    expected_syntax: str = "<angle>",
) -> tuple[str, float]:
    """Validate and serialize an `<angle>` from `Dimension` or an angle string."""
    num: int | float
    unit: str
    err_value: Any = value
    if isinstance(value, Dimension):
        num = value.value
        unit = value.unit
    elif isinstance(value, CssToken):
        err_value = value.raw
        if value.kind != "dimension" or value.num is None:
            raise StixisValidationError(target, expected_syntax, err_value)
        num = value.num
        unit = value.unit.lower()
    elif isinstance(value, str):
        tokens = _tokenize_value(value, target=target, expected_syntax=expected_syntax)
        if len(tokens) != 1 or tokens[0].kind != "dimension" or tokens[0].num is None:
            raise StixisValidationError(target, expected_syntax, value)
        num = tokens[0].num
        unit = tokens[0].unit.lower()
    else:
        raise StixisValidationError(target, expected_syntax, value)

    if unit.lower() not in ANGLE_UNITS_LOWER:
        raise StixisValidationError(target, expected_syntax, err_value)

    if isinstance(num, float):
        if not math.isfinite(num):
            raise StixisValidationError(target, expected_syntax, err_value)
        fnum = num
    else:
        try:
            fnum = float(num)
        except OverflowError as exc:
            raise StixisValidationError(target, expected_syntax, err_value) from exc

    deg = angle_to_deg(fnum, unit)
    if min_deg is not None and deg < min_deg - 1e-9:
        raise StixisValidationError(target, expected_syntax, err_value)
    if max_deg is not None and deg > max_deg + 1e-9:
        raise StixisValidationError(target, expected_syntax, err_value)

    serialized = serialize_dimension(
        Dimension(num, unit.lower()),
        allowed_units=ANGLE_UNITS,
        lower_to_canonical=ANGLE_UNITS_LOWER,
        target=target,
        expected_syntax=expected_syntax,
    )
    return serialized, deg


def serialize_one_or_two(
    value: Any,
    item_serializer: Callable[[Any], str],
    *,
    target: str,
    expected_syntax: str,
) -> str:
    """Serialize a `{1,2}` range value from a single item or a 2-element sequence."""
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        if not (1 <= len(value) <= 2):
            raise StixisValidationError(target, expected_syntax, value)
        return " ".join(item_serializer(v) for v in value)
    return item_serializer(value)


def _serialize_weight_item(
    item: Any,
    *,
    allow_relative: bool,
    target: str,
    expected_syntax: str,
) -> str:
    if isinstance(item, Keyword):
        item = item.value
    if isinstance(item, str):
        tokens = _tokenize_value(item, target=target, expected_syntax=expected_syntax)
        if len(tokens) == 1:
            tok = tokens[0]
            if tok.kind == "ident":
                lower = tok.value.lower()
                if lower in ("normal", "bold"):
                    return lower
                if allow_relative and lower in ("bolder", "lighter"):
                    return lower
            elif tok.kind == "number" and tok.num is not None:
                return serialize_number(
                    tok.num, min_val=1, max_val=1000, target=target, expected_syntax=expected_syntax
                )
        raise StixisValidationError(target, expected_syntax, item)
    return serialize_number(
        item, min_val=1, max_val=1000, target=target, expected_syntax=expected_syntax
    )


def serialize_font_weight(
    value: Any,
    *,
    is_descriptor: bool = False,
    target: str = "font-weight",
) -> str:
    """Serialize `font-weight` for either a style rule or `@font-face` descriptor (`{1,2}`)."""
    if is_descriptor:
        expected_syntax = "auto | <font-weight-absolute>{1,2}"
        if isinstance(value, (str, Keyword)) and str(value).strip().lower() == "auto":
            return "auto"
        return serialize_one_or_two(
            value,
            lambda item: _serialize_weight_item(
                item, allow_relative=False, target=target, expected_syntax=expected_syntax
            ),
            target=target,
            expected_syntax=expected_syntax,
        )
    expected_syntax = "<font-weight-absolute> | bolder | lighter"
    return _serialize_weight_item(
        value, allow_relative=True, target=target, expected_syntax=expected_syntax
    )


def _serialize_width_item(
    item: Any,
    *,
    target: str,
    expected_syntax: str,
) -> str:
    if isinstance(item, Keyword):
        item = item.value
    if isinstance(item, str):
        tokens = _tokenize_value(item, target=target, expected_syntax=expected_syntax)
        if len(tokens) == 1:
            tok = tokens[0]
            if tok.kind == "ident":
                lower = tok.value.lower()
                if lower in FONT_WIDTH_KEYWORDS:
                    return lower
            elif tok.kind == "percentage" and tok.num is not None and math.isfinite(tok.num):
                return serialize_percentage(
                    Percentage(tok.num), min_val=0, target=target, expected_syntax=expected_syntax
                )
        raise StixisValidationError(target, expected_syntax, item)
    return serialize_percentage(item, min_val=0, target=target, expected_syntax=expected_syntax)


def serialize_font_width(
    value: Any,
    *,
    is_descriptor: bool = False,
    target: str = "font-width",
) -> str:
    """Serialize `font-width` / `font-stretch` for either a style rule or `@font-face` descriptor (`{1,2}`)."""
    if is_descriptor:
        expected_syntax = "auto | <'font-width'>{1,2}"
        if isinstance(value, (str, Keyword)) and str(value).strip().lower() == "auto":
            return "auto"
        return serialize_one_or_two(
            value,
            lambda item: _serialize_width_item(
                item, target=target, expected_syntax=expected_syntax
            ),
            target=target,
            expected_syntax=expected_syntax,
        )
    expected_syntax = "normal | <percentage [0,∞]> | ultra-condensed | extra-condensed | condensed | semi-condensed | semi-expanded | expanded | extra-expanded | ultra-expanded"
    return _serialize_width_item(value, target=target, expected_syntax=expected_syntax)


def _format_oblique_angles(
    parts: Sequence[Any],
    *,
    is_descriptor: bool,
    options: SerializationOptions,
    target: str,
    expected_syntax: str,
    raw_value: Any,
) -> str:
    if not parts or len(parts) > (2 if is_descriptor else 1):
        raise StixisValidationError(target, expected_syntax, raw_value)
    angles = [
        serialize_angle_value(
            part,
            min_deg=-90.0,
            max_deg=90.0,
            target=target,
            expected_syntax=expected_syntax,
        )
        for part in parts
    ]
    if (
        not is_descriptor
        and len(angles) == 1
        and angles[0][1] == 0.0
        and options.normalize_zero_oblique
    ):
        return "normal"
    return "oblique " + " ".join(a[0] for a in angles)


def serialize_font_style(
    value: Any,
    *,
    is_descriptor: bool = False,
    options: SerializationOptions = DEFAULT_OPTIONS,
    target: str = "font-style",
) -> str:
    """Serialize `font-style` for either a style rule or `@font-face` descriptor (`oblique <angle [-90deg,90deg]>{1,2}`)."""
    expected_syntax = (
        "auto | normal | italic | left | right | oblique [ <angle [-90deg,90deg]>{1,2} ]?"
        if is_descriptor
        else "normal | italic | left | right | oblique <angle [-90deg,90deg]>?"
    )

    if isinstance(value, Keyword):
        value = value.value

    if isinstance(value, str):
        tokens = _tokenize_value(value, target=target, expected_syntax=expected_syntax)
        if not tokens or tokens[0].kind != "ident":
            raise StixisValidationError(target, expected_syntax, value)
        first_kw = tokens[0].value.lower()
        if len(tokens) == 1:
            if first_kw in ("normal", "italic", "left", "right", "oblique"):
                return first_kw
            if is_descriptor and first_kw == "auto":
                return "auto"
            raise StixisValidationError(target, expected_syntax, value)
        if first_kw == "oblique":
            return _format_oblique_angles(
                tokens[1:],
                is_descriptor=is_descriptor,
                options=options,
                target=target,
                expected_syntax=expected_syntax,
                raw_value=value,
            )
        raise StixisValidationError(target, expected_syntax, value)

    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        if not value:
            raise StixisValidationError(target, expected_syntax, value)
        first = value[0].value if isinstance(value[0], Keyword) else value[0]
        if isinstance(first, str):
            first_tokens = _tokenize_value(first, target=target, expected_syntax=expected_syntax)
            if (
                len(first_tokens) == 1
                and first_tokens[0].kind == "ident"
                and first_tokens[0].value.lower() == "oblique"
            ):
                tail = list(value[1:])
                if not tail:
                    return "oblique"
                return _format_oblique_angles(
                    tail,
                    is_descriptor=is_descriptor,
                    options=options,
                    target=target,
                    expected_syntax=expected_syntax,
                    raw_value=value,
                )

    raise StixisValidationError(target, expected_syntax, value)


def _serialize_metric_override_item(
    item: Any,
    *,
    allow_from_font: bool,
    min_val: float | None,
    target: str,
    expected_syntax: str,
) -> str:
    if isinstance(item, Keyword):
        item = item.value
    if isinstance(item, str):
        tokens = _tokenize_value(item, target=target, expected_syntax=expected_syntax)
        if len(tokens) == 1:
            tok = tokens[0]
            if tok.kind == "ident":
                lower = tok.value.lower()
                if lower == "normal":
                    return "normal"
                if allow_from_font and lower == "from-font":
                    return "from-font"
            elif tok.kind == "percentage" and tok.num is not None and math.isfinite(tok.num):
                return serialize_percentage(
                    Percentage(tok.num),
                    min_val=min_val,
                    target=target,
                    expected_syntax=expected_syntax,
                )
        raise StixisValidationError(target, expected_syntax, item)
    return serialize_percentage(
        item, min_val=min_val, target=target, expected_syntax=expected_syntax
    )


def serialize_metric_override(
    value: Any,
    *,
    allow_from_font: bool = False,
    min_val: float | None = 0.0,
    target: str = "ascent-override",
) -> str:
    """Serialize `[ normal | <percentage [0,∞]> ]{1,2}` metric override descriptors (`css-fonts-4` & `css-fonts-5`)."""
    expected_syntax = (
        "[ normal | from-font | <percentage> ]{1,2}"
        if allow_from_font and min_val is None
        else "[ normal | from-font | <percentage [0,∞]> ]{1,2}"
        if allow_from_font
        else "[ normal | <percentage [0,∞]> ]{1,2}"
    )
    return serialize_one_or_two(
        value,
        lambda item: _serialize_metric_override_item(
            item,
            allow_from_font=allow_from_font,
            min_val=min_val,
            target=target,
            expected_syntax=expected_syntax,
        ),
        target=target,
        expected_syntax=expected_syntax,
    )
