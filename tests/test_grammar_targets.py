"""Unit tests for CSS grammar target resolution, descriptor context, and BCD engine support thresholds."""

import json
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from stixis import (
    AtRule,
    Deg,
    FontFace,
    Keyword,
    SerializationOptions,
    StixisValidationError,
    StyleRule,
    Url,
    canonicalize,
    dumps,
    serialize_value,
)
from stixis.cli import (
    EXIT_NOT_FOUND,
    EXIT_OK,
    EXIT_VALIDATION_ERROR,
)
from stixis.cli import (
    main as cli_main,
)


def test_type_targets_reject_css_wide_keywords(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for type_target in ("<length>", "<color>", "<number>", "<custom-ident>", "length"):
        for kw in ("inherit", "initial", "unset", "revert", "revert-layer", "revert-rule"):
            with pytest.raises(StixisValidationError):
                canonicalize(type_target, kw)
            with pytest.raises(StixisValidationError):
                serialize_value(type_target, kw)
            with pytest.raises(StixisValidationError):
                serialize_value(type_target, Keyword(kw))

    with pytest.raises(StixisValidationError):
        canonicalize("<font-src>", "inherit")
    with pytest.raises(StixisValidationError):
        serialize_value("<font-src>", Keyword("inherit"))

    for prop in ("width", "color", "--custom"):
        for kw in ("inherit", "initial", "unset", "revert", "revert-layer", "revert-rule"):
            assert canonicalize(prop, kw) == kw
            assert serialize_value(prop, kw) == kw
            assert serialize_value(prop, Keyword(kw)) == kw

    rc_bad = cli_main(["check", "<length>", "inherit"])
    captured = capsys.readouterr()
    assert rc_bad == EXIT_VALIDATION_ERROR

    rc_good = cli_main(["check", "width", "inherit"])
    captured = capsys.readouterr()
    assert rc_good == EXIT_OK
    assert captured.out.strip() == "inherit"


def test_shared_type_target_resolution_between_library_and_cli(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from stixis._grammar.targets import resolve_target_syntax

    for type_target, raw_val, expected in (
        ("<custom-ident>", "foo", "foo"),
        ("custom-ident", "foo", "foo"),
        ("<dashed-ident>", r"\--my-var", "--my-var"),
        ("<integer>", "42", "42"),
        ("integer", "42", "42"),
        ("<signless-integer>", "42", "42"),
        ("<signed-integer>", "+42", "42"),
        ("<number>", "3.5", "3.5"),
        ("<percentage>", "50%", "50%"),
        ("<dimension>", "10px", "10px"),
        ("<zero>", "0", "0"),
        ("<string>", '"hello"', '"hello"'),
        ("<hex-color>", "#ff00aa", "#ff00aa"),
        ("<urange>", "u+3040-309f", "U+3040-309F"),
        ("<declaration-value>", "1px solid red", "1px solid red"),
        ("<any-value>", "<!-- foo -->", "<!-- foo -->"),
        ("<rotateX()>", "rotateX(30deg)", "rotatex(30deg)"),
        ("<rotatex()>", "rotateX(30deg)", "rotatex(30deg)"),
        ("image-1D", "stripes(red, blue)", "stripes(red, blue)"),
    ):
        assert canonicalize(type_target, raw_val) == expected
        rc_check = cli_main(["check", type_target, raw_val])
        captured = capsys.readouterr()
        assert rc_check == EXIT_OK
        assert captured.out.strip() == expected

        rc_inspect = cli_main(["inspect", type_target])
        captured = capsys.readouterr()
        assert rc_inspect == EXIT_OK
        assert "(type)" in captured.out

    assert serialize_value("<signless-integer>", 0) == "0"
    with pytest.raises(StixisValidationError):
        serialize_value("<signless-integer>", -1)
    assert serialize_value("<hex-color>", "#00ff00") == "#00ff00"

    for unknown_target in (
        "<not-a-type>",
        "<lenght>",
        "<colon-token>",
        "<declaration-list>",
        "<length> | <percentage>",
        "<length [0,∞]>",
    ):
        with pytest.raises(StixisValidationError, match="Unknown CSS target"):
            resolve_target_syntax(unknown_target)
        with pytest.raises(StixisValidationError, match="Unknown CSS target"):
            canonicalize(unknown_target, "10px")
        with pytest.raises(StixisValidationError, match="Unknown CSS target"):
            serialize_value(unknown_target, "10px")

        rc_check_bad = cli_main(["check", unknown_target, "10px"])
        captured = capsys.readouterr()
        assert rc_check_bad == EXIT_NOT_FOUND
        assert "unknown CSS target" in captured.err

        rc_inspect_bad = cli_main(["inspect", unknown_target])
        captured = capsys.readouterr()
        assert rc_inspect_bad == EXIT_NOT_FOUND
        assert "unknown CSS target" in captured.err


def test_security_and_descriptor_resolution_regressions(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(StixisValidationError):
        StyleRule("body", {"--x: red; color": "blue"})
    with pytest.raises(StixisValidationError):
        StyleRule("body", {"--": "blue"})
    escaped_custom = StyleRule(
        "body", {r"--foo\+bar": "blue", r"\2d\2d MyVar": "red", r"\43 olor": "green"}
    )
    assert r"--foo\+bar: blue;" in str(escaped_custom)
    assert "--MyVar: red;" in str(escaped_custom)
    assert "color: green;" in str(escaped_custom)

    with pytest.raises(StixisValidationError):
        AtRule("media/*", "screen")
    with pytest.raises(StixisValidationError):
        AtRule("@123invalid", "screen")
    custom_at = AtRule("--custom", "screen")
    assert str(custom_at) == "@--custom screen {}"

    nested = AtRule(
        "@media", "screen", rules=[FontFace(font_family="Inter", src=Url("inter.woff2"))]
    )
    single_quote_opts = SerializationOptions(quote_char="'")
    single_quote_out = dumps(nested, options=single_quote_opts)
    assert "font-family: 'Inter';" in single_quote_out
    assert "src: url('inter.woff2');" in single_quote_out

    nested_style = StyleRule(
        ".card",
        {"font_family": "Inter"},
        rules=[StyleRule("&:hover", {"font_family": "Noto Sans JP"})],
    )
    assert "font-family: 'Noto Sans JP';" in dumps(nested_style, options=single_quote_opts)

    assert (
        serialize_value("@font-face/font-style", ("oblique", Deg(-10), Deg(20)))
        == "oblique -10deg 20deg"
    )
    assert canonicalize("@font-face/font-weight", "100 900") == "100 900"
    with pytest.raises(StixisValidationError):
        serialize_value("@font-face/font-family", ["Inter", "Roboto"])

    rc = cli_main(["check", "@font-face/font-weight", "100 900"])
    captured = capsys.readouterr()
    assert rc == EXIT_OK
    assert captured.out.strip() == "100 900"

    rc_empty = cli_main(["check", "", "red"])
    captured = capsys.readouterr()
    assert rc_empty == EXIT_NOT_FOUND
    assert len(captured.err.strip().splitlines()) == 1

    rc_bad_desc = cli_main(["inspect", "bad;name", "--at-rule", "@font-face"])
    captured = capsys.readouterr()
    assert rc_bad_desc == EXIT_NOT_FOUND
    assert len(captured.err.strip().splitlines()) == 1


def test_engine_support_threshold_toggle_and_extra_properties(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(StixisValidationError, match="min_engines=2"):
        StyleRule("p", {"hanging_punctuation": "first"})
    with pytest.raises(StixisValidationError, match="min_engines=2"):
        canonicalize("hanging-punctuation", "first")

    rule_1eng = StyleRule(
        "p",
        {"hanging_punctuation": "first"},
        options=SerializationOptions(quote_char="'", min_engines=1),
    )
    assert "hanging-punctuation: first;" in str(rule_1eng)
    assert (
        canonicalize(
            "hanging-punctuation",
            "first",
            options=SerializationOptions(min_engines=1),
        )
        == "first"
    )

    opts_pinpoint = SerializationOptions(
        min_engines=2,
        extra_properties=frozenset({"hanging-punctuation"}),
    )
    assert serialize_value("hanging-punctuation", "first", options=opts_pinpoint) == "first"
    with pytest.raises(StixisValidationError, match="min_engines=2"):
        serialize_value("block-step-size", "none", options=opts_pinpoint)

    rc_default = cli_main(["check", "hanging-punctuation", "first"])
    captured = capsys.readouterr()
    assert rc_default == EXIT_VALIDATION_ERROR
    assert "min_engines=2" in captured.err

    rc_one = cli_main(["check", "hanging-punctuation", "first", "--min-engines", "1"])
    captured = capsys.readouterr()
    assert rc_one == EXIT_OK
    assert captured.out.strip() == "first"


def test_bcd_shipping_unprefixed_filter_and_support_promotion(tmp_path: Path) -> None:
    import tomllib

    repo_root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(repo_root / "codegen"))
    import check_upstream
    import gen_specs
    import gen_wpt_tests

    assert gen_specs._is_shipping_unprefixed_statement({"version_added": "120"})
    assert not gen_specs._is_shipping_unprefixed_statement({"version_added": "preview"})
    assert not gen_specs._is_shipping_unprefixed_statement(
        {"version_added": "1", "version_removed": "50"}
    )
    assert not gen_specs._is_shipping_unprefixed_statement(
        {"version_added": "1", "prefix": "-webkit-"}
    )
    assert not gen_specs._is_shipping_unprefixed_statement(
        {"version_added": "1", "alternative_name": "old-name"}
    )
    assert not gen_specs._is_shipping_unprefixed_statement(
        {"version_added": "1", "flags": [{"name": "flag"}]}
    )

    rendered_1 = gen_wpt_tests._render_property_test_file(
        "Docstring.",
        [("hanging-punctuation", "first", "first")],
        [],
        "custom_1eng",
        min_engines=1,
    )
    assert "SerializationOptions.cssom(min_engines=1)" in rendered_1

    bcd_css = tmp_path / "bcd_css"
    (bcd_css / "properties").mkdir(parents=True)
    (bcd_css / "properties" / "hanging-punctuation.json").write_text(
        json.dumps(
            {
                "css": {
                    "properties": {
                        "hanging-punctuation": {
                            "__compat": {
                                "support": {
                                    "chrome": {"version_added": "140"},
                                    "firefox": {"version_added": False},
                                    "safari": {"version_added": "10"},
                                }
                            }
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    patches = tomllib.loads(
        (repo_root / "codegen" / "spec_patches.toml").read_text(encoding="utf-8")
    )
    webref_dir = gen_specs.resolve_default_webref_dir(patches, explicit_patches=False)
    if not webref_dir.is_dir():
        pytest.skip(f"Local @webref/css directory not available: {webref_dir}")

    report = check_upstream.analyze_upstream(
        webref_dir,
        gen_wpt_tests.DEFAULT_WPT_CSS_DIR,
        repo_root / "codegen" / "spec_patches.toml",
        repo_root / "codegen" / "upstream.json",
        min_engines=2,
        bcd_dir=bcd_css,
    )
    assert report.has_changes
    assert any("`hanging-punctuation`: 1 -> 2 engines" in s for s in report.support_changes)
    assert report.wpt_files_changed
    assert (
        0 < report.wpt_counts_new.css_properties_cases < report.wpt_counts_old.css_properties_cases
    )
    assert (
        report.wpt_counts_new.css_properties_skipped_disabled
        > report.wpt_counts_old.css_properties_skipped_disabled
    )

    fonts_suite_3 = gen_wpt_tests.extract_css_fonts_property_suite(
        gen_wpt_tests.DEFAULT_WPT_CSS_DIR, min_engines=3
    )
    assert all(prop != "font-language-override" for prop, _, _ in fonts_suite_3.valid)


def test_is_property_enabled_defaults_missing_engine_count_to_zero_and_docs_describe_bcd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from stixis._generated import specs as specs_mod
    from stixis._grammar.targets import is_property_enabled

    monkeypatch.setattr(specs_mod, "PROPERTY_ENGINE_COUNTS", frozendict())
    assert not is_property_enabled("width", SerializationOptions(min_engines=1))
    with pytest.raises(StixisValidationError, match=r"0 engine\(s\)"):
        canonicalize("width", "10px", options=SerializationOptions(min_engines=1))

    repo_root = Path(__file__).resolve().parent.parent
    readme_text = (repo_root / "README.md").read_text(encoding="utf-8")
    skill_text = (repo_root / "skills" / "stixis" / "SKILL.md").read_text(encoding="utf-8")
    assert "browser-compat-data" in readme_text
    assert "min_engines" in readme_text
    assert "partial_implementation" in skill_text
    assert "min_engines" in skill_text


def test_swapping_specs_property_engine_counts_updates_runtime_and_cli(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from stixis._generated import specs as specs_mod
    from stixis._grammar.targets import is_property_enabled

    opts = SerializationOptions(min_engines=2)
    assert is_property_enabled("width", opts)
    assert not is_property_enabled("block-step-size", opts)

    swapped = frozendict(
        {
            **specs_mod.PROPERTY_ENGINE_COUNTS,
            "width": 0,
            "block-step-size": 3,
        }
    )
    monkeypatch.setattr(specs_mod, "PROPERTY_ENGINE_COUNTS", swapped)

    assert not is_property_enabled("width", opts)
    with pytest.raises(StixisValidationError, match=r"0 engine\(s\)"):
        canonicalize("width", "10px", options=opts)
    with pytest.raises(StixisValidationError, match=r"0 engine\(s\)"):
        StyleRule("div", {"width": "10px"}, options=opts)

    assert is_property_enabled("block-step-size", opts)
    assert canonicalize("block-step-size", "10px", options=opts) == "10px"
    assert "block-step-size: 10px;" in str(
        StyleRule("div", {"block_step_size": "10px"}, options=opts)
    )

    rc_width = cli_main(["inspect", "width", "--json"])
    width_info = json.loads(capsys.readouterr().out)
    assert rc_width == EXIT_OK
    assert width_info["engines"] == 0
    assert width_info["enabled_by_default"] is False

    rc_block = cli_main(["inspect", "block-step-size", "--json"])
    block_info = json.loads(capsys.readouterr().out)
    assert rc_block == EXIT_OK
    assert block_info["engines"] == 3
    assert block_info["enabled_by_default"] is True


def test_tokenize_vds_preserves_nested_parameterized_nonterminals() -> None:
    """Issue #97: `_tokenize_vds` and `_parse_nonterminal_token` must preserve nested `<...>` and `[...]`."""
    from stixis._grammar.vds import (
        ExclusiveOrNode,
        KeywordNode,
        RefNode,
        _tokenize_vds,
        compile_value_syntax,
    )

    toks = _tokenize_vds("<boolean-expr[ <if-test> ]> | else")
    assert toks == [
        ("NONTERM", "<boolean-expr[ <if-test> ]>"),
        ("|", "|"),
        ("KEYWORD", "else"),
    ]
    assert _tokenize_vds("<[-token> | <]-token>") == [
        ("NONTERM", "<[-token>"),
        ("|", "|"),
        ("NONTERM", "<]-token>"),
    ]
    node = compile_value_syntax("<boolean-expr[ <if-test> ]> | else")
    assert node == ExclusiveOrNode((RefNode("<boolean-expr>"), KeywordNode("else")))
    assert canonicalize("<if-condition>", "else") == "else"


def test_singular_urange_and_baseline_grammar_patches() -> None:
    """Issue #100: singular `<urange>`, non-zero position `<urange>` matching, and 4 baseline grammar patches."""
    from stixis._grammar.matcher import evaluate_canonicalize
    from stixis._grammar.vds import compile_value_syntax

    assert canonicalize("<urange>", "u+0041") == "U+41"
    assert canonicalize("<unicode-range-token>", "u+3040-309f") == "U+3040-309F"
    assert serialize_value("<urange>", 0x41) == "U+41"
    assert serialize_value("<urange>", (0x3040, 0x309F)) == "U+3040-309F"
    assert canonicalize("@font-face/unicode-range", "U+0041, U+0042") == "U+41, U+42"
    assert canonicalize("<urange>", "u/**/+0/**/-1") == "U+0-1"
    for bad_singular in (
        "U+0041, U+0042",
        "U+0041,U+0042",
        "U+00/**/41",
        r"U+\61",
        r"\75+41",
        r"u+0\61",
        r"u+4\31",
        r"u+0041-\62",
    ):
        with pytest.raises(StixisValidationError):
            canonicalize("<urange>", bad_singular)
        with pytest.raises(StixisValidationError):
            canonicalize("<unicode-range-token>", bad_singular)
    for escaped_urange in (r"U+\61", r"\75+41", r"u+0\61", r"u+4\31", r"u+0041-\62"):
        with pytest.raises(StixisValidationError):
            canonicalize("unicode-range", escaped_urange, at_rule="@font-face")
    for bad_py_singular in ("U+0041, U+0042", [0x41, 0x42], {0x41, 0x42}, True):
        with pytest.raises(StixisValidationError):
            serialize_value("<urange>", bad_py_singular)

    seq_syn = "range <urange> <integer>"
    seq_node = compile_value_syntax(seq_syn)
    assert (
        evaluate_canonicalize(
            "<test-urange-seq>",
            seq_syn,
            seq_node,
            "range u+0041-005a 2",
        )
        == "range U+41-5A 2"
    )
    for bad_seq in ("range U+41, U+42 2", "range U+00/**/41 2", "range u +41 2"):
        with pytest.raises(StixisValidationError):
            evaluate_canonicalize(
                "<test-urange-seq>",
                seq_syn,
                seq_node,
                bad_seq,
            )

    fn_syn = "fn( <urange> , <urange> )"
    fn_node = compile_value_syntax(fn_syn)
    assert (
        evaluate_canonicalize(
            "<test-urange-fn>",
            fn_syn,
            fn_node,
            "fn(u/**/+/**/a/**/?, u+3040-309f)",
        )
        == "fn(U+A0-AF, U+3040-309F)"
    )

    assert canonicalize("box-shadow", "none") == "none"
    assert canonicalize("box-shadow", "0 2px 4px black") == "black 0px 2px 4px"
    with pytest.raises(StixisValidationError):
        canonicalize("box-shadow", "none, 0 2px 4px black")

    assert canonicalize("<position>", "left 10px top 20px") == "left 10px top 20px"
    for bad_pos in ("left 10px center", "block-start 10px inline-end 20px"):
        with pytest.raises(StixisValidationError):
            canonicalize("<position>", bad_pos)
    assert canonicalize("<bg-position>", "left 10px center") == "left 10px center"
    assert canonicalize("background-position", "left 10px center") == "left 10px center"

    assert canonicalize("white-space", "nowrap") == "nowrap"
    assert canonicalize("white-space", "preserve nowrap") == "preserve nowrap"
    for unshipped_ws in ("none", "discard-before", "discard", "preserve-spaces"):
        with pytest.raises(StixisValidationError):
            canonicalize("white-space", unshipped_ws)

    assert canonicalize("vertical-align", "middle") == "middle"
    assert canonicalize("vertical-align", "10px") == "10px"
    for unshipped_va in ("first sub", "alphabetic", "center"):
        with pytest.raises(StixisValidationError):
            canonicalize("vertical-align", unshipped_va)


def test_ascii_case_insensitive_keyword_matching_rejects_unicode_lookalikes() -> None:
    """Issue #149: predefined CSS keywords, functions, units, and targets match ASCII case-insensitively only."""
    # Valid ASCII case variations continue to match and canonicalize.
    assert canonicalize("display", "blocK") == "block"
    assert canonicalize("display", "BLOCK") == "block"
    assert canonicalize("display", "Inline-Block") == "inline-block"
    assert canonicalize("display", "INHERIT") == "inherit"
    assert canonicalize("color", "OKLab(0.5 0.1 0.1)") == "oklab(0.5 0.1 0.1)"
    assert canonicalize("transform", "sKew(10deg)") == "skew(10deg)"
    assert canonicalize("font-family", "generic(KAI)") == "generic(kai)"
    assert canonicalize("font-family", "GENERIC(Khmer-Mul)") == "generic(khmer-mul)"
    assert canonicalize("animation", "bacKwards") == "backwards"
    assert canonicalize("bacKground-color", "RED") == "red"
    assert canonicalize("<KEYFRAMES-name>", "MyFade") == "MyFade"

    opts_all = SerializationOptions(min_engines=0)
    assert canonicalize("voice-pitch", "10KHz", options=opts_all) == "10kHz"
    assert canonicalize("voice-pitch", "calc(10KHz + 1kHz)", options=opts_all) == "calc(11kHz)"

    # Unicode case-folding lookalikes (U+212A KELVIN SIGN 'K', U+0130 'İ') are rejected.
    for bad_display in ("bloc\u212a", "BLOC\u212a", "\u0130nline", "\u0130nherit"):
        with pytest.raises(StixisValidationError):
            canonicalize("display", bad_display)

    for target, bad_val in (
        ("color", "o\u212alab(0.5 0.1 0.1)"),
        ("transform", "s\u212aew(10deg)"),
        ("font-family", "generic(\u212aai)"),
        ("font-family", "generic(\u212ahmer-mul)"),
        ("<generic-family>", "generic(\u212aai)"),
        ("<generic-family>", "generic(\u212ahmer-mul)"),
        ("animation-fill-mode", "bac\u212awards"),
    ):
        with pytest.raises(StixisValidationError):
            canonicalize(target, bad_val)

    for bad_freq in ("10\u212aHz", "calc(10\u212aHz + 1kHz)"):
        with pytest.raises(StixisValidationError):
            canonicalize("voice-pitch", bad_freq, options=opts_all)

    with pytest.raises(StixisValidationError, match="Unknown CSS target"):
        canonicalize("bac\u212aground-color", "red")
    with pytest.raises(StixisValidationError, match="Unknown CSS target"):
        canonicalize("<\u212aeyframes-name>", "fade")

    # Author-defined identifiers remain intact and are not excluded by Unicode lookalikes.
    assert canonicalize("animation", "bac\u212awards") == "bac\u212awards"
    assert canonicalize("<custom-ident>", "BlocK") == "BlocK"
    assert canonicalize("<custom-ident>", "bloc\u212a") == "bloc\u212a"
    assert canonicalize("--MyProp", "bloc\u212a") == "bloc\u212a"


def test_wildcard_function_token_preserves_casing_while_named_functions_canonicalize() -> None:
    """Issue #150: generic `<function-token>` and value-token targets preserve function casing."""
    assert canonicalize("<declaration-value>", "--MyFunc(AbC)") == "--MyFunc(AbC)"
    assert canonicalize("<any-value>", "--Outer(--Inner(AbC))") == "--Outer(--Inner(AbC))"
    assert canonicalize("<url-modifier>", "--MyMod(AbC)") == "--MyMod(AbC)"
    assert canonicalize("<url()>", 'url("a.png" --MyMod(AbC))') == 'url("a.png" --MyMod(AbC))'
    assert canonicalize("<general-enclosed>", "--MyFunc(AbC)") == "--MyFunc(AbC)"
    assert canonicalize("<color>", "OKLAB(0.5 0.1 0.1)") == "oklab(0.5 0.1 0.1)"


def test_selector_targets_preserve_meaningful_whitespace_without_forbidden_spaces() -> None:
    """Issue #153: selector targets omit forbidden spaces while preserving descendant combinators and token boundaries."""
    # Five reported reproductions from issue #153.
    for target, value in (
        ("<pseudo-class-selector>", ":hover"),
        ("<pseudo-class-selector>", ":is(.a)"),
        ("<pseudo-element-selector>", "::before"),
        ("<class-selector>", ".a"),
        ("<selector-list>", "a:hover"),
    ):
        assert canonicalize(target, value) == value

    # Compound selectors vs descendant combinators across selector productions.
    for target, raw, expected in (
        ("<selector-list>", ".a.b", ".a.b"),
        ("<selector-list>", ".a .b", ".a .b"),
        ("<selector-list>", "a.b", "a.b"),
        ("<selector-list>", "a .b", "a .b"),
        ("<selector-list>", "a .card", "a .card"),
        ("<selector-list>", "a  .card", "a .card"),
        ("<selector-list>", "a :hover", "a :hover"),
        ("<selector-list>", "a::before", "a::before"),
        ("<selector-list>", "a ::before", "a ::before"),
        ("<selector-list>", "a::before:hover:focus", "a::before:hover:focus"),
        ("<selector-list>", "div.a.b:hover::after", "div.a.b:hover::after"),
        ("<selector-list>", "a[href]", "a[href]"),
        ("<selector-list>", "a [href]", "a [href]"),
        ("<selector-list>", "[a][b]", "[a][b]"),
        ("<selector-list>", "[a] [b]", "[a] [b]"),
        ("<selector-list>", ":is(.a).b", ":is(.a).b"),
        ("<selector-list>", ":is(.a) .b", ":is(.a) .b"),
        ("<selector-list>", "a > b", "a > b"),
        ("<selector-list>", "a>b", "a>b"),
        ("<selector-list>", "a + b", "a + b"),
        ("<selector-list>", "a ~ b", "a ~ b"),
        ("<selector-list>", "a || b", "a || b"),
        ("<selector-list>", '[href^="https" i]', '[href^="https" i]'),
        ("<selector-list>", "[ href = 'https' i ]", '[href = "https" i]'),
        ("<selector-list>", "svg|a", "svg|a"),
        ("<selector-list>", "*|*", "*|*"),
        ("<selector-list>", "|a", "|a"),
        ("<selector-list>", "a,b", "a, b"),
        ("<selector-list>", "a/**/.b", "a.b"),
        ("<selector-list>", "a /* */.b", "a .b"),
        ("<selector-list>", "a/**/b", "a/**/b"),
        ("<selector-list>", ":is(.a/**/div, .ok)", ":is(.a/**/div, .ok)"),
        ("<compound-selector>", ".a.b", ".a.b"),
        ("<compound-selector>", "a.b:hover", "a.b:hover"),
        ("<compound-selector-list>", ".a.b, .c.d", ".a.b, .c.d"),
        ("<pseudo-compound-selector>", "::before:hover", "::before:hover"),
        ("<complex-real-selector>", ".a.b .c.d", ".a.b .c.d"),
        ("<relative-selector>", "> .a.b", "> .a.b"),
        ("<relative-selector>", "> .a .b", "> .a .b"),
        ("<attribute-selector>", '[data-x*="foo" i]', '[data-x*="foo" i]'),
        ("<legacy-pseudo-element-selector>", ":before", ":before"),
        ("<legacy-pseudo-element-selector>", ":BEFORE", ":before"),
        ("<pseudo-class-selector>", ":is(.a.b)", ":is(.a.b)"),
        ("<pseudo-class-selector>", ":is(.a .b)", ":is(.a .b)"),
        ("<pseudo-class-selector>", ":is(a:hover, .b > .c)", ":is(a:hover, .b > .c)"),
        ("<pseudo-class-selector>", ":is(a :hover)", ":is(a :hover)"),
        ("<pseudo-class-selector>", ":is( .a , .b )", ":is(.a, .b)"),
        ("<pseudo-class-selector>", ":is(.a,.b)", ":is(.a, .b)"),
        ("<pseudo-class-selector>", ":is(#id.a)", ":is(#id.a)"),
        ("<pseudo-class-selector>", ":is(#id .a)", ":is(#id .a)"),
        ("<pseudo-class-selector>", ":not(:first-child)", ":not(:first-child)"),
        ("<pseudo-class-selector>", ":has(> .card + .item)", ":has(> .card + .item)"),
        ("<pseudo-class-selector>", ":nth-child(2n+1)", ":nth-child(2n+1)"),
        ("<pseudo-class-selector>", ":nth-child(2n -0)", ":nth-child(2n -0)"),
        ("<pseudo-class-selector>", ":nth-child(2n-1)", ":nth-child(2n-1)"),
        ("<pseudo-class-selector>", ":nth-child(-n+3)", ":nth-child(-n+3)"),
        ("<pseudo-class-selector>", ":is(:nth-child(2.0n+1), .ok)", ":is(:nth-child(2.0n+1), .ok)"),
        ("<pseudo-class-selector>", ":is(:nth-child(n+1.0), .ok)", ":is(:nth-child(n+1.0), .ok)"),
        ("<pseudo-class-selector>", ":nth-child(2n + 1 of .a.b)", ":nth-child(2n + 1 of .a.b)"),
        ("<pseudo-class-selector>", ":nth-child(2n + 1 of .a .b)", ":nth-child(2n + 1 of .a .b)"),
        ("<pseudo-class-selector>", ":IS(.a.b)", ":IS(.a.b)"),
        ("<pseudo-class-selector>", ":is(--MyFunc(AbC))", ":is(--MyFunc(AbC))"),
        ("<pseudo-class-selector>", ":is(a/**/b)", ":is(a/**/b)"),
        ("<pseudo-class-selector>", ":is(.a/**/div, .ok)", ":is(.a/**/div, .ok)"),
        ("<pseudo-class-selector>", ":is(-/**/var(--x))", ":is(-/**/var(--x))"),
        ("<pseudo-element-selector>", "::part(foo bar)", "::part(foo bar)"),
        ("<pseudo-element-selector>", "::slotted(.a.b)", "::slotted(.a.b)"),
        ("<pseudo-element-selector>", "::slotted(.a .b)", "::slotted(.a .b)"),
        ("<supports-selector-fn>", "selector(a:hover)", "selector(a:hover)"),
        ("<supports-selector-fn>", "selector(.a.b)", "selector(.a.b)"),
        ("<supports-selector-fn>", "selector(.a .b)", "selector(.a .b)"),
        (
            "<supports-condition>",
            "selector(.a.b) or selector(.a .b)",
            "selector(.a.b) or selector(.a .b)",
        ),
        ("<page-selector>", "named:first", "named:first"),
        ("<page-selector-list>", "named:first, :left", "named:first, :left"),
        ("<pseudo-page>", ":first", ":first"),
        ("<pt-class-selector>", ".a.b", ".a.b"),
        ("<pt-name-and-class-selector>", "hero.a.b", "hero.a.b"),
    ):
        assert canonicalize(target, raw) == expected

    # #149 ASCII keyword enforcement still applies to keyword-based selector productions.
    with pytest.raises(StixisValidationError):
        canonicalize("<legacy-pseudo-element-selector>", ":before\u212a")
    with pytest.raises(StixisValidationError):
        canonicalize("<pseudo-page>", ":blan\u212a")

    # Non-selector spacing rules remain unaffected.
    assert canonicalize("<mf-plain>", "min-width:48rem") == "min-width: 48rem"
    assert canonicalize("--x", r"#1\;color:red") == r"#1\;color: red"
    assert canonicalize("width", "calc(1px - var(--x))") == "calc(1px - var(--x))"


def _count_match_node_calls[T](
    monkeypatch: pytest.MonkeyPatch,
    fn: Callable[[], T],
) -> tuple[T, int]:
    from stixis._grammar.matcher import _TokenMatcher
    from stixis._grammar.vds import ValueNode

    calls = 0
    orig_match_node = _TokenMatcher.match_node

    def _counting_match_node(
        self: _TokenMatcher,
        node: ValueNode,
        pos: int,
        min_override: float | None = None,
        max_override: float | None = None,
    ) -> list[tuple[int, str]]:
        nonlocal calls
        calls += 1
        return orig_match_node(self, node, pos, min_override, max_override)

    monkeypatch.setattr(_TokenMatcher, "match_node", _counting_match_node)
    try:
        return fn(), calls
    finally:
        monkeypatch.setattr(_TokenMatcher, "match_node", orig_match_node)


def test_repeated_selector_units_avoid_exponential_backtracking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #156: repeated compound and descendant selectors scale polynomially without changing output."""
    compound_calls: dict[int, int] = {}
    for n in (10, 20, 30, 40):
        sel = ".a" * n
        out, calls = _count_match_node_calls(
            monkeypatch, lambda s=sel: canonicalize("<selector-list>", s)
        )
        assert out == sel
        compound_calls[n] = calls

    assert compound_calls[40] < 25_000
    assert compound_calls[40] / compound_calls[20] < 5.0

    # Descendant selectors preserve spaces and scale identically.
    descendant_40 = " ".join([".a"] * 40)
    out_desc, calls_desc = _count_match_node_calls(
        monkeypatch, lambda: canonicalize("<selector-list>", descendant_40)
    )
    assert out_desc == descendant_40
    assert calls_desc < 25_000

    # Mixed compound + descendant, comment-only boundaries, and repeated pseudo selectors.
    mixed = " ".join([".a.b"] * 15)
    assert canonicalize("<selector-list>", mixed) == mixed
    comment_boundary = ".a" * 20 + "/**/div"
    assert canonicalize("<selector-list>", comment_boundary) == comment_boundary
    for repeated in (":hover" * 30, "::before" * 30, "::before" + ":hover" * 30):
        out_rep, calls_rep = _count_match_node_calls(
            monkeypatch, lambda s=repeated: canonicalize("<selector-list>", s)
        )
        assert out_rep == repeated
        assert calls_rep < 25_000

    # Invalid trailing tokens still reject within the same bounded call budget.
    def _reject_invalid() -> None:
        with pytest.raises(StixisValidationError):
            canonicalize("<selector-list>", ".a" * 30 + " 123")

    _, calls_invalid = _count_match_node_calls(monkeypatch, _reject_invalid)
    assert calls_invalid < 25_000


def test_bounded_multipliers_preserve_counts_and_avoid_exponential_partitions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #156: bounded `{min,max}` and lower-bounded `{min,}` multipliers keep exact count semantics."""
    from stixis._grammar.matcher import _TokenMatcher
    from stixis._grammar.vds import KeywordNode, MultiplierNode, ValueNode
    from stixis._syntax.tokenizer import tokenize_css
    from stixis.options import DEFAULT_OPTIONS

    def _match(node: ValueNode, css: str) -> str | None:
        matcher = _TokenMatcher(tokenize_css(css), DEFAULT_OPTIONS)
        return matcher.match_root(node, allow_css_wide=False)

    a_plus = MultiplierNode(KeywordNode("a"), 1, None)

    # [ a+ ]{2,4}: lower bound 2 enforced, ambiguous partitions deduplicated.
    m_2_4 = MultiplierNode(a_plus, 2, 4)
    assert _match(m_2_4, "a") is None
    assert _match(m_2_4, "a a") == "a a"
    assert _match(m_2_4, "a a a") == "a a a"
    thirty_a = " ".join(["a"] * 30)
    out_2_4, calls_2_4 = _count_match_node_calls(monkeypatch, lambda: _match(m_2_4, thirty_a))
    assert out_2_4 == thirty_a
    assert calls_2_4 < 5_000

    # [ a{1,2} ]{2,3}: accepts 2..6 tokens, rejects 1 and 7.
    m_2_3 = MultiplierNode(MultiplierNode(KeywordNode("a"), 1, 2), 2, 3)
    assert _match(m_2_3, "a") is None
    for k in range(2, 7):
        s = " ".join(["a"] * k)
        assert _match(m_2_3, s) == s
    assert _match(m_2_3, " ".join(["a"] * 7)) is None

    # [ a ]{2,4}: exact upper and lower bounds.
    m_exact = MultiplierNode(KeywordNode("a"), 2, 4)
    assert _match(m_exact, "a") is None
    assert _match(m_exact, "a a") == "a a"
    assert _match(m_exact, "a a a a") == "a a a a"
    assert _match(m_exact, "a a a a a") is None

    # [ a+ ]{2,20} on 30 tokens has C(29, 19) partitions without deduplication.
    m_2_20 = MultiplierNode(a_plus, 2, 20)
    out_2_20, calls_2_20 = _count_match_node_calls(monkeypatch, lambda: _match(m_2_20, thirty_a))
    assert out_2_20 == thirty_a
    assert calls_2_20 < 15_000

    # [ a+ ]{2,}: unbounded multiplier with min_count > 1.
    m_2_inf = MultiplierNode(a_plus, 2, None)
    assert _match(m_2_inf, "a") is None
    assert _match(m_2_inf, "a a") == "a a"
    out_2_inf, calls_2_inf = _count_match_node_calls(monkeypatch, lambda: _match(m_2_inf, thirty_a))
    assert out_2_inf == thirty_a
    assert calls_2_inf < 5_000

    # [ a+ ]#{2,3}: bounded comma-separated multiplier.
    m_comma = MultiplierNode(a_plus, 2, 3, comma_separated=True)
    assert _match(m_comma, "a a") is None
    assert _match(m_comma, "a a, a") == "a a, a"
    assert _match(m_comma, "a, a a, a") == "a, a a, a"
    assert _match(m_comma, "a, a, a, a") is None


def test_nullable_branches_and_non_selector_grammars_avoid_exponential_backtracking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #156: nullable juxtapositions and non-selector CSS grammars avoid exponential state growth."""
    from stixis._grammar.matcher import _TokenMatcher
    from stixis._grammar.vds import (
        DelimNode,
        ExclusiveOrNode,
        JuxtaposeNode,
        KeywordNode,
        MultiplierNode,
        PrimitiveNode,
        ValueNode,
    )
    from stixis._syntax.tokenizer import tokenize_css
    from stixis.options import DEFAULT_OPTIONS

    def _match(node: ValueNode, css: str) -> str | None:
        matcher = _TokenMatcher(tokenize_css(css), DEFAULT_OPTIONS)
        return matcher.match_root(node, allow_css_wide=False)

    # Repeated optional nullable branches in JuxtaposeNode.
    a_plus_opt = MultiplierNode(MultiplierNode(KeywordNode("a"), 1, None), 0, 1)
    jux_nullable = JuxtaposeNode(tuple(a_plus_opt for _ in range(16)))
    twelve_a = " ".join(["a"] * 12)
    out_jux, calls_jux = _count_match_node_calls(
        monkeypatch, lambda: _match(jux_nullable, twelve_a)
    )
    assert out_jux == twelve_a
    assert calls_jux < 5_000

    # Multiplier over a nullable child skips zero-progress steps without looping.
    nullable_mult = MultiplierNode(MultiplierNode(KeywordNode("a"), 0, 1), 0, None)
    twenty_a = " ".join(["a"] * 20)
    assert _match(nullable_mult, twenty_a) == twenty_a

    # Omissible-comma JuxtaposeNode with ambiguous clauses preserves first-branch serialization.
    len_or_num = MultiplierNode(
        ExclusiveOrNode((PrimitiveNode("<length>"), PrimitiveNode("<number>"))), 0, 1
    )
    comma = DelimNode(",", omissible=True)
    comma_jux = JuxtaposeNode((len_or_num, comma, len_or_num, comma, len_or_num))
    assert _match(comma_jux, "0, 0, 0") == "0px, 0px, 0px"
    assert _match(comma_jux, "0") == "0px"

    # Non-selector CSS grammar: grid-template with ambiguous <line-names>? boundaries.
    grid_calls: dict[int, int] = {}
    for n in (10, 20, 40):
        grid_val = " ".join(['"a" [x]'] * n)
        out_grid, calls_grid = _count_match_node_calls(
            monkeypatch, lambda v=grid_val: canonicalize("grid-template", v)
        )
        assert out_grid == grid_val
        grid_calls[n] = calls_grid
    assert grid_calls[40] < 10_000
    assert grid_calls[40] / grid_calls[20] < 3.0

    # Non-selector CSS grammar: <dasharray> with ambiguous <length-percentage> | <number> zeros.
    dash_calls: dict[int, int] = {}
    for n in (10, 20, 40):
        dash_val = " ".join(["0"] * n)
        out_dash, calls_dash = _count_match_node_calls(
            monkeypatch, lambda v=dash_val: canonicalize("<dasharray>", v)
        )
        assert out_dash == " ".join(["0px"] * n)
        dash_calls[n] = calls_dash
    assert dash_calls[40] < 2_000
    assert dash_calls[40] / dash_calls[20] < 3.0

    # Comma-separated multi-item transition/animation keep first-match duration/delay order.
    assert (
        canonicalize("transition", "1s -3s, cubic-bezier(0, -2, 1, 3) top")
        == "1s -3s, top cubic-bezier(0, -2, 1, 3)"
    )
    anim_item = "1s ease-in 2s infinite alternate both running foo"
    anim_val = ", ".join([anim_item] * 20)
    out_anim, calls_anim = _count_match_node_calls(
        monkeypatch, lambda: canonicalize("animation", anim_val)
    )
    assert out_anim == anim_val
    assert calls_anim < 20_000


def test_ref_memoization_respects_context_bounds_and_recursion_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #156: `_match_ref` memoization preserves numeric bounds, selector mode, relative colors, and recursion guards."""
    from stixis._grammar import matcher as matcher_mod
    from stixis._grammar.matcher import _TokenMatcher
    from stixis._grammar.vds import ExclusiveOrNode, JuxtaposeNode, KeywordNode, RefNode, ValueNode
    from stixis._syntax.tokenizer import tokenize_css
    from stixis.options import DEFAULT_OPTIONS

    # Numeric bounds on the same RefNode at the same position are keyed separately.
    bounded_xor = ExclusiveOrNode(
        (
            JuxtaposeNode(
                (
                    RefNode("<alpha-value>", is_property=False, min_val=0.0, max_val=1.0),
                    KeywordNode("small"),
                )
            ),
            JuxtaposeNode(
                (
                    RefNode("<alpha-value>", is_property=False, min_val=0.0, max_val=100.0),
                    KeywordNode("big"),
                )
            ),
        )
    )
    assert (
        _TokenMatcher(tokenize_css("50 big"), DEFAULT_OPTIONS).match_root(
            bounded_xor, allow_css_wide=False
        )
        == "50 big"
    )
    assert (
        _TokenMatcher(tokenize_css("50 small"), DEFAULT_OPTIONS).match_root(
            bounded_xor, allow_css_wide=False
        )
        is None
    )
    assert (
        _TokenMatcher(tokenize_css("0.5 small"), DEFAULT_OPTIONS).match_root(
            bounded_xor, allow_css_wide=False
        )
        == "0.5 small"
    )

    # Relative color channel-narrowing side effects remain intact.
    assert canonicalize("color", "color(from red srgb r g b)") == "color(from red srgb r g b)"
    assert canonicalize("color", "color(from red xyz-d65 x y z)") == "color(from red xyz-d65 x y z)"
    with pytest.raises(StixisValidationError):
        canonicalize("color", "color(from red srgb x y z)")

    # Mixed non-selector and selector contexts in one expression.
    assert (
        canonicalize(
            "<supports-condition>",
            "font-format(woff2) and selector(.a.b) and selector(.a .b)",
        )
        == "font-format(woff2) and selector(.a.b) and selector(.a .b)"
    )

    # Mutually left-recursive refs at the same position must not poison `_ref_memo`.
    synthetic_defs: dict[str, ValueNode] = {
        "<rec-a>": ExclusiveOrNode((RefNode("<rec-b>"), KeywordNode("x"))),
        "<rec-b>": ExclusiveOrNode(
            (JuxtaposeNode((RefNode("<rec-a>"), KeywordNode("y"))), KeywordNode("z"))
        ),
    }
    orig_lookup = matcher_mod.lookup_value_node

    def _patched_lookup(name: str, is_property: bool) -> ValueNode | None:
        if not is_property and name in synthetic_defs:
            return synthetic_defs[name]
        return orig_lookup(name, is_property)

    monkeypatch.setattr(matcher_mod, "lookup_value_node", _patched_lookup)
    # Branch 1 enters <rec-a> -> <rec-b> (where <rec-a> is guarded at pos 0) and fails to match "x y";
    # Branch 2 enters <rec-b> directly at pos 0 (without <rec-a> active) and must match "x y".
    combined = ExclusiveOrNode(
        (
            JuxtaposeNode((RefNode("<rec-a>"), KeywordNode("nope"))),
            RefNode("<rec-b>"),
        )
    )
    assert (
        _TokenMatcher(tokenize_css("x y"), DEFAULT_OPTIONS).match_root(
            combined, allow_css_wide=False
        )
        == "x y"
    )


def test_multi_item_shorthands_preserve_first_match_order() -> None:
    """PR #157 follow-up: multi-item shorthands preserve first-match semantic order consistently with single-item values."""
    # CSS Backgrounds 3 §3.10: first box is background-origin, second is background-clip.
    assert canonicalize("background", "padding-box content-box") == "padding-box content-box"
    assert (
        canonicalize("background", "padding-box content-box, none, none")
        == "padding-box content-box, none, none"
    )
    assert (
        canonicalize("background", "border-box padding-box, content-box border-box, red")
        == "border-box padding-box, content-box border-box, red"
    )

    # CSS Masking 1 §7.13: first geometry-box is mask-origin, second is mask-clip.
    assert canonicalize("mask", "padding-box content-box") == "padding-box content-box"
    assert (
        canonicalize("mask", "padding-box content-box, none, none")
        == "padding-box content-box, none, none"
    )
    assert canonicalize("mask", "fill-box stroke-box, none") == "fill-box stroke-box, none"

    # CSS Anchor Positioning 1: ambiguous <position-area> pairs keep axis order on item 0.
    assert (
        canonicalize("position-try-fallbacks", "center span-all, top left")
        == "center span-all, left top"
    )
    assert (
        canonicalize("position-try-fallbacks", "span-all center, top left")
        == "span-all center, left top"
    )
    assert (
        canonicalize("position-try", "most-width center span-all, top left")
        == "most-width center span-all, left top"
    )

    # CSS Animations 1/2: duration/delay/timeline keywords stay consistent between 1 and 2+ items.
    assert canonicalize("animation", "auto none") == "auto none"
    assert canonicalize("animation", "auto none, 1s foo") == "auto none, 1s foo"
    assert canonicalize("animation", "1s auto none") == "1s none auto"
    assert canonicalize("animation", "1s auto none, 1s foo") == "1s none auto, 1s foo"

    # Length-or-number {1,4} multipliers serialize zero tokens consistently across all items.
    assert canonicalize("border-image-width", "0 0") == "0px 0px"
    assert canonicalize("border-image-outset", "0 0") == "0px 0px"
    assert (
        canonicalize("border-image", "url(a.png) 10 / 0 0 / 0 0")
        == 'url("a.png") 10 / 0px 0px / 0px 0px'
    )
    assert canonicalize("mask-border-width", "0 0") == "0px 0px"
    assert canonicalize("mask-border-outset", "0 0") == "0px 0px"


def test_mixed_supports_conditions_and_balanced_paren_groups() -> None:
    """Issue #155: substitution inside a sub-production does not bypass outer grammar or selector whitespace."""
    # Exact reproduction cases from #155: selector(.a.b) and selector(.a .b) stay distinct alongside var().
    assert (
        canonicalize("<supports-condition>", "selector(.a.b) and (color: var(--x))")
        == "selector(.a.b) and (color: var(--x))"
    )
    assert (
        canonicalize("<supports-condition>", "selector(.a .b) and (color: var(--x))")
        == "selector(.a .b) and (color: var(--x))"
    )

    # Reversed order (declaration before selector) and non-substitution equivalents.
    assert (
        canonicalize("<supports-condition>", "(color: var(--x)) and selector(.a.b)")
        == "(color: var(--x)) and selector(.a.b)"
    )
    assert (
        canonicalize("<supports-condition>", "(color: var(--x)) and selector(.a .b)")
        == "(color: var(--x)) and selector(.a .b)"
    )
    assert (
        canonicalize("<supports-condition>", "selector(.a.b) and (color: red)")
        == "selector(.a.b) and (color: red)"
    )
    assert (
        canonicalize("<supports-condition>", "(color: red) and selector(.a .b)")
        == "(color: red) and selector(.a .b)"
    )

    # Nested and combined supports conditions with nested balanced groups, env(), and #150/#153 preservation.
    assert (
        canonicalize("<supports-condition>", "not (selector(.a.b) or (color: var(--x)))")
        == "not (selector(.a.b) or (color: var(--x)))"
    )
    assert (
        canonicalize(
            "<supports-condition>",
            "((selector(.a.b) or selector(.c .d)) and (color: var(--x)))",
        )
        == "((selector(.a.b) or selector(.c .d)) and (color: var(--x)))"
    )
    assert (
        canonicalize(
            "<supports-condition>",
            "selector(.a.b) and (color: rgb(from var(--a) r g b)) and (display: grid)",
        )
        == "selector(.a.b) and (color: rgb(from var(--a) r g b)) and (display: grid)"
    )
    assert (
        canonicalize(
            "<supports-condition>",
            "(grid-template-columns: [main] minmax(0, var(--max, 1fr))) and selector(.a.b)",
        )
        == "(grid-template-columns: [main] minmax(0, var(--max, 1fr))) and selector(.a.b)"
    )
    assert (
        canonicalize(
            "<supports-condition>",
            "(color: var(--x, --MyFunc(AbC))) and selector(:is(.a.b))",
        )
        == "(color: var(--x, --MyFunc(AbC))) and selector(:is(.a.b))"
    )
    assert (
        canonicalize(
            "<supports-condition>",
            "selector(.a.b) or (background-color: env(test)) or env(safe-area-inset-top)",
        )
        == "selector(.a.b) or (background-color: env(test)) or env(safe-area-inset-top)"
    )
    assert canonicalize("<supports-condition>", "not (color: var(--x))") == "not (color: var(--x))"
    assert canonicalize("<supports-condition>", "var(--x)") == "var(--x)"
    assert canonicalize("<supports-condition>", "(foobar)") == "(foobar)"
    assert canonicalize("<supports-condition>", "()") == "()"

    # <supports-decl> and other parenthesized conditional / generic productions.
    assert canonicalize("<supports-decl>", "(color: red)") == "(color: red)"
    assert canonicalize("<supports-decl>", "(color: var(--x))") == "(color: var(--x))"
    assert canonicalize("<supports-decl>", "(color: red !important)") == "(color: red !important)"
    assert (
        canonicalize("<supports-decl>", "(color: var(--x) !important)")
        == "(color: var(--x) !important)"
    )
    assert canonicalize("<supports-decl>", "(color: red ! IMPORTANT)") == "(color: red ! IMPORTANT)"
    assert canonicalize("<supports-decl>", "(color: !important)") == "(color: !important)"
    assert canonicalize("<supports-decl>", "(color: )") == "(color:)"
    assert canonicalize("<supports-decl>", "(--foo: )") == "(--foo:)"
    assert canonicalize("<supports-decl>", "(color: rgb(1, 2, 3))") == "(color: rgb(1, 2, 3))"
    assert canonicalize("<supports-decl>", "(--my-cond)") == "(--my-cond)"
    assert canonicalize("<supports-decl>", "(--my-cond: 1)") == "(--my-cond: 1)"
    assert canonicalize("<supports-decl>", "(color: {foo})") == "(color: {foo})"
    assert (
        canonicalize("<supports-decl>", "(color: {foo} !important)") == "(color: {foo} !important)"
    )
    assert canonicalize("<supports-decl>", "(--custom: red {foo})") == "(--custom: red {foo})"
    assert canonicalize("<supports-decl>", "(color: var({--x}))") == "(color: var({--x}))"
    assert canonicalize("<supports-decl>", "(width: calc(1px+ 2px))") == "(width: calc(1px+ 2px))"
    assert canonicalize("<supports-decl>", "(z-index: 1.0)") == "(z-index: 1.0)"
    assert (
        canonicalize("<supports-condition>", "(width: calc(1px+ 2px))") == "(width: calc(1px+ 2px))"
    )
    assert (
        canonicalize("<supports-condition>", "selector(.a.b) and (color: var(--x) !important)")
        == "selector(.a.b) and (color: var(--x) !important)"
    )
    assert (
        canonicalize("<supports-condition>", "selector(.a.b) and (color: red !important)")
        == "selector(.a.b) and (color: red !important)"
    )
    assert canonicalize("<supports-condition>", "(42)") == "(42)"
    assert canonicalize("<supports-condition>", "(garbage)") == "(garbage)"
    assert canonicalize("<supports-condition>", "(color: red {foo})") == "(color: red { foo })"
    assert canonicalize("<supports()>", "supports(color: red !important)") == (
        "supports(color: red !important)"
    )
    assert canonicalize("<supports-import-condition>", "supports(color: var(--x) !important)") == (
        "supports(color: var(--x) !important)"
    )
    assert canonicalize("<supports-import-condition>", "supports((42))") == "supports((42))"
    assert canonicalize("<supports-env-fn>", "env(safe-area-inset-top)") == (
        "env(safe-area-inset-top)"
    )
    assert canonicalize("<general-enclosed>", "(foo bar)") == "(foo bar)"
    assert canonicalize("<media-condition>", "(min-width: env(foo))") == "(min-width: env(foo))"
    assert (
        canonicalize("<media-condition>", "(min-width: 48rem) and (max-width: env(max-w, 80rem))")
        == "(min-width: 48rem) and (max-width: env(max-w, 80rem))"
    )
    assert (
        canonicalize("<container-query>", "(width > var(--query)) and (height > 200px)")
        == "(width > var(--query)) and (height > 200px)"
    )
    assert (
        canonicalize("<container-query>", "style(color: var(--x)) and (width > 400px)")
        == "style(color: var(--x)) and (width > 400px)"
    )
    assert (
        canonicalize("<style-query>", "(color: red) and (--x: var(--y))")
        == "(color: red) and (--x: var(--y))"
    )
    assert canonicalize("<scope-boundaries>", "(.card) to (.content)") == "(.card) to (.content)"

    # Performance regression guard (#156) on mixed supports conditions with repeated selector units,
    # and on deeply nested parenthesized conditions.
    sel30 = ".a" * 30
    assert (
        canonicalize("<supports-condition>", f"selector({sel30}) and (color: var(--x))")
        == f"selector({sel30}) and (color: var(--x))"
    )
    deep_supports = "(" * 25 + "color: var(--x)" + ")" * 25
    assert canonicalize("<supports-condition>", deep_supports) == deep_supports
    deep_media = "(" * 25 + "min-width: env(foo)" + ")" * 25
    assert canonicalize("<media-condition>", deep_media) == deep_media

    # <declaration> inside <supports-decl> allows nested ';'/! inside function arguments,
    # while <supports-condition> accepts top-level ';'/invalid '!' inside parens via <general-enclosed>.
    assert canonicalize("<supports-decl>", "(color: var(--x, a; b))") == "(color: var(--x, a; b))"
    assert canonicalize("<supports-decl>", "(color: var(--x, a ! b))") == "(color: var(--x, a ! b))"
    assert (
        canonicalize("<supports-condition>", "(color: red; display: block)")
        == "(color: red; display: block)"
    )
    assert canonicalize("<supports-condition>", "(color: red ! bogus)") == "(color: red ! bogus)"


def test_substitution_context_restrictions_on_non_property_targets() -> None:
    """Issue #155: invalid outer syntax and disallowed substitution targets are rejected."""
    for target, bad in (
        ("<supports-condition>", "not-a-supports-condition var(--x)"),
        ("<supports-condition>", "not-a-supports-condition env(foo)"),
        ("<supports-condition>", "selector(.a.b) (color: var(--x))"),
        ("<supports-condition>", "not (color: var(--x)) and selector(.a.b)"),
        ("<supports-condition>", "(color: red) and (display: grid) or (color: blue)"),
        ("<supports-condition>", "selector(.a.b) and"),
        ("<supports-decl>", "()"),
        ("<supports-decl>", "(42)"),
        ("<supports-decl>", "(garbage)"),
        ("<supports-decl>", "(: red)"),
        ("<supports-decl>", "(color: red) extra"),
        ("<supports-decl>", "(color: red; display: block)"),
        ("<supports-decl>", "(width: 1px;)"),
        ("<supports-decl>", "(color: red ! bogus)"),
        ("<supports-decl>", "(color: red !important extra)"),
        ("<supports-decl>", "(color: red !important !important)"),
        ("<supports-decl>", "(color: red !importan\u212a)"),
        ("<supports-decl>", "(color: red !\u0130mportant)"),
        ("<supports-decl>", "(color: red {foo})"),
        ("<supports-decl>", "(color: {foo} red)"),
        ("<supports-decl>", "(color: {a} {b})"),
        ("<supports()>", "supports(42)"),
        ("<supports-import-condition>", "supports(42)"),
        ("<supports-env-fn>", "env(123)"),
        ("<supports-selector-fn>", "selector(.a.b var(--x))"),
        ("<media-condition>", "not-a-media-condition env(foo)"),
        ("<media-condition>", "not-a-media-condition var(--x)"),
        ("<container-query>", "not-a-query var(--x)"),
        ("<selector-list>", ":is(.a.b) var(--x)"),
        ("<selector-list>", ":is(.a.b) env(foo)"),
        ("<length>", "var(--x)"),
        ("<length>", "env(foo)"),
        ("<length>", "attr(data-w px, 10px)"),
        ("<length>", "first-valid(10px, 20px)"),
        ("<length>", "inherit(--x)"),
        ("<length>", "calc(1px + var(--x))"),
        ("<length>", "calc(1px + env(foo))"),
        ("<calc-sum>", "1px + var(--x)"),
        ("<color>", "var(--c)"),
        ("<color>", "env(color)"),
        ("<urange>", "var(--r)"),
        ("<urange>", "env(foo)"),
        ("<content-list>", "attr(data-label) var(--x)"),
        ("<keyframes-name>", "var(--anim)"),
        ("<layer-name>", "var(--layer)"),
        ("<counter-style-name>", "var(--cs)"),
    ):
        with pytest.raises(StixisValidationError):
            canonicalize(target, bad)

    # Generic value productions and grammars that explicitly reference <attr()> remain accepted.
    for target, val in (
        ("<declaration>", "color: var(--x)"),
        ("<declaration-value>", "var(--x)"),
        ("<declaration-value>", "env(foo)"),
        ("<declaration-value>", "attr(data-w px, 10px)"),
        ("<declaration-value>", "first-valid(10px, 20px)"),
        ("<declaration-value>", "inherit(--x)"),
        ("<any-value>", "var(--x)"),
        ("<whole-value>", "first-valid(10px, 20px)"),
        ("<content-list>", "attr(data-label)"),
        ("<alt-text>", "attr(data-label)"),
        ("<pseudo-class-selector>", ":is(-/**/var(--x))"),
    ):
        assert canonicalize(target, val) == val


def test_hash_token_primitive_matches_both_hash_type_flags() -> None:
    """Issue #159: generic `<hash-token>` primitive matches both `id` and `unrestricted` hash tokens."""
    from stixis._grammar.matcher import _TokenMatcher
    from stixis._grammar.vds import PrimitiveNode
    from stixis._syntax.tokenizer import tokenize_css
    from stixis.options import DEFAULT_OPTIONS

    prim = PrimitiveNode("<hash-token>")
    for raw, expected, expected_value, expected_hash_type in (
        ("#id", "#id", "id", "id"),
        ("#MyID", "#MyID", "MyID", "id"),
        (r"#\31 23", r"#\31 23", "123", "id"),
        (r"#-\31 23", r"#-\31 23", "-123", "id"),
        (r"#\-", r"#\-", "-", "id"),
        ("#--a", "#--a", "--a", "id"),
        ("#foo\\", "#foo\ufffd", "foo\ufffd", "id"),
        ("#123", "#123", "123", "unrestricted"),
        ("#-1", "#-1", "-1", "unrestricted"),
        ("#-", "#-", "-", "unrestricted"),
        (r"#1\;color", r"#1\;color", "1;color", "unrestricted"),
    ):
        rendered = _TokenMatcher(tokenize_css(raw), DEFAULT_OPTIONS).match_root(
            prim, allow_css_wide=False
        )
        assert rendered == expected
        retokens = [t for t in tokenize_css(rendered) if t.kind != "whitespace"]
        assert len(retokens) == 1
        assert (retokens[0].kind, retokens[0].value, retokens[0].hash_type) == (
            "hash",
            expected_value,
            expected_hash_type,
        )

    for non_hash in ("#", "id", ".a", "123"):
        assert (
            _TokenMatcher(tokenize_css(non_hash), DEFAULT_OPTIONS).match_root(
                prim, allow_css_wide=False
            )
            is None
        )

    # Standalone `<hash-token>` remains an internal primitive, not a public target.
    with pytest.raises(StixisValidationError, match="Unknown CSS target"):
        canonicalize("<hash-token>", "#id")


def test_id_selector_validation_and_supports_conditions() -> None:
    """Issue #159: `<id-selector>` enforces `id` hash tokens, preserves selector whitespace, and keeps `<general-enclosed>` fallback."""
    from stixis._syntax.tokenizer import tokenize_css

    # Direct `<id-selector>` target (case-insensitive target lookup, case-sensitive identifier).
    assert canonicalize("<id-selector>", "#id") == "#id"
    assert canonicalize("<id-selector>", "#MyID") == "#MyID"
    assert canonicalize("<ID-SELECTOR>", "#MyID") == "#MyID"
    assert canonicalize("id-selector", "#MyID") == "#MyID"
    assert canonicalize("<id-selector>", r"#-\31 23") == r"#-\31 23"
    assert canonicalize("<id-selector>", r"#\-") == r"#\-"
    assert canonicalize("<id-selector>", "#--a") == "#--a"
    assert canonicalize("<id-selector>", "#foo\\") == "#foo\ufffd"

    # Escaped leading digit remains a valid ID selector after serialization and re-tokenization.
    escaped_id = canonicalize("<id-selector>", r"#\31 23")
    assert escaped_id == r"#\31 23"
    retokens = [t for t in tokenize_css(escaped_id) if t.kind != "whitespace"]
    assert [(t.kind, t.value, t.hash_type) for t in retokens] == [("hash", "123", "id")]
    assert canonicalize("<id-selector>", escaped_id) == r"#\31 23"

    # Unrestricted hash tokens and non-hash tokens are rejected on `<id-selector>`.
    for bad_direct in ("#123", "#-1", "#-", r"#1\;color", "#", "id"):
        with pytest.raises(StixisValidationError) as exc_info:
            canonicalize("<id-selector>", bad_direct)
        assert "<id-selector>" in str(exc_info.value)

    # Nested grammar references (`<id>`, `<element()>`, `background-image`, `nav-up`).
    assert canonicalize("<id>", "#MyID") == "#MyID"
    assert canonicalize("<id>", r"#\31 23") == r"#\31 23"
    assert canonicalize("<element()>", "element(#MyID)") == "element(#MyID)"
    assert canonicalize("<element()>", "ELEMENT(#MyID)") == "element(#MyID)"
    assert canonicalize("<element()>", r"element(#\31 23)") == r"element(#\31 23)"
    assert canonicalize("background-image", "element(#MyID)") == "element(#MyID)"
    opts_all = SerializationOptions(min_engines=0)
    assert canonicalize("nav-up", "#MyID root", options=opts_all) == "#MyID root"

    for target, bad_nested in (
        ("<id>", "#123"),
        ("<id>", "#-1"),
        ("<element()>", "element(#123)"),
        ("background-image", "element(#123)"),
        ("<selector-list>", "#123"),
        ("<selector-list>", "#123.a"),
        ("<supports-selector-fn>", "selector(#123)"),
        ("<supports-selector-fn>", "selector(#123.a)"),
    ):
        with pytest.raises(StixisValidationError):
            canonicalize(target, bad_nested)

    with pytest.raises(StixisValidationError):
        canonicalize("nav-up", "#123 root", options=opts_all)

    # Compound vs descendant selectors, token boundaries, and nested functional pseudo-classes.
    for target, raw, expected in (
        ("<selector-list>", "#id.a", "#id.a"),
        ("<selector-list>", "#id .a", "#id .a"),
        ("<selector-list>", "#MyID.a", "#MyID.a"),
        ("<selector-list>", "#MyID .a", "#MyID .a"),
        ("<selector-list>", "#id:hover", "#id:hover"),
        ("<selector-list>", "#id :hover", "#id :hover"),
        ("<selector-list>", "#id::before", "#id::before"),
        ("<selector-list>", "#id ::before", "#id ::before"),
        ("<selector-list>", "a#id", "a#id"),
        ("<selector-list>", "a #id", "a #id"),
        ("<selector-list>", "a:link.class#ident", "a:link.class#ident"),
        ("<selector-list>", "#id#other", "#id#other"),
        ("<selector-list>", "#id #other", "#id #other"),
        ("<selector-list>", "#id:is(.a, #other:not(.b))", "#id:is(.a, #other:not(.b))"),
        ("<selector-list>", ":is(#id.a, #id .a)", ":is(#id.a, #id .a)"),
        ("<selector-list>", "#id:has(> #child.x)", "#id:has(> #child.x)"),
        ("<selector-list>", r"#\31 23.a", r"#\31 23.a"),
        ("<selector-list>", r"#\31 23 .a", r"#\31 23 .a"),
        ("<selector-list>", r"#\31.a", r"#\31 .a"),
        ("<selector-list>", r"#\31  .a", r"#\31  .a"),
        ("<selector-list>", "#id/**/div", "#id/**/div"),
        ("<supports-selector-fn>", "selector(#id.a)", "selector(#id.a)"),
        ("<supports-selector-fn>", "selector(#id .a)", "selector(#id .a)"),
        ("<supports-selector-fn>", "selector(#id:hover)", "selector(#id:hover)"),
        ("<supports-selector-fn>", "selector(#id :hover)", "selector(#id :hover)"),
        ("<supports-selector-fn>", "selector(a:link.class#ident)", "selector(a:link.class#ident)"),
        ("<supports-condition>", "selector(#id.a)", "selector(#id.a)"),
        ("<supports-condition>", "selector(#id .a)", "selector(#id .a)"),
        (
            "<supports-condition>",
            "selector(#id.a) and (color: var(--x))",
            "selector(#id.a) and (color: var(--x))",
        ),
        (
            "<supports-condition>",
            "selector(#id .a) and (color: var(--x))",
            "selector(#id .a) and (color: var(--x))",
        ),
        (
            "<supports-condition>",
            "(color: var(--x)) and selector(#id.a)",
            "(color: var(--x)) and selector(#id.a)",
        ),
        (
            "<supports-condition>",
            "(color: var(--x)) and selector(#id .a)",
            "(color: var(--x)) and selector(#id .a)",
        ),
        (
            "<supports-condition>",
            "selector(#MyID:hover) or (color: var(--x))",
            "selector(#MyID:hover) or (color: var(--x))",
        ),
        (
            "<supports-condition>",
            "selector(#MyID :hover) or (color: var(--x))",
            "selector(#MyID :hover) or (color: var(--x))",
        ),
        (
            "<supports-condition>",
            "selector(#id:is(.a, #other:not(.b))) and (color: var(--x))",
            "selector(#id:is(.a, #other:not(.b))) and (color: var(--x))",
        ),
    ):
        assert canonicalize(target, raw) == expected

    # Legitimate `<general-enclosed>` fallback remains active for invalid selectors in `<supports-condition>`.
    assert canonicalize("<supports-condition>", "selector(#123)") == "selector(#123)"
    assert canonicalize("<supports-condition>", "selector(#123.a)") == "selector(#123 . a)"
    assert (
        canonicalize("<supports-condition>", "selector(#123) and (color: var(--x))")
        == "selector(#123) and (color: var(--x))"
    )

    # Matcher performance guard (#156) holds for repeated ID selectors.
    repeated_ids = "#id" * 30
    assert canonicalize("<selector-list>", repeated_ids) == repeated_ids
    assert (
        canonicalize("<supports-condition>", f"selector({repeated_ids}) and (color: var(--x))")
        == f"selector({repeated_ids}) and (color: var(--x))"
    )

    # Non-selector hash serialization and `<hex-color>` handling remain unchanged.
    assert canonicalize("--x", "#123") == "#123"
    assert canonicalize("--x", "#MyID") == "#MyID"
    assert canonicalize("--x", r"#\31 23") == r"#\31 23"
    assert canonicalize("<declaration-value>", "#123") == "#123"
    assert canonicalize("<any-value>", "#123") == "#123"
    assert canonicalize("<hex-color>", "#123") == "#123"
    assert canonicalize("<hex-color>", "#AbC") == "#abc"
    assert canonicalize("color", "#123456") == "#123456"
    assert canonicalize("color", "#ABCDEF") == "#abcdef"
