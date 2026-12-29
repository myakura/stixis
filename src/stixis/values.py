"""CSS value wrapper dataclasses (`Keyword`, `GenericFamily`, `Url`, `LocalFont`, `Dimension`, `Percentage`)."""

from dataclasses import dataclass

from stixis._syntax.serialize import (
    _is_valid_dimension_unit,
    _serialize_dimension_unit,
    ascii_lower,
    serialize_ident,
    serialize_number,
    serialize_string,
    serialize_url,
    serialize_url_modifier,
    validate_finite_number,
)
from stixis.errors import StixisValidationError

GENERIC_FAMILY_KEYWORDS: frozenset[str] = frozenset(
    {
        "serif",
        "sans-serif",
        "cursive",
        "fantasy",
        "monospace",
        "system-ui",
        "math",
        "ui-serif",
        "ui-sans-serif",
        "ui-monospace",
        "ui-rounded",
    }
)

GENERIC_SCRIPT_KEYWORDS: frozenset[str] = frozenset(
    {
        "fangsong",
        "kai",
        "khmer-mul",
        "nastaliq",
    }
)

__all__ = [
    "GENERIC_FAMILY_KEYWORDS",
    "GENERIC_SCRIPT_KEYWORDS",
    "Deg",
    "Dimension",
    "Em",
    "GenericFamily",
    "Keyword",
    "LocalFont",
    "Pct",
    "Percentage",
    "Px",
    "Rem",
    "Url",
    "generic",
]


@dataclass(frozen=True, slots=True)
class Keyword:
    """Explicit CSS identifier or keyword (disambiguates keywords from `<string>` or `<family-name>`)."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or self.value == "":
            raise StixisValidationError("<ident>", "<ident>", self.value)

    def __str__(self) -> str:
        return serialize_ident(self.value)


def normalize_generic_family(raw: str) -> str | None:
    """Return canonical `<generic-family>` text for `raw`, or `None` if invalid."""
    lower = ascii_lower(raw.strip())
    if lower in GENERIC_FAMILY_KEYWORDS:
        return lower
    if lower.startswith("generic(") and lower.endswith(")"):
        inner = lower[8:-1].strip()
        if inner in GENERIC_SCRIPT_KEYWORDS:
            return f"generic({inner})"
    return None


@dataclass(frozen=True, slots=True)
class GenericFamily:
    """Explicit `<generic-family>` value for `font-family` (e.g., `serif`, `generic(kai)`)."""

    name: str

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or normalize_generic_family(self.name) is None:
            raise StixisValidationError("<generic-family>", "<generic-family>", self.name)

    def __str__(self) -> str:
        normalized = normalize_generic_family(self.name)
        assert normalized is not None
        return normalized


def generic(name: str) -> GenericFamily:
    """Construct an explicit `<generic-family>` value (such as `generic('serif')` or `generic('generic(kai)')`)."""
    return GenericFamily(name)


@dataclass(frozen=True, slots=True)
class Url:
    """Explicit `<url>` value."""

    value: str
    modifiers: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise StixisValidationError("<url>", "<url>", self.value)
        if not isinstance(self.modifiers, tuple):
            raise StixisValidationError("<url-modifier>", "<url-modifier>", self.modifiers)
        for mod in self.modifiers:
            serialize_url_modifier(mod)

    def __str__(self) -> str:
        return serialize_url(self.value, modifiers=self.modifiers)


@dataclass(frozen=True, slots=True)
class LocalFont:
    """Explicit `local(<font-family-name>)` value for `@font-face` `src`."""

    family: str

    def __post_init__(self) -> None:
        if not isinstance(self.family, str) or self.family == "":
            raise StixisValidationError("<font-src>", "<font-src>", self.family)

    def __str__(self) -> str:
        return f"local({serialize_string(self.family)})"


@dataclass(frozen=True, slots=True)
class Dimension:
    """A numeric value paired with a CSS unit (`<length>`, `<angle>`, `<time>`, `<frequency>`, `<resolution>`, `<flex>`)."""

    value: int | float
    unit: str

    def __post_init__(self) -> None:
        validate_finite_number(self.value, target="<dimension>", expected_syntax="<dimension>")
        if not _is_valid_dimension_unit(self.unit):
            raise StixisValidationError("<dimension>", "<dimension>", self.unit)

    def __str__(self) -> str:
        return f"{serialize_number(self.value)}{_serialize_dimension_unit(self.unit)}"


@dataclass(frozen=True, slots=True)
class Percentage:
    """A numeric percentage value (`<percentage>`)."""

    value: int | float

    def __post_init__(self) -> None:
        validate_finite_number(self.value, target="<percentage>", expected_syntax="<percentage>")

    def __str__(self) -> str:
        return f"{serialize_number(self.value)}%"


def Pct(value: float) -> Percentage:
    """Shorthand constructor for `Percentage(value)`."""
    return Percentage(value)


def Deg(value: float) -> Dimension:
    """Shorthand constructor for `Dimension(value, 'deg')`."""
    return Dimension(value, "deg")


def Px(value: float) -> Dimension:
    """Shorthand constructor for `Dimension(value, 'px')`."""
    return Dimension(value, "px")


def Rem(value: float) -> Dimension:
    """Shorthand constructor for `Dimension(value, 'rem')`."""
    return Dimension(value, "rem")


def Em(value: float) -> Dimension:
    """Shorthand constructor for `Dimension(value, 'em')`."""
    return Dimension(value, "em")
