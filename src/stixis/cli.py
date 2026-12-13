"""Read-only agent-first CLI (`stixis inspect` and `stixis check`)."""

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, ClassVar, NoReturn

from stixis._generated import specs as _specs
from stixis._generated.specs import (
    ALWAYS_ALLOWED_PROPERTIES,
    ATRULE_DESCRIPTORS,
    ATRULE_PRELUDE_SYNTAXES,
    DEFAULT_MIN_ENGINES,
    PROPERTY_SYNTAXES,
)
from stixis._grammar.targets import normalize_identifier_key, resolve_target_syntax
from stixis._syntax.serialize import ascii_lower
from stixis.api import canonicalize
from stixis.errors import StixisError
from stixis.options import SerializationOptions

EXIT_OK = 0
EXIT_VALIDATION_ERROR = 1
EXIT_USAGE_ERROR = 2
EXIT_NOT_FOUND = 4


class _StixisArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that emits a single-line diagnostic on `stderr` and exits with code 2."""

    def error(self, message: str) -> NoReturn:
        sys.stderr.write(f"error: {message}\n")
        raise SystemExit(EXIT_USAGE_ERROR)


@dataclass(frozen=True, slots=True)
class _AtRuleInspectInfo:
    kind: ClassVar[str] = "at-rule"
    name: str
    prelude_syntax: str | None
    descriptors: frozendict[str, str]

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "name": self.name,
            "prelude_syntax": self.prelude_syntax,
            "descriptors": dict(self.descriptors),
        }


@dataclass(frozen=True, slots=True)
class _DescriptorInspectInfo:
    kind: ClassVar[str] = "descriptor"
    name: str
    at_rule: str
    python_key: str
    syntax: str
    python_inputs: tuple[str, ...]
    all_at_rules: tuple[str, ...] | None = None

    def to_json_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "kind": self.kind,
            "name": self.name,
            "at_rule": self.at_rule,
        }
        if self.all_at_rules is not None:
            payload["all_at_rules"] = list(self.all_at_rules)
        payload["python_key"] = self.python_key
        payload["syntax"] = self.syntax
        payload["python_inputs"] = list(self.python_inputs)
        return payload


@dataclass(frozen=True, slots=True)
class _TypeInspectInfo:
    kind: ClassVar[str] = "type"
    name: str
    syntax: str
    python_inputs: tuple[str, ...]

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "name": self.name,
            "syntax": self.syntax,
            "python_inputs": list(self.python_inputs),
        }


@dataclass(frozen=True, slots=True)
class _PropertyInspectInfo:
    kind: ClassVar[str] = "property"
    name: str
    python_key: str
    syntax: str
    engines: int
    enabled_by_default: bool
    also_descriptor_in: tuple[str, ...]
    python_inputs: tuple[str, ...]

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "name": self.name,
            "python_key": self.python_key,
            "syntax": self.syntax,
            "engines": self.engines,
            "enabled_by_default": self.enabled_by_default,
            "also_descriptor_in": list(self.also_descriptor_in),
            "python_inputs": list(self.python_inputs),
        }


type _InspectInfo = (
    _AtRuleInspectInfo | _DescriptorInspectInfo | _TypeInspectInfo | _PropertyInspectInfo
)


def _describe_python_inputs(name: str, syntax: str) -> tuple[str, ...]:
    """Return concise descriptions of accepted Python input types for `name`."""
    hints: list[str] = ["str"]
    if name in ("unicode-range", "<urange>"):
        hints.append("Sequence[int | tuple[int, int] | str] (code points or (start, end) ranges)")
    elif name in ("font-weight", "<font-weight-absolute>"):
        hints.append("int | float | tuple[int | float, int | float] (1..1000 or range)")
    elif name in ("font-width", "font-stretch", "<font-width-css3>"):
        hints.append("Percentage | tuple[Percentage | str, Percentage | str] (range)")
    elif name == "font-style":
        hints.append(
            "tuple[str, str | Dimension] | tuple[str, Dimension, Dimension] ('oblique' range)"
        )
    elif name in ("ascent-override", "descent-override", "line-gap-override"):
        hints.append("Percentage | tuple[Percentage | str, Percentage | str] (1..2 items)")
    elif name in ("font-feature-settings", "<feature-tag-value>"):
        hints.append("Mapping[str, int | bool] | Sequence[tuple[str, int | bool]]")
    elif name == "font-variation-settings":
        hints.append("Mapping[str, int | float] | Sequence[tuple[str, int | float]]")
    elif name in ("src", "<font-src-list>", "<font-src>"):
        hints.append("FontSrc | Url | LocalFont | Sequence[FontSrc | Url | LocalFont | str]")
    elif name in ("font-family", "<family-name>"):
        hints.append(
            "str (always quoted as <family-name>) | GenericFamily | Keyword | Sequence[...]"
        )
    elif (
        "<number" in syntax
        or "<integer" in syntax
        or "<length" in syntax
        or "<percentage" in syntax
    ):
        hints.append("int | float | Dimension | Percentage")
    if "#" in syntax or "+" in syntax:
        hints.append("list[...] | tuple[...]")
    return tuple(hints)


def _lookup_bare_descriptor(norm: str) -> _DescriptorInspectInfo | None:
    matching_at = [
        (at_name, descs[norm])
        for at_name, descs in sorted(ATRULE_DESCRIPTORS.items())
        if norm in descs
    ]
    if not matching_at:
        return None
    at_name, desc_syn = matching_at[0]
    return _DescriptorInspectInfo(
        name=norm,
        at_rule=at_name,
        all_at_rules=tuple(a for a, _ in matching_at),
        python_key=norm.replace("-", "_"),
        syntax=desc_syn,
        python_inputs=_describe_python_inputs(norm, desc_syn),
    )


def _inspect_target(raw_target: str, *, at_rule: str | None = None) -> _InspectInfo | None:
    target = raw_target.strip()
    if not target:
        return None

    if at_rule is None and target.startswith("@") and "/" not in target:
        norm_at = ascii_lower(target)
        if norm_at not in ATRULE_DESCRIPTORS and norm_at not in ATRULE_PRELUDE_SYNTAXES:
            return None
        descs = ATRULE_DESCRIPTORS.get(norm_at, {})
        prelude = ATRULE_PRELUDE_SYNTAXES.get(norm_at)
        return _AtRuleInspectInfo(
            name=norm_at,
            prelude_syntax=prelude,
            descriptors=frozendict(sorted(descs.items())),
        )

    try:
        norm_name, norm_at, syn, _ = resolve_target_syntax(
            target,
            at_rule=at_rule,
            options=SerializationOptions(min_engines=0),
        )
    except StixisError:
        if at_rule is None and not target.startswith(("<", "@")):
            try:
                norm = normalize_identifier_key(target)
            except StixisError:
                return None
            return _lookup_bare_descriptor(norm)
        return None

    if norm_at is not None:
        return _DescriptorInspectInfo(
            name=norm_name,
            at_rule=norm_at,
            python_key=norm_name.replace("-", "_"),
            syntax=syn,
            python_inputs=_describe_python_inputs(norm_name, syn),
        )

    if norm_name.startswith("<") and norm_name.endswith(">"):
        if not target.startswith("<") and norm_name[1:-1] not in PROPERTY_SYNTAXES:
            desc_info = _lookup_bare_descriptor(norm_name[1:-1])
            if desc_info is not None:
                return desc_info
        return _TypeInspectInfo(
            name=norm_name,
            syntax=syn,
            python_inputs=_describe_python_inputs(norm_name, syn),
        )

    if norm_name in PROPERTY_SYNTAXES:
        eng = _specs.PROPERTY_ENGINE_COUNTS.get(norm_name, 0)
        also_in_at_rules = tuple(
            sorted(at_name for at_name, descs in ATRULE_DESCRIPTORS.items() if norm_name in descs)
        )
        return _PropertyInspectInfo(
            name=norm_name,
            python_key=norm_name.replace("-", "_"),
            syntax=syn,
            engines=eng,
            enabled_by_default=eng >= DEFAULT_MIN_ENGINES or norm_name in ALWAYS_ALLOWED_PROPERTIES,
            also_descriptor_in=also_in_at_rules,
            python_inputs=_describe_python_inputs(norm_name, syn),
        )

    return None


def _run_inspect(args: argparse.Namespace) -> int:
    info = _inspect_target(args.target, at_rule=args.at_rule)
    if info is None:
        ctx = f" (in {args.at_rule})" if args.at_rule else ""
        sys.stderr.write(f"error: unknown CSS target {args.target!r}{ctx}\n")
        return EXIT_NOT_FOUND

    if args.json:
        sys.stdout.write(json.dumps(info.to_json_dict(), ensure_ascii=False, indent=2) + "\n")
        return EXIT_OK

    if isinstance(info, _AtRuleInspectInfo):
        sys.stdout.write(f"{info.name} (at-rule)\n")
        if info.prelude_syntax:
            sys.stdout.write(f"  prelude: {info.prelude_syntax}\n")
        if info.descriptors:
            sys.stdout.write(f"  descriptors ({len(info.descriptors)}):\n")
            for d_name, d_syn in info.descriptors.items():
                sys.stdout.write(f"    {d_name}: {d_syn}\n")
        return EXIT_OK

    header = f"{info.name} ({info.kind})"
    if isinstance(info, _DescriptorInspectInfo):
        header = f"{info.at_rule}/{info.name} ({info.kind})"
    sys.stdout.write(f"{header}\n")
    sys.stdout.write(f"  syntax: {info.syntax}\n")
    if isinstance(info, (_DescriptorInspectInfo, _PropertyInspectInfo)):
        sys.stdout.write(f"  python_key: {info.python_key}\n")
    if isinstance(info, _PropertyInspectInfo):
        status_note = (
            "enabled"
            if info.enabled_by_default
            else f"disabled by default (requires min_engines<={info.engines})"
        )
        sys.stdout.write(f"  engines: {info.engines}/3 ({status_note})\n")
        if info.also_descriptor_in:
            sys.stdout.write(f"  also_descriptor_in: {', '.join(info.also_descriptor_in)}\n")
    if info.python_inputs:
        sys.stdout.write(f"  python_inputs: {' | '.join(info.python_inputs)}\n")
    return EXIT_OK


def _run_check(args: argparse.Namespace) -> int:
    target: str = args.target
    at_rule: str | None = args.at_rule

    stripped = target.strip()
    if not stripped:
        ctx = f" (in {at_rule})" if at_rule else ""
        sys.stderr.write(f"error: unknown CSS target {target!r}{ctx}\n")
        return EXIT_NOT_FOUND

    is_custom_prop = False
    if not stripped.startswith(("<", "@")) and at_rule is None:
        try:
            norm_prop = normalize_identifier_key(stripped)
            is_custom_prop = norm_prop.startswith("--") and len(norm_prop) >= 3
        except StixisError:
            is_custom_prop = False

    info = _inspect_target(target, at_rule=at_rule)
    if not is_custom_prop and (info is None or isinstance(info, _AtRuleInspectInfo)):
        ctx = f" (in {at_rule})" if at_rule else ""
        sys.stderr.write(f"error: unknown CSS target {target!r}{ctx}\n")
        return EXIT_NOT_FOUND

    effective_target = target
    effective_at_rule = at_rule
    if isinstance(info, _DescriptorInspectInfo):
        effective_target = info.name
        if effective_at_rule is None:
            effective_at_rule = info.at_rule

    try:
        opts = SerializationOptions(min_engines=args.min_engines)
        canonical = canonicalize(
            effective_target, args.value, at_rule=effective_at_rule, options=opts
        )
    except StixisError as exc:
        msg = str(exc).splitlines()[0] if str(exc) else "invalid CSS value"
        sys.stderr.write(f"error: {msg}\n")
        return EXIT_VALIDATION_ERROR

    sys.stdout.write(f"{canonical}\n")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    """Build the read-only `stixis` CLI argument parser."""
    parser = _StixisArgumentParser(
        prog="stixis",
        description="Inspect W3C @webref/css syntax definitions and validate/canonicalize CSS values.",
    )
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    inspect_p = subparsers.add_parser(
        "inspect",
        help="Show the Value Definition Syntax, descriptors, and Python input types for a property, @at-rule, or <type>.",
    )
    inspect_p.add_argument(
        "target",
        help="CSS property ('font-style'), at-rule ('@font-face'), descriptor ('@font-face/src'), or type ('<font-src>').",
    )
    inspect_p.add_argument(
        "--at-rule",
        dest="at_rule",
        default=None,
        help="Scope lookup to descriptors of a specific at-rule (e.g. '@font-face').",
    )
    inspect_p.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON to stdout.",
    )
    inspect_p.set_defaults(handler=_run_inspect)

    check_p = subparsers.add_parser(
        "check",
        help="Validate and canonicalize a CSS value against a property, descriptor, or <type>.",
    )
    check_p.add_argument(
        "target",
        help="CSS property ('font-style'), descriptor ('src'), or type ('<urange>').",
    )
    check_p.add_argument(
        "value",
        help="CSS value text to validate and canonicalize.",
    )
    check_p.add_argument(
        "--at-rule",
        dest="at_rule",
        default=None,
        help="Validate as a descriptor of the specified at-rule (e.g. '@font-face').",
    )
    check_p.add_argument(
        "--min-engines",
        dest="min_engines",
        type=int,
        choices=(0, 1, 2, 3),
        default=DEFAULT_MIN_ENGINES,
        help="Minimum browser engine count required for CSS properties (0..3, default: 2).",
    )
    check_p.set_defaults(handler=_run_check)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning exit codes `0` (valid), `1` (invalid CSS), `2` (bad CLI usage), or `4` (unknown target)."""
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else EXIT_USAGE_ERROR
        return code
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help(sys.stderr)
        return EXIT_USAGE_ERROR
    return int(handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
