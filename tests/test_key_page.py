"""The chart with its substitutes listed in front."""
import io

from pypdf import PdfReader

from floss_matcher import library
from test_library import GRID, KEY, chart_pdf


def test_the_exported_pdf_lists_the_substitutes_and_keeps_the_chart(tmp_path):
    chart_pdf(tmp_path / "fox.pdf", [KEY, GRID])
    meta = library.add_pattern(tmp_path / "fox.pdf", tmp_path / "patterns")
    rows = [{"key": "DMC 310", "use": "DMC 666 (x)", "name": "Red", "colour": "#cc0000", "symbol": "A"},
            {"key": "DMC 1", "use": "DMC 1", "colour": "javascript:"}, "rubbish"]
    name, data = library.export_with_key(tmp_path / "patterns", meta["id"], rows)
    pages = PdfReader(io.BytesIO(data)).pages
    assert name == "fox (substitutes).pdf" and len(pages) == 3
    first = pages[0].extract_text()
    assert "DMC 310" in first and "DMC 666 (x)" in first
    assert pages[1].extract_text() == PdfReader(tmp_path / "fox.pdf").pages[0].extract_text()
