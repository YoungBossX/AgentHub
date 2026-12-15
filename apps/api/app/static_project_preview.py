"""Render a structural HTML preview with no user attributes, styles or active content."""

from html import escape
from html.parser import HTMLParser


ELEMENTS = frozenset("""
    main section article header footer address nav aside div span p hr br ul ol li dl dt dd
    h1 h2 h3 h4 h5 h6 pre code blockquote small b i u em strong mark s sub sup label button
    details summary table caption thead tbody tfoot tr th td figure figcaption
""".split())
OMIT = {"script", "style", "title", "template", "noscript", "iframe"}
HEADER = """<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<style>body{font:14px/1.5 system-ui;padding:1em;overflow-wrap:anywhere}table{border-collapse:collapse}
td,th{padding:.4em;border:1px solid #ccc}pre{white-space:pre-wrap}</style>"""


class _Structure(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = [HEADER]
        self.hidden = None

    def handle_starttag(self, tag, attrs):
        if not self.hidden:
            if tag in OMIT:
                self.hidden = tag
            elif tag in ELEMENTS:
                self.parts.append(f"<{tag}>")

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = None
        elif not self.hidden and tag in ELEMENTS:
            self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(escape(data))


def static_preview(html):
    parser = _Structure()
    parser.feed(html)
    parser.close()
    return "".join(parser.parts)
