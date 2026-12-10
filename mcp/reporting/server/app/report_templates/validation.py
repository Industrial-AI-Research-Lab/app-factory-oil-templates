"""Validate untrusted templates before writing any output."""
import re
from html.parser import HTMLParser

from jinja2 import StrictUndefined, meta
from jinja2.exceptions import SecurityError, TemplateError, UndefinedError
from jinja2.sandbox import SandboxedEnvironment
from tinycss2 import parse_component_value_list

from app.errors import ReportError

# Image functions can load string URLs without a nested url() token.
_CSS_RESOURCE_FUNCTIONS = frozenset(
    {"url", "src", "image", "image-set", "-webkit-image-set", "expression"}
)


class _ResourceGuard(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.style = False

    def handle_starttag(self, tag, attrs):
        # A UTF-8 charset declaration does not fetch anything. Other meta
        # variants (including refresh) stay blocked.
        if tag.lower() == "meta":
            normalized = [(key.lower(), (value or "").strip().lower()) for key, value in attrs]
            if normalized == [("charset", "utf-8")]:
                return
            raise ReportError("TEMPLATE_EXTERNAL_RESOURCE", "validate", {})
        if tag.lower() in ("script", "iframe", "object", "embed", "link", "base"):
            raise ReportError("TEMPLATE_EXTERNAL_RESOURCE", "validate", {})
        for key, value in attrs:
            key = key.lower()
            value = value or ""
            if key.startswith("on") or key in ("srcdoc",):
                raise ReportError("TEMPLATE_EXTERNAL_RESOURCE", "validate", {})
            if key in ("src", "href", "poster", "background", "action", "formaction", "xlink:href", "srcset"):
                if key == "src" and tag.lower() == "img" and re.fullmatch(r"data:image/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+", value, flags=re.I):
                    continue
                if key == "href" and value.startswith("#"):
                    continue
                raise ReportError("TEMPLATE_EXTERNAL_RESOURCE", "validate", {})
            if key == "style":
                verify_css(value)
        if tag.lower() == "style":
            self.style = True

    def handle_startendtag(self, tag, attrs):
        # HTML5 keeps <style/> open; HTMLParser's default would skip its CSS.
        if tag.lower() == "style":
            raise ReportError("TEMPLATE_EXTERNAL_RESOURCE", "validate", {})
        super().handle_startendtag(tag, attrs)

    def handle_endtag(self, tag):
        if tag.lower() == "style":
            self.style = False

    def handle_data(self, data):
        if self.style:
            verify_css(data)


def verify_css(css):
    pending = parse_component_value_list(css, skip_comments=True)
    while pending:
        token = pending.pop()
        if token.type in ("url", "error"):
            raise ReportError("TEMPLATE_EXTERNAL_RESOURCE", "validate", {})
        if token.type == "at-keyword" and token.lower_value == "import":
            raise ReportError("TEMPLATE_EXTERNAL_RESOURCE", "validate", {})
        if token.type == "function":
            if token.lower_name in _CSS_RESOURCE_FUNCTIONS:
                raise ReportError("TEMPLATE_EXTERNAL_RESOURCE", "validate", {})
            pending.extend(token.arguments)
        elif token.type in ("{} block", "() block", "[] block"):
            pending.extend(token.content)


def verify_html(html):
    parser = _ResourceGuard()
    parser.feed(html)
    parser.close()


def environment():
    return SandboxedEnvironment(autoescape=True, undefined=StrictUndefined, loader=None)


def missing_field(error):
    message = str(error)
    match = re.search(r"'([^']+)' is undefined", message) or re.search(r"has no attribute '([^']+)'", message)
    return match.group(1) if match else "unknown"


def render_html(template_source, data):
    try:
        env = environment()
        parsed = env.parse(template_source)
        referenced = meta.find_undeclared_variables(parsed)
        missing = referenced - data.keys()
        if missing:
            raise ReportError("TEMPLATE_VARIABLE_MISSING", "render", {"field": sorted(missing)[0]})
        template = env.from_string(template_source)
        # Check both original and rendered markup: variables cannot create markup under autoescape.
        verify_html(template_source)
        result = template.render(**data)
        verify_html(result)
        return result
    except ReportError:
        raise
    except UndefinedError as exc:
        raise ReportError("TEMPLATE_VARIABLE_MISSING", "render", {"field": missing_field(exc)}) from None
    except (SecurityError, TemplateError, ValueError, TypeError) as exc:
        raise ReportError("TEMPLATE_INVALID", "validate", {"line": getattr(exc, "lineno", None)}) from None
