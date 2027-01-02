"""The pages open in English and switch to Arabic from the button in the corner."""
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "public"


def test_both_pages_load_the_layer():
    for page in ("index.html", "case-study.html"):
        html = (PUBLIC / page).read_text(encoding="utf-8")
        assert '<script src="/static/lang.js"></script>' in html, page


def test_the_layer_carries_the_switch_and_the_words():
    js = (PUBLIC / "static" / "lang.js").read_text(encoding="utf-8")
    assert "lang-toggle" in js
    assert "mizan_lang" in js
    assert "الفروق حسب النوع" in js
    assert "Bank fee deducted" in js
