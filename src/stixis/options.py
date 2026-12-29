"""Configuration options and presets for CSS serialization."""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal

from stixis._generated.specs import DEFAULT_MIN_ENGINES
from stixis.errors import StixisError


@dataclass(frozen=True, slots=True)
class SerializationOptions:
    """Controls CSS serialization details across W3C CSSOM and Cleome compatibility modes."""

    quote_char: Literal['"', "'"] = '"'
    always_quote_family_name: bool = True
    normalize_zero_oblique: bool = False
    font_face_stretch_alias: Literal["font-width", "font-stretch"] = "font-width"
    quote_font_format: bool = False
    min_engines: int = DEFAULT_MIN_ENGINES
    extra_properties: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if self.quote_char not in ('"', "'"):
            raise StixisError(f"quote_char must be '\"' or \"'\", got {self.quote_char!r}")
        if self.font_face_stretch_alias not in ("font-width", "font-stretch"):
            raise StixisError(
                "font_face_stretch_alias must be 'font-width' or 'font-stretch', "
                f"got {self.font_face_stretch_alias!r}"
            )
        if (
            isinstance(self.min_engines, bool)
            or not isinstance(self.min_engines, int)
            or not (0 <= self.min_engines <= 3)
        ):
            raise StixisError(f"min_engines must be an int in 0..3, got {self.min_engines!r}")
        for bool_field in (
            "always_quote_family_name",
            "normalize_zero_oblique",
            "quote_font_format",
        ):
            val = getattr(self, bool_field)
            if type(val) is not bool:
                raise StixisError(f"{bool_field} must be a bool, got {val!r}")
        if not isinstance(self.extra_properties, frozenset) or not all(
            isinstance(p, str) for p in self.extra_properties
        ):
            raise StixisError(
                f"extra_properties must be a frozenset[str], got {self.extra_properties!r}"
            )

    @classmethod
    def cssom(cls, *, min_engines: int | None = None) -> SerializationOptions:
        """Strict W3C CSSOM serialization mode used by Web Platform Tests."""
        eff_min = DEFAULT_MIN_ENGINES if min_engines is None else min_engines
        return cls(
            always_quote_family_name=False,
            normalize_zero_oblique=True,
            min_engines=eff_min,
        )

    @classmethod
    def cleome(cls, *, min_engines: int | None = None) -> SerializationOptions:
        """Cleome-compatible serialization mode (`'` quotes, `font-stretch`, `format('woff2')`)."""
        eff_min = DEFAULT_MIN_ENGINES if min_engines is None else min_engines
        return cls(
            quote_char="'",
            font_face_stretch_alias="font-stretch",
            quote_font_format=True,
            min_engines=eff_min,
        )


DEFAULT_OPTIONS = SerializationOptions()

_ACTIVE_OPTIONS: ContextVar[SerializationOptions | None] = ContextVar(
    "_ACTIVE_OPTIONS", default=None
)


def active_or_explicit_options(
    options: SerializationOptions | None = None,
) -> SerializationOptions | None:
    """Return `options` if provided, otherwise the active context options (or `None` when unset)."""
    if options is not None:
        return options
    return _ACTIVE_OPTIONS.get()


def current_options(options: SerializationOptions | None = None) -> SerializationOptions:
    """Return `options` if provided, otherwise the active context options or `DEFAULT_OPTIONS`."""
    resolved = active_or_explicit_options(options)
    return DEFAULT_OPTIONS if resolved is None else resolved


@contextmanager
def using_options(options: SerializationOptions) -> Generator[SerializationOptions]:
    """Context manager that sets default `SerializationOptions` for AST nodes and serialization helpers in the block."""
    token = _ACTIVE_OPTIONS.set(options)
    try:
        yield options
    finally:
        _ACTIVE_OPTIONS.reset(token)
