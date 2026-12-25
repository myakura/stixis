"""`@font-face` `src` (`<font-src-list>`) serialization and validation (`css-fonts-4` §4.3)."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from stixis._syntax.serialize import ascii_lower, serialize_string, serialize_url
from stixis.errors import StixisValidationError
from stixis.microsyntax.family_name import serialize_family_name
from stixis.options import DEFAULT_OPTIONS, SerializationOptions
from stixis.values import Keyword, LocalFont, Url

FONT_FORMAT_KEYWORDS: frozenset[str] = frozenset(
    {
        "collection",
        "embedded-opentype",
        "opentype",
        "svg",
        "truetype",
        "woff",
        "woff2",
    }
)

FONT_TECH_KEYWORDS: frozenset[str] = frozenset(
    {
        "features-opentype",
        "features-aat",
        "features-graphite",
        "variations-avarv2",
        "color-colrv0",
        "color-colrv1",
        "color-svg",
        "color-sbix",
        "color-cbdt",
        "variations",
        "palettes",
        "incremental",
    }
)


@dataclass(frozen=True, slots=True)
class FontSrc:
    """Structured representation of a single `<font-src>` entry in `@font-face` `src`."""

    url: str | Url | None = None
    local: str | None = None
    format: str | Keyword | None = None
    tech: str | Keyword | Sequence[str | Keyword] | None = None

    def __post_init__(self) -> None:
        if (self.url is None) == (self.local is None):
            raise StixisValidationError(
                "src",
                "<font-src-list>",
                self,
                "FontSrc requires exactly one of `url` or `local`.",
            )
        if self.local is not None:
            if self.format is not None or self.tech is not None:
                raise StixisValidationError(
                    "src",
                    "<font-src-list>",
                    self,
                    "local() font sources cannot have format() or tech() modifiers.",
                )
            if not isinstance(self.local, str) or not self.local:
                raise StixisValidationError("src", "<font-src>", self.local)
            _serialize_local_font(self.local, target="src")
            return

        if isinstance(self.url, str):
            if not self.url:
                raise StixisValidationError("src", "<font-src>", self.url)
            serialize_url(self.url)
        elif isinstance(self.url, Url):
            serialize_url(self.url)
        else:
            raise StixisValidationError("src", "<font-src>", self.url)

        if self.format is not None:
            serialize_font_format(self.format, target="src")
        if self.tech is not None:
            if isinstance(self.tech, Sequence) and not isinstance(self.tech, (str, bytes, tuple)):
                object.__setattr__(self, "tech", tuple(self.tech))
            serialize_font_tech(self.tech, target="src")


def serialize_font_format(
    fmt: str | Keyword,
    *,
    is_quoted_token: bool = False,
    options: SerializationOptions = DEFAULT_OPTIONS,
    target: str = "src",
) -> str:
    """Validate and serialize a `format(<font-format>)` modifier."""
    expected_syntax = "<font-format>"
    if isinstance(fmt, Keyword):
        raw = fmt.value
        is_quoted = False
    elif isinstance(fmt, str):
        raw = fmt
        is_quoted = is_quoted_token
    else:
        raise StixisValidationError(target, expected_syntax, fmt)

    if not raw:
        raise StixisValidationError(target, expected_syntax, fmt)

    lower = ascii_lower(raw)
    if is_quoted:
        return f"format({serialize_string(raw, options=options)})"

    if lower not in FONT_FORMAT_KEYWORDS:
        raise StixisValidationError(target, expected_syntax, fmt)

    if options.quote_font_format:
        return f"format({serialize_string(lower, options=options)})"
    return f"format({lower})"


def serialize_font_tech(
    tech: str | Keyword | Sequence[str | Keyword],
    *,
    target: str = "src",
) -> str:
    """Validate and serialize a `tech(<font-tech>#)` modifier (keywords only, ASCII-lowercased)."""
    expected_syntax = "tech( <font-tech># )"
    items: Sequence[str | Keyword]
    if isinstance(tech, (str, Keyword)):
        items = (tech,)
    elif isinstance(tech, Sequence):
        items = tech
    else:
        raise StixisValidationError(target, expected_syntax, tech)

    if not items:
        raise StixisValidationError(target, expected_syntax, tech)

    normalized: list[str] = []
    for item in items:
        if isinstance(item, Keyword):
            raw = item.value
        elif isinstance(item, str):
            raw = item
        else:
            raise StixisValidationError(target, expected_syntax, tech)
        lower = ascii_lower(raw.strip())
        if lower not in FONT_TECH_KEYWORDS:
            raise StixisValidationError(target, expected_syntax, item)
        normalized.append(lower)

    return f"tech({', '.join(normalized)})"


def _serialize_local_font(
    family: str,
    *,
    options: SerializationOptions = DEFAULT_OPTIONS,
    target: str = "src",
    expected_syntax: str = "<font-src>",
    invalid_value: Any = None,
) -> str:
    err_val = family if invalid_value is None else invalid_value
    if not family:
        raise StixisValidationError(target, expected_syntax, err_val)
    fam_str = serialize_family_name(family, options=options, target=target, is_quoted_token=True)
    return f"local({fam_str})"


def serialize_single_font_src(
    item: Any,
    *,
    options: SerializationOptions = DEFAULT_OPTIONS,
    target: str = "src",
) -> str:
    """Validate and serialize a single `<font-src>` entry from structured Python data."""
    expected_syntax = "<font-src>"

    if isinstance(item, LocalFont):
        return _serialize_local_font(
            item.family,
            options=options,
            target=target,
            expected_syntax=expected_syntax,
            invalid_value=item,
        )

    if isinstance(item, Url):
        return serialize_url(item, options=options)

    if isinstance(item, str):
        if not item:
            raise StixisValidationError(target, expected_syntax, item)
        return serialize_url(item, options=options)

    if isinstance(item, FontSrc):
        if item.local is not None:
            return _serialize_local_font(
                item.local,
                options=options,
                target=target,
                expected_syntax=expected_syntax,
                invalid_value=item,
            )
        assert item.url is not None
        parts = [serialize_url(item.url, options=options)]
        if item.format is not None:
            parts.append(serialize_font_format(item.format, options=options, target=target))
        if item.tech is not None:
            parts.append(serialize_font_tech(item.tech, target=target))
        return " ".join(parts)

    raise StixisValidationError(target, expected_syntax, item)


def serialize_font_src_list(
    value: Any,
    *,
    options: SerializationOptions = DEFAULT_OPTIONS,
    target: str = "src",
) -> str:
    """Validate and serialize a `<font-src-list>` (`<font-src>#`)."""
    expected_syntax = "<font-src-list>"
    if isinstance(value, (str, Url, LocalFont, FontSrc)):
        return serialize_single_font_src(value, options=options, target=target)

    if isinstance(value, Sequence):
        if not value:
            raise StixisValidationError(target, expected_syntax, value)
        return ", ".join(
            serialize_single_font_src(elem, options=options, target=target) for elem in value
        )

    raise StixisValidationError(target, expected_syntax, value)
