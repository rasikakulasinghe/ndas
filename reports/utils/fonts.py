"""
Fonts of the PDF reports.

Helvetica has no Sinhala or Tamil letters, so the reports use the Noto fonts in
reports/fonts (SIL Open Font License, see OFL.txt there). uharfbuzz joins the
letters and places the vowel signs.
"""
import os
import re
from xml.sax.saxutils import escape

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

_FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'fonts')

BASE = 'NotoSans'
BASE_BOLD = 'NotoSans-Bold'
# Tried in this order for a word that the base font cannot print
_FALLBACKS = ('NotoSansSinhala', 'NotoSansTamil', 'NotoSansMath')
_WITHOUT_BOLD = ('NotoSansMath',)

# Zero-width (non-)joiners steer the joining of letters and print nothing
_JOINERS = {0x200C, 0x200D}
# Control characters, except tab and line breaks
_CONTROL_RE = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def register_fonts():
    """Make the fonts known to ReportLab. Safe to call again."""
    if BASE in pdfmetrics.getRegisteredFontNames():
        return
    # The base font goes last: its name says that the others are there too.
    for name in (*_FALLBACKS, BASE):
        bold = name if name in _WITHOUT_BOLD else f'{name}-Bold'
        regular_font = TTFont(name, os.path.join(_FONT_DIR, f'{name}-Regular.ttf'))
        if bold != name:
            pdfmetrics.registerFont(TTFont(bold, os.path.join(_FONT_DIR, f'{bold}.ttf')))
        pdfmetrics.registerFont(regular_font)
        pdfmetrics.registerFontFamily(name, normal=name, bold=bold, italic=name, boldItalic=bold)


def _covers(font_name, char):
    code = ord(char)
    return code in _JOINERS or code in pdfmetrics.getFont(font_name).face.charToGlyph


def _runs(word):
    """[(font name, text)] for one word: a single font if any has all its letters."""
    for font_name in (BASE, *_FALLBACKS):
        if all(_covers(font_name, char) for char in word):
            return [(font_name, word)]
    runs = []
    for char in word:
        current = runs[-1][0] if runs else None
        if current and _covers(current, char):
            font_name = current
        else:
            font_name = next((f for f in (BASE, *_FALLBACKS) if _covers(f, char)), current or BASE)
        if font_name == current:
            runs[-1] = (font_name, runs[-1][1] + char)
        else:
            runs.append((font_name, char))
    return runs


def markup(text, bold=False):
    """
    (Paragraph markup, needs shaping) for plain text.

    Everything is escaped. ReportLab shapes a word with the font of its first
    letter only, so the parts of a word that needs two fonts get a space between.
    """
    register_fonts()
    text = _CONTROL_RE.sub('', str(text)).replace('\r\n', '\n').replace('\r', '\n')
    parts = []
    shaping = False
    for piece in re.split(r'(\s+)', text):
        if not piece or piece.isspace():
            parts.append(piece.replace('\n', '<br/>'))
            continue
        words = []
        for font_name, run in _runs(piece):
            if font_name == BASE:
                words.append(escape(run))
            else:
                shaping = True
                if bold and font_name not in _WITHOUT_BOLD:
                    font_name += '-Bold'
                words.append(f'<font name="{font_name}">{escape(run)}</font>')
        parts.append(' '.join(words))
    return ''.join(parts), shaping
