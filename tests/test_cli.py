"""Unit tests for Stixis CLI subcommands, exit codes, and subprocess entrypoint."""

import json
import subprocess
import sys

import pytest

from stixis.cli import (
    EXIT_NOT_FOUND,
    EXIT_OK,
    EXIT_USAGE_ERROR,
    EXIT_VALIDATION_ERROR,
)
from stixis.cli import (
    main as cli_main,
)


def test_cli_inspect_and_check_exit_codes(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(["inspect", "font-style"])
    captured = capsys.readouterr()
    assert rc == EXIT_OK
    assert "font-style (property)" in captured.out
    assert "syntax:" in captured.out

    rc = cli_main(["inspect", "@font-face", "--json"])
    captured = capsys.readouterr()
    assert rc == EXIT_OK
    payload = json.loads(captured.out)
    assert payload["kind"] == "at-rule"
    assert payload["name"] == "@font-face"
    assert "unicode-range" in payload["descriptors"]
    assert "font-stretch" in payload["descriptors"]

    rc = cli_main(["inspect", "<font-src>"])
    captured = capsys.readouterr()
    assert rc == EXIT_OK
    assert "<font-src> (type)" in captured.out

    rc = cli_main(["inspect", "unknown-nonexistent-target"])
    captured = capsys.readouterr()
    assert rc == EXIT_NOT_FOUND
    assert captured.out == ""
    assert len(captured.err.strip().splitlines()) == 1

    rc = cli_main(["check", "font-weight", "100 900", "--at-rule", "@font-face"])
    captured = capsys.readouterr()
    assert rc == EXIT_OK
    assert captured.out.strip() == "100 900"

    rc = cli_main(["check", "font-weight", "2000"])
    captured = capsys.readouterr()
    assert rc == EXIT_VALIDATION_ERROR
    assert captured.out == ""
    assert len(captured.err.strip().splitlines()) == 1

    rc = cli_main(["check", "unknown-prop", "10px"])
    captured = capsys.readouterr()
    assert rc == EXIT_NOT_FOUND
    assert len(captured.err.strip().splitlines()) == 1

    rc = cli_main(["check", "@font-face", "foo"])
    captured = capsys.readouterr()
    assert rc == EXIT_NOT_FOUND
    assert captured.out == ""
    assert len(captured.err.strip().splitlines()) == 1

    rc = cli_main(["check"])
    captured = capsys.readouterr()
    assert rc == EXIT_USAGE_ERROR
    assert len(captured.err.strip().splitlines()) == 1


def test_cli_subprocess_entrypoint() -> None:
    res = subprocess.run(
        [
            sys.executable,
            "-m",
            "stixis.cli",
            "check",
            "unicode-range",
            "u+3040-309f",
            "--at-rule",
            "@font-face",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    assert res.stdout.strip() == "U+3040-309F"


def test_cli_ascii_case_insensitive_check_and_inspect(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Issue #149: CLI check/inspect match CSS keywords and at-rules ASCII case-insensitively only."""
    rc_ascii = cli_main(["check", "display", "blocK"])
    captured = capsys.readouterr()
    assert rc_ascii == EXIT_OK
    assert captured.out.strip() == "block"

    rc_kelvin = cli_main(["check", "display", "bloc\u212a"])
    captured = capsys.readouterr()
    assert rc_kelvin == EXIT_VALIDATION_ERROR
    assert "Invalid value for 'display'" in captured.err

    rc_bad_at = cli_main(["inspect", "@\u212aeyframes"])
    captured = capsys.readouterr()
    assert rc_bad_at == EXIT_NOT_FOUND
    assert "unknown CSS target" in captured.err


def test_cli_check_preserves_custom_property_function_casing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Issue #150: CLI check preserves function casing in custom properties and substitution values."""
    rc_custom = cli_main(["check", "--", "--size", "--MyFunc(AbC)"])
    captured = capsys.readouterr()
    assert rc_custom == EXIT_OK
    assert captured.out.strip() == "--MyFunc(AbC)"

    rc_subst = cli_main(["check", "transform", "s\u212aew(var(--angle))"])
    captured = capsys.readouterr()
    assert rc_subst == EXIT_OK
    assert captured.out.strip() == "s\u212aew(var(--angle))"


def test_cli_check_preserves_selector_whitespace(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Issue #153: CLI check omits forbidden spaces in selectors while keeping descendant combinators."""
    for target, raw, expected in (
        ("<pseudo-class-selector>", ":hover", ":hover"),
        ("<pseudo-class-selector>", ":is(.a)", ":is(.a)"),
        ("<pseudo-element-selector>", "::before", "::before"),
        ("<class-selector>", ".a", ".a"),
        ("<selector-list>", "a:hover", "a:hover"),
        ("<selector-list>", ".a.b", ".a.b"),
        ("<selector-list>", ".a .b", ".a .b"),
    ):
        rc = cli_main(["check", target, raw])
        captured = capsys.readouterr()
        assert rc == EXIT_OK
        assert captured.out.strip() == expected


def test_cli_check_and_inspect_id_selector_and_hash_token(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Issue #159: CLI check/inspect validate ID selectors while keeping `<hash-token>` internal."""
    rc_inspect = cli_main(["inspect", "<id-selector>"])
    captured = capsys.readouterr()
    assert rc_inspect == EXIT_OK
    assert "<id-selector> (type)" in captured.out
    assert "syntax: <hash-token>" in captured.out

    for target, raw, expected in (
        ("<id-selector>", "#id", "#id"),
        ("<id-selector>", "#MyID", "#MyID"),
        ("<id-selector>", r"#\31 23", r"#\31 23"),
        ("<selector-list>", "#id.a", "#id.a"),
        ("<selector-list>", "#id .a", "#id .a"),
        ("<supports-selector-fn>", "selector(#id.a)", "selector(#id.a)"),
        (
            "<supports-condition>",
            "selector(#id.a) and (color: var(--x))",
            "selector(#id.a) and (color: var(--x))",
        ),
        (
            "<supports-condition>",
            "(color: var(--x)) and selector(#id .a)",
            "(color: var(--x)) and selector(#id .a)",
        ),
    ):
        rc = cli_main(["check", target, raw])
        captured = capsys.readouterr()
        assert rc == EXIT_OK
        assert captured.out.strip() == expected

    rc_bad = cli_main(["check", "<id-selector>", "#123"])
    captured = capsys.readouterr()
    assert rc_bad == EXIT_VALIDATION_ERROR
    assert "<id-selector>" in captured.err

    for argv in (["inspect", "<hash-token>"], ["check", "<hash-token>", "#id"]):
        rc_unknown = cli_main(argv)
        captured = capsys.readouterr()
        assert rc_unknown == EXIT_NOT_FOUND
        assert "unknown CSS target" in captured.err
