"""
CSP regression guard (ADV-16).

CSP_SCRIPT_SRC is 'self' plus nonces, so the browser silently drops inline
<script> tags without a nonce, on*= handler attributes and javascript: URLs.
These tests scan every project template and static/js for those patterns.
"""
import re
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.test import SimpleTestCase

SCRIPT_TAG = re.compile(
    r"""<script(?=[\s/>])(?:\{\{.*?\}\}|\{%.*?%\}|"[^"]*"|'[^']*'|[^>"'{]|\{)*>""",
    re.IGNORECASE,
)
SRC_ATTR = re.compile(r"\ssrc\s*=", re.IGNORECASE)
NONCE_ATTR = re.compile(r"""\snonce\s*=\s*["']\{\{\s*request\.csp_nonce\s*\}\}["']""")
# Any opening tag, including one written inside a JS string.
HTML_TAG = re.compile(
    r"""<[a-z][\w:-]*(?=[\s/>{])(?:\{\{.*?\}\}|\{%.*?%\}|"[^"]*"|'[^']*'|[^<>"'{]|\{(?![{%]))*>""",
    re.IGNORECASE,
)
TEMPLATE_SYNTAX = re.compile(r"\{\{.*?\}\}|\{%.*?%\}")
# One attribute: its name, then an optional value that is consumed with it, so
# text inside a value is never read as a name. \\? allows JS-escaped quotes.
ATTRIBUTE = re.compile(
    r"""([^\s"'<>/=\\]+)(?:\s*=\s*(?:\\?"[^"]*"|\\?'[^']*'|[^\s"'>]+))?"""
)
HANDLER_NAME = re.compile(r"on[a-z]+", re.IGNORECASE)
JAVASCRIPT_URL = re.compile(r"""["'=]\s*javascript:""", re.IGNORECASE)


def find_blocked_patterns(source):
    """Return (line_number, description) for each CSP-blocked construct."""
    found = []

    def add(match, description):
        found.append((source.count("\n", 0, match.start()) + 1, description))

    for match in SCRIPT_TAG.finditer(source):
        tag = match.group()
        if not SRC_ATTR.search(tag) and not NONCE_ATTR.search(tag):
            add(match, "inline <script> without nonce")
    for match in HTML_TAG.finditer(source):
        tag = TEMPLATE_SYNTAX.sub(" ", match.group())
        for attribute in ATTRIBUTE.finditer(tag):
            if HANDLER_NAME.fullmatch(attribute.group(1)):
                add(match, "inline event handler")
    for match in JAVASCRIPT_URL.finditer(source):
        add(match, "javascript: URL")
    return found


def project_files():
    base_dir = Path(settings.BASE_DIR)
    template_dirs = [Path(d) for engine in settings.TEMPLATES for d in engine["DIRS"]]
    for app in apps.get_app_configs():
        app_path = Path(app.path)
        # Third-party apps live in site-packages, possibly inside BASE_DIR/venv.
        if app_path.parent == base_dir:
            template_dirs.append(app_path / "templates")

    files = set()
    for directory in template_dirs:
        files.update(directory.rglob("*.html"))
    files.update((base_dir / "static" / "js").rglob("*.js"))
    return sorted(files)


class CSPTemplateScanTests(SimpleTestCase):
    def test_templates_and_static_js_have_no_csp_blocked_patterns(self):
        files = project_files()
        base_dir = Path(settings.BASE_DIR)
        scanned = {f.relative_to(base_dir).as_posix() for f in files}
        # Guard against a vacuous pass if the discovery above breaks.
        for expected in (
            "templates/src/base.html",
            "backup/templates/backup/create.html",
            "reports/templates/reports/history.html",
            "static/js/manager.js",
        ):
            self.assertIn(expected, scanned)

        problems = [
            f"{path.relative_to(base_dir).as_posix()}:{line}: {description}"
            for path in files
            for line, description in find_blocked_patterns(path.read_text(encoding="utf-8"))
        ]
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_scanner_detects_blocked_patterns(self):
        for source in (
            "<script>go()</script>",
            '<script type="text/javascript">go()</script>',
            '<script nonce="abc">go()</script>',
            '<button onclick="go()">',
            "<select onchange=go(this)>",
            "<button onclick = go()>",
            "<select onchange =go(this)>",
            'el.innerHTML = `<button onclick="go()">`;',
            '<a href="javascript:history.back()">',
        ):
            with self.subTest(source=source):
                self.assertEqual(len(find_blocked_patterns(source)), 1)

    def test_scanner_allows_csp_safe_code(self):
        for source in (
            '<script nonce="{{ request.csp_nonce }}">go()</script>',
            "<script src=\"{% static 'js/main.js' %}\" defer></script>",
            '<a href="#" data-action="back">',
            "img.onerror = function () {}; if (el.onclick === null) {}",
            'const onlyOne = "x";',
            '<a href="/list/?online=1">',
        ):
            with self.subTest(source=source):
                self.assertEqual(find_blocked_patterns(source), [])
