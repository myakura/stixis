"""Unit tests for structured value wrappers, SerializationOptions, microsyntaxes, and top-level API."""

from typing import Any, cast, get_args

import pytest

from stixis import (
    Deg,
    Dimension,
    FontFace,
    FontSrc,
    FontTechKeyword,
    GenericFamily,
    Keyword,
    LocalFont,
    Pct,
    Px,
    RawDeclaration,
    SerializationOptions,
    StixisError,
    StixisSyntaxError,
    StixisValidationError,
    StyleRule,
    Url,
    canonicalize,
    compact_urange,
    dumps,
    generic,
    serialize_value,
)
from stixis.cli import (
    EXIT_OK,
    EXIT_VALIDATION_ERROR,
)
from stixis.cli import (
    main as cli_main,
)


def test_top_level_dumps_and_str_formatting() -> None:
    rule = StyleRule("body", {"margin": 0, "font_family": ["Inter", generic("sans-serif")]})
    expected = 'body {\n  margin: 0px;\n  font-family: "Inter", sans-serif;\n}'
    assert dumps(rule) == expected
    assert str(rule) == expected
    assert dumps(rule, minify=True) == 'body{margin:0px;font-family:"Inter", sans-serif}'


def test_family_name_vs_generic_family_boundary() -> None:
    assert serialize_value("font-family", "serif") == '"serif"'
    assert serialize_value("<family-name>", "serif") == '"serif"'
    assert serialize_value("font-family", "Noto Sans JP") == '"Noto Sans JP"'

    assert serialize_value("font-family", generic("serif")) == "serif"
    assert serialize_value("font-family", GenericFamily("system-ui")) == "system-ui"
    assert serialize_value("font-family", Keyword("monospace")) == "monospace"
    assert (
        serialize_value("font-family", ["Noto Sans JP", "serif", generic("sans-serif")])
        == '"Noto Sans JP", "serif", sans-serif'
    )


def test_cssom_multiword_family_name_with_reserved_or_generic_keyword_stays_quoted() -> None:
    cssom = SerializationOptions.cssom()
    for fam in ("foo inherit", "initial bar", "foo default", "foo serif", "Noto sans-serif"):
        expected = f'"{fam}"'
        assert serialize_value("font-family", fam, options=cssom) == expected
        got = canonicalize("font-family", expected, options=cssom)
        assert got == expected
        assert canonicalize("font-family", got, options=cssom) == expected


def test_value_wrappers_eager_validation_and_dimension_unit_formatting() -> None:
    from stixis import Dimension
    from stixis._syntax.tokenizer import tokenize_css

    for bad_unit in ("", "px;color:red", "px ", " px", "px{}", "2px", "-2px", "-", "%"):
        with pytest.raises(StixisValidationError):
            Dimension(10, bad_unit)

    assert str(Dimension(10, "px")) == "10px"
    assert str(Dimension(1, "e3")) == r"1\65 3"
    toks = [t for t in tokenize_css(str(Dimension(1, "e3"))) if t.kind != "whitespace"]
    assert len(toks) == 1 and toks[0].kind == "dimension" and toks[0].unit == "e3"

    with pytest.raises(StixisValidationError):
        serialize_value("<dimension>", (10, "px;color:red"))

    for bad_kw in cast(tuple[Any, ...], ("", 123)):
        with pytest.raises(StixisValidationError):
            Keyword(bad_kw)
    assert str(Keyword("auto")) == "auto"
    assert str(Keyword("   ")) == r"\ \ \ "

    for bad_fam in cast(tuple[Any, ...], ("", 123)):
        with pytest.raises(StixisValidationError):
            LocalFont(bad_fam)
    assert str(LocalFont("Inter")) == 'local("Inter")'
    assert str(LocalFont("   ")) == 'local("   ")'

    for bad_gen in cast(tuple[Any, ...], ("", "   ", "not-a-generic", "generic(unknown)", 123)):
        with pytest.raises(StixisValidationError):
            GenericFamily(bad_gen)
    assert str(GenericFamily("serif")) == "serif"
    assert str(GenericFamily("generic(kai)")) == "generic(kai)"

    for tech in get_args(FontTechKeyword.__value__):
        assert canonicalize("<font-tech>", tech) == tech.lower()
    with pytest.raises(StixisValidationError):
        FontSrc(url="foo.ttf", tech="unknown-tech")
    with pytest.raises(StixisValidationError):
        canonicalize("<font-tech>", "unknown-tech")

    font_src_cls: Any = FontSrc
    for bad_kwargs in (
        {"url": 5},
        {"url": t"foo.woff2"},
        {"local": 5},
        {"local": ""},
        {"url": "foo.woff2", "format": "bogus"},
        {"url": "foo.woff2", "format": ""},
        {"url": "foo.woff2", "format": 123},
        {"url": "foo.woff2", "tech": "bogus"},
        {"url": "foo.woff2", "tech": ()},
        {"url": "foo.woff2", "tech": ["variations", 5]},
        {"url": "foo.woff2", "tech": b"variations"},
        {"local": "Inter", "format": "woff2"},
        {"local": "Inter", "tech": "variations"},
        {},
        {"url": "foo.woff2", "local": "Inter"},
    ):
        with pytest.raises(StixisValidationError):
            font_src_cls(**bad_kwargs)
    assert serialize_value("src", FontSrc(url=""), at_rule="@font-face") == 'url("")'
    assert serialize_value("src", FontSrc(url=Url("")), at_rule="@font-face") == 'url("")'
    valid_src = FontSrc(
        url="foo.woff2",
        format=Keyword("woff2"),
        tech=["variations", Keyword("color-COLRv1")],
    )
    assert valid_src.tech == ("variations", Keyword("color-COLRv1"))
    assert hash(valid_src) == hash(valid_src)
    assert FontSrc(local="Inter").local == "Inter"


def test_value_wrapper_subclasses_accepted() -> None:
    from stixis import Dimension, Percentage

    class CustomDimension(Dimension):
        pass

    class CustomPercentage(Percentage):
        pass

    class CustomUrl(Url):
        pass

    assert serialize_value("width", CustomDimension(10, "px")) == "10px"
    assert serialize_value("<percentage>", CustomPercentage(50)) == "50%"
    assert serialize_value("<url>", CustomUrl("a.png")) == 'url("a.png")'


def test_serialization_options_validates_fields_in_post_init() -> None:
    options_cls: Any = SerializationOptions
    assert issubclass(StixisError, ValueError)
    with pytest.raises(StixisError, match="quote_char"):
        options_cls(quote_char="x")
    with pytest.raises(StixisError, match="quote_char"):
        options_cls(quote_char="")
    with pytest.raises(StixisError, match="font_face_stretch_alias"):
        options_cls(font_face_stretch_alias="invalid")
    with pytest.raises(StixisError, match="font_face_stretch_alias"):
        options_cls(font_face_stretch_alias="both")
    with pytest.raises(StixisError, match="min_engines"):
        options_cls(min_engines="2")
    with pytest.raises(StixisError, match="min_engines"):
        SerializationOptions(min_engines=True)
    with pytest.raises(StixisError, match="min_engines"):
        SerializationOptions(min_engines=-1)
    with pytest.raises(StixisError, match="min_engines"):
        SerializationOptions(min_engines=4)
    with pytest.raises(StixisError, match="always_quote_family_name"):
        options_cls(always_quote_family_name=1)
    with pytest.raises(StixisError, match="extra_properties"):
        options_cls(extra_properties={"width"})


def test_custom_and_cssom_serialization_options() -> None:
    ff = FontFace(
        font_family="Noto Sans JP",
        font_style=("oblique", Deg(-10), Deg(20)),
        font_weight=(100, 900),
        font_width=(Pct(75), Pct(125)),
        font_display="swap",
        src=[
            FontSrc(url="sub-0.woff2", format="woff2", tech=("variations", "color-COLRv1")),
            LocalFont("Noto Sans JP"),
        ],
        unicode_range=[(0x3040, 0x309F), 0x3000],
    )

    default_css = dumps(ff)
    assert 'font-family: "Noto Sans JP";' in default_css
    assert "font-width: 75% 125%;" in default_css
    assert (
        'src: url("sub-0.woff2") format(woff2) tech(variations, color-colrv1), local("Noto Sans JP");'
        in default_css
    )

    custom_css = dumps(
        ff,
        options=SerializationOptions(
            quote_char="'",
            font_face_stretch_alias="font-stretch",
            quote_font_format=True,
        ),
    )
    assert "font-family: 'Noto Sans JP';" in custom_css
    assert "font-stretch: 75% 125%;" in custom_css
    assert (
        "src: url('sub-0.woff2') format('woff2') tech(variations, color-colrv1), local('Noto Sans JP');"
        in custom_css
    )

    cssom_css = dumps(ff, options=SerializationOptions.cssom())
    assert "font-family: Noto Sans JP;" in cssom_css


def test_opentype_feature_and_variation_settings() -> None:
    feat = serialize_value(
        "font-feature-settings",
        {"liga": True, "dlig": False, "swsh": 2, "smcp": "on"},
    )
    assert feat == '"liga", "dlig" 0, "swsh" 2, "smcp"'

    var = serialize_value(
        "font-variation-settings",
        [("wght", 700), ("wdth", 87.5), ("slnt", -10.0)],
    )
    assert var == '"wght" 700, "wdth" 87.5, "slnt" -10'

    with pytest.raises(StixisValidationError):
        serialize_value("font-feature-settings", {"lig": 1})
    with pytest.raises(StixisValidationError):
        serialize_value("font-variation-settings", {"wgh\x7f": 400})


def test_snake_case_and_custom_properties_and_vendor_prefixes() -> None:
    rule = StyleRule(
        ":root",
        {
            "--main_color": "#123456",
            "--accent-gap": "12px",
            "font_optical_sizing": "auto",
        },
    )
    rendered = str(rule)
    assert "--main_color: #123456;" in rendered
    assert "--accent-gap: 12px;" in rendered
    assert "font-optical-sizing: auto;" in rendered

    with pytest.raises((StixisValidationError, StixisSyntaxError)):
        StyleRule(":root", {"--bad": "10px; color: red"})
    with pytest.raises((StixisValidationError, StixisSyntaxError)):
        StyleRule(":root", {"--bad": "calc(10px + 5px"})

    with pytest.raises(StixisValidationError):
        StyleRule(".text", {"-webkit-font-smoothing": "antialiased"})

    raw_rule = StyleRule(".text", [RawDeclaration("-moz-osx-font-smoothing", "grayscale")])
    assert "-moz-osx-font-smoothing: grayscale;" in str(raw_rule)


def test_compact_urange_cascade_shadowing() -> None:
    from stixis import format_urange, parse_urange

    target = [0x3041, 0x3042, 0x3045]
    assert compact_urange(target, [], max_gap=0x10) == "U+3041-3045"
    assert compact_urange(target, [0x3043], max_gap=0x10) == "U+3041-3042, U+3045"
    assert (
        compact_urange(
            codepoints=[0x3045, 0x3041, 0x3042], forbidden={0x3044, 0x3043}, max_gap=0x10
        )
        == "U+3041-3042, U+3045"
    )

    with pytest.raises(StixisValidationError):
        compact_urange([True])
    with pytest.raises(StixisValidationError):
        compact_urange([False])
    with pytest.raises(StixisValidationError):
        compact_urange([0x3041, 0x3042], forbidden=[False])
    with pytest.raises(StixisValidationError):
        compact_urange([0x3041, 0x3042], forbidden=cast(Any, ["bad"]))
    with pytest.raises(StixisValidationError):
        compact_urange([0x3041], max_gap=-1)
    with pytest.raises(StixisValidationError):
        compact_urange([0x3041], max_gap=True)

    assert format_urange({0x3041, 0x3042, 0x3043}) == "U+3041-3043"
    assert format_urange([0x3041, 0x3042, 0x3043]) == "U+3041-3043"
    assert format_urange((0x3043, 0x3041, 0x3042, 0x3045)) == "U+3041-3043, U+3045"
    assert parse_urange([0x3041, 0x3042, 0x3043]) == [(0x3041, 0x3043)]

    assert format_urange([(0x3040, 0x309F), 0x3000]) == "U+3040-309F, U+3000"
    assert format_urange([(0x3040, 0x3042), 0x3043], coalesce=True) == "U+3040-3043"


def test_comma_separated_multiplier_scales_linearly() -> None:
    import time

    value = ", ".join(["1s ease-in 2s infinite alternate both running foo"] * 40)
    t0 = time.perf_counter()
    canonicalize("animation", value)
    assert time.perf_counter() - t0 < 1.0


def test_deeply_nested_value_raises_stixis_validation_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    nested = "color-mix(in srgb, red, " * 70 + "blue" + ")" * 70
    with pytest.raises(StixisValidationError):
        canonicalize("color", nested)
    with pytest.raises(StixisValidationError):
        serialize_value("color", nested)

    rc = cli_main(["check", "color", nested])
    captured = capsys.readouterr()
    assert rc == EXIT_VALIDATION_ERROR
    assert captured.out == ""
    assert captured.err.startswith("error: ")
    assert "Traceback" not in captured.err


def test_empty_custom_property_values_accepted_regular_properties_rejected(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert canonicalize("--x", "") == ""
    assert canonicalize("--x", " ") == ""
    assert serialize_value("--x", "") == ""
    assert serialize_value("--x", " ") == ""

    rc_ok = cli_main(["check", "--", "--x", ""])
    captured = capsys.readouterr()
    assert rc_ok == EXIT_OK
    assert captured.out == "\n"

    with pytest.raises(StixisValidationError):
        canonicalize("width", "")
    with pytest.raises(StixisValidationError):
        serialize_value("width", "")

    rc_err = cli_main(["check", "width", ""])
    captured = capsys.readouterr()
    assert rc_err == EXIT_VALIDATION_ERROR


def test_default_is_rejected_as_css_wide_keyword_but_excluded_from_custom_ident(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for prop in ("width", "color", "font-style", "font-language-override"):
        with pytest.raises(StixisValidationError):
            canonicalize(prop, "default")
        with pytest.raises(StixisValidationError):
            serialize_value(prop, "default")

    rc = cli_main(["check", "width", "default"])
    capsys.readouterr()
    assert rc == EXIT_VALIDATION_ERROR

    assert canonicalize("cursor", "default") == "default"
    assert serialize_value("cursor", "default") == "default"

    with pytest.raises(StixisValidationError):
        canonicalize("<custom-ident>", "default")
    with pytest.raises(StixisValidationError):
        serialize_value("<custom-ident>", "default")


def test_serialize_value_rejects_arbitrary_mappings_on_combinators() -> None:
    from stixis import Dimension

    assert serialize_value("<generic-font-script-specific>", GenericFamily("generic(kai)")) == (
        "generic(kai)"
    )
    assert serialize_value("border", [Dimension(1, "px"), "solid", "red"]) == "1px solid red"
    for target, bad_map in (
        ("border", {"totally_bogus_key": Dimension(1, "px")}),
        ("border", {"color": "red", "style": "solid", "width": Dimension(1, "px")}),
        ("width", {"fit_content": Dimension(120, "px")}),
    ):
        with pytest.raises(StixisValidationError):
            serialize_value(target, bad_map)


def test_serialize_value_font_properties_css_wide_and_var() -> None:
    assert serialize_value("font-weight", "inherit") == "inherit"
    assert serialize_value("font-weight", Keyword("unset")) == "unset"
    assert serialize_value("font-weight", "var(--w)") == "var(--w)"
    assert serialize_value("font-width", "inherit") == "inherit"
    assert serialize_value("font-width", "var(--wd)") == "var(--wd)"
    assert serialize_value("font-stretch", "inherit") == "inherit"
    assert serialize_value("font-style", "inherit") == "inherit"
    assert serialize_value("font-style", "var(--s)") == "var(--s)"
    assert serialize_value("font-style", "oblique 14deg") == "oblique 14deg"
    assert serialize_value("font-feature-settings", "inherit") == "inherit"
    assert serialize_value("font-variation-settings", "inherit") == "inherit"
    assert serialize_value("font-language-override", "inherit") == "inherit"

    assert serialize_value("font-family", "inherit") == '"inherit"'
    assert serialize_value("font-family", Keyword("inherit")) == "inherit"

    for desc in ("font-weight", "font-width", "font-style", "ascent-override"):
        with pytest.raises(StixisValidationError):
            serialize_value(desc, "inherit", at_rule="@font-face")
    assert serialize_value("ascent-override", "90%", at_rule="@font-face") == "90%"
    assert serialize_value("ascent-override", "calc(90%)", at_rule="@font-face") == "calc(90%)"
    assert (
        serialize_value("ascent-override", "calc(80% + 10%)", at_rule="@font-face") == "calc(90%)"
    )


def test_removed_tuple_aliases_and_implicit_conversions_rejected() -> None:
    for target, bad_val in (
        ("width", (10, "px")),
        ("width", (50, "%")),
        ("<percentage>", (50, "%")),
        ("<dimension>", (10, "px")),
        ("<angle>", (45, "deg")),
        ("margin", [(10, "px"), (20, "px")]),
    ):
        with pytest.raises(StixisValidationError):
            serialize_value(target, bad_val)

    for desc, bad_val in (
        ("font-style", ("oblique", 10)),
        ("font-style", ("oblique", (10, "deg"))),
        ("font-style", ("oblique", (-10, 20))),
        ("font-style", ("oblique", (Deg(-10), Deg(20)))),
        ("font-style", (Deg(-10), Deg(20))),
        ("font-width", 100),
        ("font-width", (75, 125)),
        ("font-width", (75, "%")),
        ("ascent-override", 90),
        ("ascent-override", (90, 100)),
        ("descent-override", 20),
        ("line-gap-override", 10),
    ):
        with pytest.raises(StixisValidationError):
            serialize_value(desc, bad_val, at_rule="@font-face")

    with pytest.raises(StixisValidationError):
        serialize_value("font-width", 100)

    with pytest.raises(StixisValidationError):
        FontFace(src=cast(Any, {"url": "a.woff2", "format": "woff2"}))
    with pytest.raises(StixisValidationError):
        FontFace(src=[{"url": "a.woff2"}])
    with pytest.raises(StixisValidationError):
        FontFace(src=[("a.woff2", "woff2")])
    with pytest.raises(StixisValidationError):
        serialize_value("<font-src>", ("a.woff2", "woff2"))
    assert (
        serialize_value("src", ("a.woff2", "woff2"), at_rule="@font-face")
        == 'url("a.woff2"), url("woff2")'
    )

    for bad_feat in (("liga", 0), ("liga", True), ("liga", "off")):
        with pytest.raises(StixisValidationError):
            serialize_value("font-feature-settings", bad_feat)
    with pytest.raises(StixisValidationError):
        serialize_value("font-variation-settings", ("wght", 700))

    assert serialize_value("font-feature-settings", [("liga", 0)]) == '"liga" 0'
    assert serialize_value("font-feature-settings", ("liga", "dlig")) == '"liga", "dlig"'
    assert serialize_value("font-variation-settings", [("wght", 700)]) == '"wght" 700'


def test_font_face_metric_overrides_and_range_tokenization() -> None:
    from stixis.microsyntax.ranges import serialize_angle_value, serialize_font_style

    for desc in (
        "superscript-size-override",
        "subscript-size-override",
        "superscript-position-override",
        "subscript-position-override",
    ):
        assert serialize_value(desc, "/* c */ 90%", at_rule="@font-face") == "90%"
        assert serialize_value(desc, "calc(50% + 10%)", at_rule="@font-face") == "calc(60%)"
        assert (
            serialize_value(desc, "/* c */ normal /* c */ from-font", at_rule="@font-face")
            == "normal from-font"
        )
        assert (
            serialize_value(desc, ("/* c */ 90%", "/* c */ from-font"), at_rule="@font-face")
            == "90% from-font"
        )

    for pos_desc in ("superscript-position-override", "subscript-position-override"):
        assert serialize_value(pos_desc, "/* c */ -20%", at_rule="@font-face") == "-20%"
        assert serialize_value(pos_desc, (Pct(-20), "from-font"), at_rule="@font-face") == (
            "-20% from-font"
        )

    for size_desc in ("superscript-size-override", "subscript-size-override"):
        with pytest.raises(StixisValidationError):
            serialize_value(size_desc, "-1%", at_rule="@font-face")
        with pytest.raises(StixisValidationError):
            serialize_value(size_desc, ("-1%",), at_rule="@font-face")

    assert (
        serialize_value("font-weight", ("/* c */ 100", "/* c */ 900"), at_rule="@font-face")
        == "100 900"
    )
    assert (
        serialize_value("font-width", ("/* c */ 75%", "/* c */ 125%"), at_rule="@font-face")
        == "75% 125%"
    )
    assert (
        serialize_value(
            "font-style", ("oblique", "/* c */ -10deg", "/* c */ 20deg"), at_rule="@font-face"
        )
        == "oblique -10deg 20deg"
    )
    assert serialize_font_style(
        "/* c */ oblique /* c */ -10deg /* c */ 20deg", is_descriptor=True
    ) == ("oblique -10deg 20deg")
    assert serialize_angle_value("/* c */ 10\\64 eg") == ("10deg", 10.0)

    for bad_angle in (
        "10 deg",
        "10/* c */deg",
        "10.deg",
        "10deg /* unclosed",
        "1e500deg",
        "10px",
        "10",
    ):
        with pytest.raises(StixisValidationError):
            serialize_value("font-style", ("oblique", bad_angle), at_rule="@font-face")
        with pytest.raises(StixisValidationError):
            serialize_font_style(f"oblique {bad_angle}", is_descriptor=True)

    with pytest.raises(StixisValidationError):
        serialize_value("font-style", ("oblique", "10deg 20deg"), at_rule="@font-face")
    with pytest.raises(StixisValidationError):
        serialize_font_style("oblique 10deg 20deg", is_descriptor=False)

    for bad_pct in (
        "75 %",
        "75/* c */%",
        "75.%",
        "75% /* unclosed",
        "1e500%",
        "75px",
        "75",
    ):
        with pytest.raises(StixisValidationError):
            serialize_value("font-width", (bad_pct, "125%"), at_rule="@font-face")
        with pytest.raises(StixisValidationError):
            serialize_value(
                "superscript-size-override", (bad_pct, "from-font"), at_rule="@font-face"
            )
        with pytest.raises(StixisValidationError):
            serialize_value(
                "subscript-position-override", (bad_pct, "from-font"), at_rule="@font-face"
            )

    for bad_num in (
        "100.",
        "100px",
        "100%",
        "100 /* unclosed",
        "1e500",
        "100 200",
    ):
        with pytest.raises(StixisValidationError):
            serialize_value("font-weight", (bad_num, "900"), at_rule="@font-face")


def test_ascii_case_insensitive_value_wrappers_and_serialize_value() -> None:
    """Issue #149: value wrappers and `serialize_value` match CSS keywords/units ASCII case-insensitively only."""
    opts_all = SerializationOptions(min_engines=0)
    assert serialize_value("display", "blocK") == "block"
    assert serialize_value("display", Keyword("blocK")) == "block"
    assert str(GenericFamily("generic(KAI)")) == "generic(kai)"
    assert serialize_value("animation", Keyword("bacKwards")) == "backwards"
    assert serialize_value("voice-pitch", Dimension(10, "KHz"), options=opts_all) == "10kHz"

    for bad_display in ("bloc\u212a", "BLOC\u212a", "\u0130nline", "\u0130nherit"):
        with pytest.raises(StixisValidationError):
            serialize_value("display", bad_display)
        with pytest.raises(StixisValidationError):
            serialize_value("display", Keyword(bad_display))

    for target, bad_val in (
        ("color", "o\u212alab(0.5 0.1 0.1)"),
        ("transform", "s\u212aew(10deg)"),
        ("<generic-family>", "generic(\u212aai)"),
        ("<generic-family>", "generic(\u212ahmer-mul)"),
        ("animation-fill-mode", "bac\u212awards"),
    ):
        with pytest.raises(StixisValidationError):
            serialize_value(target, bad_val)

    for bad_generic in ("generic(\u212aai)", "generic(\u212ahmer-mul)"):
        with pytest.raises(StixisValidationError):
            serialize_value("font-family", Keyword(bad_generic))
        with pytest.raises(StixisValidationError):
            GenericFamily(bad_generic)

    with pytest.raises(StixisValidationError):
        serialize_value("voice-pitch", Dimension(10, "\u212aHz"), options=opts_all)

    assert serialize_value("animation", "bac\u212awards") == "bac\u212awards"
    assert serialize_value("animation", Keyword("bac\u212awards")) == "bac\u212awards"


def test_custom_property_and_substitution_preserve_function_casing() -> None:
    """Issue #150: custom property values and substitution-containing declarations preserve function casing."""
    assert canonicalize("--size", "--MyFunc(AbC)") == "--MyFunc(AbC)"
    assert serialize_value("--size", "--MyFunc(AbC)") == "--MyFunc(AbC)"
    assert (
        canonicalize("--size", "--Outer(--Inner(AbC), MyHelper(1px))")
        == "--Outer(--Inner(AbC), MyHelper(1px))"
    )
    assert (
        canonicalize("--size", "var(--Base, --MyFunc(--Inner(1px)))")
        == "var(--Base, --MyFunc(--Inner(1px)))"
    )
    assert canonicalize("--size", "RGB(1, 2, 3)") == "RGB(1, 2, 3)"
    assert canonicalize("--size", r"\2d\2d MyFunc(AbC)") == "--MyFunc(AbC)"

    assert canonicalize("transform", "s\u212aew(var(--angle))") == "s\u212aew(var(--angle))"
    assert serialize_value("transform", "s\u212aew(var(--angle))") == "s\u212aew(var(--angle))"
    assert canonicalize("width", "var(--x, --MyFunc(1px))") == "var(--x, --MyFunc(1px))"
    assert serialize_value("width", "var(--x, --MyFunc(1px))") == "var(--x, --MyFunc(1px))"
    assert (
        canonicalize("width", "calc(10px + var(--x, --MyFunc(2px)))")
        == "calc(10px + var(--x, --MyFunc(2px)))"
    )
    assert canonicalize("font-style", "--MyFunc(var(--s))") == "--MyFunc(var(--s))"
    assert serialize_value("font-style", "--MyFunc(var(--s))") == "--MyFunc(var(--s))"
    assert (
        canonicalize("color", "LCH(from var(--accent) l c calc(h + 180))")
        == "LCH(from var(--accent) l c calc(h + 180))"
    )

    assert canonicalize("@function/result", "--MyFunc(AbC)") == "--MyFunc(AbC)"
    assert canonicalize("@property/initial-value", "--MyFunc(AbC)") == "--MyFunc(AbC)"

    # Grammar-defined CSS functions without substitution still canonicalize to lowercase.
    assert canonicalize("color", "RGB(1, 2, 3)") == "rgb(1, 2, 3)"
    assert canonicalize("width", "CALC(10PX + 20PX)") == "calc(30px)"
    assert canonicalize("transform", "translateX(10px)") == "translatex(10px)"
    assert canonicalize("background-image", "LINEAR-GRADIENT(red, blue)") == (
        "linear-gradient(red, blue)"
    )


def test_substitution_contexts_across_properties_and_descriptors() -> None:
    """Issue #155: preserve pending-substitution on properties and env() on descriptors while rejecting disallowed descriptor substitutions."""
    # Valid pending-substitution property values (CSS Variables 1 §3 / CSS Values 5 #resolve-property).
    for prop, val in (
        ("width", "not-a-length var(--x)"),
        ("width", "calc(1px var(--op) 2px)"),
        ("width", "env(safe-area-inset-left, 0px)"),
        ("width", "attr(data-w px, 10px)"),
        ("width", "first-valid(10px, 20px)"),
        ("width", "inherit(--w, 10px)"),
        ("color", "LCH(from var(--accent) l c calc(h + 180))"),
        ("font-style", "var(--s)"),
        ("font-style", "env(fs)"),
        ("font-language-override", "var(--lang)"),
        ("font-language-override", "env(lang)"),
    ):
        assert canonicalize(prop, val) == val

    # Structured sequence path on properties vs descriptors vs non-property targets.
    assert serialize_value("border", (Px(1), "solid", "var(--c)")) == "1px solid var(--c)"
    assert serialize_value("@page/size", ("A4", "env(orient)")) == "A4 env(orient)"
    with pytest.raises(StixisValidationError):
        serialize_value("@page/size", ("A4", "var(--orient)"))
    with pytest.raises(StixisValidationError):
        serialize_value("<supports-condition>", ("not-a-supports-condition", "var(--x)"))

    # env() is permitted in any @at-rule descriptor (CSS Environment Variables 1 §2).
    for target, val, expected in (
        ("@font-face/font-weight", "env(foo)", "env(foo)"),
        ("@font-face/font-weight", "env(font-weight, 400)", "env(font-weight, 400)"),
        ("@font-face/font-style", "env(foo)", "env(foo)"),
        ("@font-face/font-language-override", "env(foo)", "env(foo)"),
        ("@font-face/unicode-range", "env(foo)", "env(foo)"),
        ("@font-face/unicode-range", r"e\6ev(foo)", "env(foo)"),
        ("@font-face/unicode-range", "env(foo, U+0041-005A)", "env(foo, U+41-5A)"),
        ("@font-face/unicode-range", "U+00FF, env(foo)", "U+FF, env(foo)"),
        (
            "@font-face/unicode-range",
            "U+3040-309F, env(extra, U+4??)",
            "U+3040-309F, env(extra, U+400-4FF)",
        ),
        ("@font-face/src", "env(foo)", "env(foo)"),
        ("@counter-style/system", "env(foo)", "env(foo)"),
    ):
        assert canonicalize(target, val) == expected

    assert serialize_value("@font-face/font-weight", "env(fw, 400)") == "env(fw, 400)"
    assert serialize_value("@font-face/font-style", "env(fs)") == "env(fs)"
    assert serialize_value("@font-face/unicode-range", "env(ur)") == "env(ur)"

    # Element-dependent substitution functions are rejected on typed descriptors (WPT variable-font-face-01/02).
    for target, bad in (
        ("@font-face/font-weight", "var(--w)"),
        ("@font-face/font-weight", "calc(100 + var(--w))"),
        ("@font-face/font-weight", "attr(data-w)"),
        ("@font-face/font-weight", "first-valid(400, 700)"),
        ("@font-face/font-weight", "inherit(--w)"),
        ("@font-face/font-style", "var(--s)"),
        ("@font-face/font-language-override", "var(--lang)"),
        ("@font-face/unicode-range", "var(--r)"),
        ("@font-face/src", "var(--src)"),
        ("@counter-style/system", "var(--sys)"),
    ):
        with pytest.raises(StixisValidationError):
            canonicalize(target, bad)

    # Generic <declaration-value>? descriptors accept all substitution functions via their grammar.
    for target in ("@function/result", "@property/initial-value"):
        for val in ("var(--x)", "env(foo)", "attr(data-v)", "first-valid(10px)", "inherit(--x)"):
            assert canonicalize(target, val) == val


def test_serialize_value_id_selector_and_nested_targets() -> None:
    """Issue #159: `serialize_value` enforces ID-hash rules on `<id-selector>` and nested targets without changing `<hex-color>`."""
    assert serialize_value("<id-selector>", "#id") == "#id"
    assert serialize_value("<id-selector>", "#MyID") == "#MyID"
    assert serialize_value("<id-selector>", r"#\31 23") == r"#\31 23"
    assert serialize_value("<id>", "#MyID") == "#MyID"
    assert serialize_value("<element()>", "element(#MyID)") == "element(#MyID)"
    assert serialize_value("background-image", "element(#MyID)") == "element(#MyID)"
    assert serialize_value("<supports-selector-fn>", "selector(#id.a)") == "selector(#id.a)"
    assert (
        serialize_value("<supports-condition>", "selector(#id.a) and (color: var(--x))")
        == "selector(#id.a) and (color: var(--x))"
    )
    assert (
        serialize_value("<supports-condition>", "(color: var(--x)) and selector(#id .a)")
        == "(color: var(--x)) and selector(#id .a)"
    )

    opts_all = SerializationOptions(min_engines=0)
    assert serialize_value("nav-up", "#MyID", options=opts_all) == "#MyID"
    assert serialize_value("nav-up", ("#MyID", "root"), options=opts_all) == "#MyID root"

    for target, bad in (
        ("<id-selector>", "#123"),
        ("<id-selector>", 123),
        ("<id-selector>", Keyword("#id")),
        ("<id>", "#123"),
        ("<element()>", "element(#123)"),
        ("background-image", "element(#123)"),
        ("<supports-selector-fn>", "selector(#123)"),
    ):
        with pytest.raises(StixisValidationError):
            serialize_value(target, bad)

    with pytest.raises(StixisValidationError):
        serialize_value("nav-up", ("#123", "root"), options=opts_all)

    # `<hex-color>` and color serialization remain unchanged.
    assert serialize_value("<hex-color>", "#123") == "#123"
    assert serialize_value("<hex-color>", "#AbC") == "#abc"
    assert serialize_value("color", "#123456") == "#123456"


def test_stixis_validation_error_pickle_roundtrip() -> None:
    import pickle

    default_err = StixisValidationError("font-weight", "<number [1,1000]>", 2000)
    custom_err = StixisValidationError("comment", "/* ... */", "bad */", "custom message")
    noted_err = StixisValidationError("color", "<color>", "bogus")
    noted_err.add_note("file.css:2")
    for err in (default_err, custom_err, noted_err):
        for proto in range(pickle.HIGHEST_PROTOCOL + 1):
            restored = pickle.loads(pickle.dumps(err, protocol=proto))
            assert type(restored) is StixisValidationError
            assert restored.target == err.target
            assert restored.expected_syntax == err.expected_syntax
            assert restored.invalid_value == err.invalid_value
            assert str(restored) == str(err)
            assert getattr(restored, "__notes__", None) == getattr(err, "__notes__", None)
