"""Unit tests for CSS tokenizer, token sequence formatting, and primitive serializers."""

import math

import pytest

from stixis import (
    Dimension,
    Pct,
    Px,
    StixisSyntaxError,
    StixisValidationError,
    StyleRule,
    Url,
    canonicalize,
    serialize_value,
)
from stixis.cli import (
    EXIT_OK,
    EXIT_VALIDATION_ERROR,
)
from stixis.cli import (
    main as cli_main,
)


def test_number_primitive_rejects_bool_and_non_finite() -> None:
    with pytest.raises(StixisValidationError):
        serialize_value("opacity", True)
    with pytest.raises(StixisValidationError):
        serialize_value("opacity", False)
    with pytest.raises(StixisValidationError):
        serialize_value("opacity", math.nan)
    with pytest.raises(StixisValidationError):
        serialize_value("opacity", math.inf)


def test_large_number_serialization_and_overflow_rejection(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from stixis._syntax.serialize import serialize_number

    assert serialize_number(1e20) == "100000000000000000000"
    assert serialize_number(1e22) == "10000000000000000000000"
    assert serialize_number(1e30) == "1" + "0" * 30
    assert serialize_number(-1e30) == "-1" + "0" * 30
    assert canonicalize("width", "1e30px") == "1" + "0" * 30 + "px"
    assert (
        str(StyleRule("a", {"width": Dimension(1e30, "px")}))
        == f"a {{\n  width: {'1' + '0' * 30}px;\n}}"
    )

    rc = cli_main(["check", "width", "1e22px"])
    captured = capsys.readouterr()
    assert rc == EXIT_OK
    assert captured.out.strip() == "10000000000000000000000px"

    with pytest.raises(StixisValidationError):
        canonicalize("width", "1e400px")
    with pytest.raises(StixisValidationError):
        canonicalize("width", "9" * 309 + "px")
    with pytest.raises(StixisValidationError):
        canonicalize("width", "-" + "9" * 309 + "px")
    with pytest.raises(StixisValidationError):
        canonicalize("<integer>", "1e400")
    with pytest.raises(StixisValidationError):
        canonicalize("<integer>", "9" * 309)
    rc_overflow = cli_main(["check", "width", "1e400px"])
    captured = capsys.readouterr()
    assert rc_overflow == EXIT_VALIDATION_ERROR

    with pytest.raises(StixisValidationError):
        serialize_value("<number>", 10**400)
    with pytest.raises(StixisValidationError):
        Px(10**400)
    with pytest.raises(StixisValidationError):
        serialize_value("width", Px(10**400))
    with pytest.raises(StixisValidationError):
        serialize_value("width", (10**400, "px"))
    with pytest.raises(StixisValidationError):
        Pct(10**400)
    with pytest.raises(StixisValidationError):
        serialize_value("<percentage>", Pct(10**400))
    with pytest.raises(StixisValidationError):
        serialize_value("<percentage>", (10**400, "%"))
    with pytest.raises(StixisValidationError):
        serialize_value("font-style", ("oblique", (10**400, "deg")))

    expected_digits = "1" + "0" * 400
    assert serialize_value("<integer>", 10**400) == expected_digits
    assert serialize_value("z-index", 10**400) == expected_digits
    assert serialize_value("<integer>", 9007199254740993) == "9007199254740993"


def test_format_token_sequence_preserves_space_after_hyphen_or_hash_delim() -> None:
    from stixis._syntax.tokenizer import tokenize_css

    out = canonicalize("width", "calc(1px - var(--x))")
    assert out == "calc(1px - var(--x))"
    assert [(t.kind, t.value) for t in tokenize_css(out) if t.kind != "whitespace"][:4] == [
        ("function", "calc"),
        ("dimension", "1"),
        ("delim", "-"),
        ("function", "var"),
    ]

    assert canonicalize("width", "calc(100% - min(10px, 5%))") == "calc(100% - min(10px, 5%))"
    assert canonicalize("--x", "a - b") == "a - b"
    assert canonicalize("--x", "# foo") == "# foo"


def test_format_token_sequence_escapes_unrestricted_hash_and_dimension_unit() -> None:
    from stixis._syntax.tokenizer import tokenize_css

    h = canonicalize("--x", r"#1\;color:red")
    assert h == r"#1\;color: red"
    assert [(t.kind, t.value, t.hash_type) for t in tokenize_css(h) if t.kind != "whitespace"] == [
        ("hash", "1;color", "unrestricted"),
        ("colon", ":", "unrestricted"),
        ("ident", "red", "unrestricted"),
    ]

    d = canonicalize("--x", r"1px\;color:red")
    assert d == r"1px\;color: red"
    assert [(t.kind, t.num, t.unit) for t in tokenize_css(d) if t.kind != "whitespace"] == [
        ("dimension", 1, "px;color"),
        ("colon", None, ""),
        ("ident", None, ""),
    ]

    css = str(StyleRule("a", {"width": r"var(--x, #1\})"}))
    assert css == "a {\n  width: var(--x, #1\\});\n}"


def test_url_modifiers_validated_as_ident_or_functional_notation() -> None:
    u_valid = Url("a.png", modifiers=("crossorigin", "integrity(sha256-abc)"))
    assert str(StyleRule("a", {"background-image": u_valid})) == (
        'a {\n  background-image: url("a.png" crossorigin integrity(sha256-abc));\n}'
    )

    for bad_mod in (
        "x);color:red;b:url(",
        "",
        "two idents",
        "10px",
        "fn(a) extra",
        "fn()",
        "unclosed(",
    ):
        with pytest.raises(StixisValidationError):
            Url("a.png", modifiers=(bad_mod,))


def test_dimension_unit_starting_with_exponent_is_escaped(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from stixis._syntax.tokenizer import tokenize_css

    for target in ("--x", "<dimension>"):
        for raw_css, expected_unit in (
            (r"1\65 3", "e3"),
            (r"1\45 3", "E3"),
            (r"1\65 -3", "e-3"),
            (r"1\45 -3", "E-3"),
        ):
            out = canonicalize(target, raw_css)
            toks = [t for t in tokenize_css(out) if t.kind != "whitespace"]
            assert len(toks) == 1
            assert toks[0].kind == "dimension"
            assert toks[0].num == 1
            assert toks[0].unit == expected_unit

    rc = cli_main(["check", "--", "--x", r"1\65 3"])
    captured = capsys.readouterr()
    assert rc == EXIT_OK
    cli_toks = [t for t in tokenize_css(captured.out.strip()) if t.kind != "whitespace"]
    assert len(cli_toks) == 1
    assert cli_toks[0].kind == "dimension"
    assert cli_toks[0].num == 1
    assert cli_toks[0].unit == "e3"


def test_tokenize_css_comment_after_star_cdo_cdc_and_escaped_eof() -> None:
    from stixis._syntax.tokenizer import tokenize_css

    def kinds(s: str) -> list[tuple[str, str]]:
        return [(t.kind, t.value) for t in tokenize_css(s)]

    assert canonicalize("width", "calc(2*/**/3px)") == "calc(6px)"
    assert canonicalize("width", "calc(2/**/*3px)") == "calc(6px)"
    with pytest.raises(StixisSyntaxError, match=r"Unexpected comment close `\*/`"):
        tokenize_css("2 */ 3")

    assert kinds("-->") == [("CDC", "-->")]
    assert kinds("<!--") == [("CDO", "<!--")]
    assert kinds("a\\") == [("ident", "a\ufffd")]
    assert canonicalize("--x", "<!-- -->") == "<!-- -->"
    with pytest.raises(StixisValidationError):
        canonicalize("content", "<!--")


def test_format_token_sequence_preserves_function_name_casing() -> None:
    """Issue #150: `format_token_sequence` and URL functional modifiers preserve author function casing."""
    from stixis._syntax.serialize import format_token_sequence
    from stixis._syntax.tokenizer import tokenize_css

    assert format_token_sequence(tokenize_css("--MyFunc(AbC)")) == "--MyFunc(AbC)"
    assert (
        format_token_sequence(tokenize_css("--Outer(--Inner(AbC), MyHelper(1px))"))
        == "--Outer(--Inner(AbC), MyHelper(1px))"
    )
    assert format_token_sequence(tokenize_css(r"\2d\2d MyFunc(AbC)")) == "--MyFunc(AbC)"
    assert format_token_sequence(tokenize_css(r"--foo\+Bar(AbC)")) == r"--foo\+Bar(AbC)"
    assert format_token_sequence(tokenize_css(r"\31 Func(x)")) == r"\31 Func(x)"
    assert (
        format_token_sequence(tokenize_css("s\u212aew(var(--angle))")) == "s\u212aew(var(--angle))"
    )

    u_mod = Url("a.png", modifiers=("--MyMod(AbC)", "Integrity(sha256-AbC)"))
    assert str(u_mod) == 'url("a.png" --MyMod(AbC) Integrity(sha256-AbC))'


def test_format_token_sequence_preserve_whitespace_mode_and_token_boundaries() -> None:
    """Issue #153: opt-in `preserve_whitespace=True` keeps meaningful selector whitespace and CSS Syntax 3 §9 boundaries."""
    from stixis._syntax.serialize import format_token_sequence
    from stixis._syntax.tokenizer import tokenize_css

    # Default mode remains unchanged for non-selector token streams.
    assert format_token_sequence(tokenize_css("a:hover")) == "a: hover"
    assert format_token_sequence(tokenize_css(".a")) == ". a"
    assert format_token_sequence(tokenize_css("calc(1px - var(--x))")) == "calc(1px - var(--x))"

    # Whitespace-preserving mode distinguishes compound selectors from descendant combinators.
    for raw, expected in (
        (".a", ".a"),
        (".a.b", ".a.b"),
        (".a .b", ".a .b"),
        ("a:hover", "a:hover"),
        ("a :hover", "a :hover"),
        ("a::before", "a::before"),
        ("a ::before", "a ::before"),
        ("a[href]", "a[href]"),
        ("a [href]", "a [href]"),
        ("#id.a", "#id.a"),
        ("#id .a", "#id .a"),
        ("a.b, .c > .d", "a.b, .c > .d"),
        (".a,.b", ".a, .b"),
        ("( .a , .b )", "(.a, .b)"),
        ("2n+1", "2n+1"),
        ("2n -0", "2n -0"),
        ("2.0n+1", "2.0n+1"),
        ("n+1.0", "n+1.0"),
        ("n+1", "n+1"),
        ("-n+3", "-n+3"),
        ("2n + 1 of .a .b", "2n + 1 of .a .b"),
        ("--MyFunc(.a.b, .c .d)", "--MyFunc(.a.b, .c .d)"),
    ):
        assert format_token_sequence(tokenize_css(raw), preserve_whitespace=True) == expected
        assert (
            format_token_sequence(
                tokenize_css(raw, preserve_whitespace=True), preserve_whitespace=True
            )
            == expected
        )

    # CSS Syntax 3 §9 token-boundary hazards separate with `/**/` without adding whitespace.
    for raw, expected in (
        ("a/**/b", "a/**/b"),
        ("a/**/(b)", "a/**/(b)"),
        ("-/**/var(--x)", "-/**/var(--x)"),
        ("#/**/foo", "#/**/foo"),
        ("1/**/px", "1/**/px"),
        ("--/**/>", "--/**/>"),
        ("/**//**///**/*", "//**/*"),
        ("*/**//", "*/**//"),
    ):
        rendered = format_token_sequence(tokenize_css(raw), preserve_whitespace=True)
        assert rendered == expected
        out_toks = tokenize_css(rendered)
        assert [t.kind for t in out_toks] == [t.kind for t in tokenize_css(raw)]
        assert not any(t.ws_before for t in out_toks)

    # Hash tokens keep their `id` vs `unrestricted` flag and selector whitespace across re-tokenization.
    for raw, expected, expected_tokens in (
        ("#MyID", "#MyID", [("hash", "MyID", "id", False)]),
        (r"#\31 23", r"#\31 23", [("hash", "123", "id", False)]),
        (
            r"#\31 .a",
            r"#\31 .a",
            [
                ("hash", "1", "id", False),
                ("delim", ".", "unrestricted", False),
                ("ident", "a", "unrestricted", False),
            ],
        ),
        (
            r"#\31  .a",
            r"#\31  .a",
            [
                ("hash", "1", "id", False),
                ("delim", ".", "unrestricted", True),
                ("ident", "a", "unrestricted", False),
            ],
        ),
        ("#123", "#123", [("hash", "123", "unrestricted", False)]),
    ):
        rendered = format_token_sequence(tokenize_css(raw), preserve_whitespace=True)
        assert rendered == expected
        assert [
            (t.kind, t.value, t.hash_type, t.ws_before)
            for t in tokenize_css(rendered)
            if t.kind != "whitespace"
        ] == expected_tokens
