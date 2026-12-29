"""PEP 750 `Template` (`t"..."`) comment-only CSS rendering."""

from string.templatelib import Interpolation, Template, convert
from typing import Any

from stixis._syntax.serialize import serialize_string, serialize_url
from stixis.options import DEFAULT_OPTIONS, SerializationOptions
from stixis.values import LocalFont, Url


def _format_template_value(
    val: Any,
    format_spec: str,
    *,
    options: SerializationOptions,
) -> str:
    if format_spec:
        return format(val, format_spec)
    if isinstance(val, Url) and type(val).__str__ is Url.__str__:
        return serialize_url(val, options=options)
    if isinstance(val, LocalFont) and type(val).__str__ is LocalFont.__str__:
        return f"local({serialize_string(val.family, options=options)})"
    return str(val)


def render_css_template(
    tpl: Template,
    *,
    options: SerializationOptions = DEFAULT_OPTIONS,
) -> str:
    """Render a PEP 750 `Template` (`t"..."`) for CSS comments, sanitizing newlines and `*/`."""
    out: list[str] = []
    for item in tpl:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, Interpolation):
            val = convert(item.value, item.conversion)
            text = _format_template_value(val, item.format_spec, options=options)
            cleaned = (
                text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").replace("\f", " ")
            )
            while "*/" in cleaned:
                cleaned = cleaned.replace("*/", "* /")
            out.append(cleaned)

    return "".join(out)
