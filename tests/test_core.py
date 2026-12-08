"""Tests that don't need a phone or any game image (synthetic pictures only)."""

import numpy as np
from PIL import Image, ImageDraw

from ross_tcgp import counts, grid
from ross_tcgp.collection import build_snapshot, diff
from ross_tcgp.data import Card
from ross_tcgp.fingerprint import Index, fingerprint
from ross_tcgp.scan import Entry, merge

BG = (228, 237, 245)  # the game's pale blue page background


def fake_page(rows=3, top=300, w=1080, h=2340):
    """A screenshot-like image: 3 columns of coloured 'cards' on the background."""
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    cw, gap, left = 316, 16, 49
    ch = round(cw * grid.CARD_RATIO)
    rng = np.random.default_rng(0)
    for r in range(rows):
        for c in range(3):
            x0, y0 = left + c * (cw + gap), top + r * (ch + gap)
            d.rectangle((x0, y0, x0 + cw - 1, y0 + ch - 1), fill=tuple(int(v) for v in rng.integers(0, 150, 3)))
    return img, cw, ch


def test_grid_finds_full_cards_only():
    img, cw, ch = fake_page(rows=4, top=900)  # 4th row runs off the bottom
    slots = grid.find_slots(img)
    assert len(slots) == 9
    assert all(abs(s.width - cw) <= 2 and abs(s.height - ch) <= 2 for s in slots)
    assert [s.col for s in slots[:3]] == [0, 1, 2]


def test_fingerprint_matches_itself():
    cards = [Image.new("RGB", (208, 290), c) for c in [(200, 30, 30), (30, 200, 30), (30, 30, 200)]]
    for im, color in zip(cards, [(0, 0, 0), (255, 255, 255), (0, 0, 0)]):
        ImageDraw.Draw(im).ellipse((40, 40, 160, 200), fill=color)
    index = Index(["a", "b", "c"], np.stack([fingerprint(c) for c in cards]))
    match = index.match(cards[1].resize((316, 440)))
    assert match.card_id == "b" and match.score > 0.99


def test_digit_split():
    mask = np.zeros((20, 40), bool)
    mask[3:17, 8:13] = True  # a "1"
    mask[3:17, 20:29] = True  # another glyph
    assert len(counts.glyphs(mask)) == 2


def e(cid, n=1):
    return Entry(cid, n, 1.0, 0.5)


def test_merge_uses_shared_rows():
    acc = [[e("a"), e("b"), e("c")], [e("d"), e("e"), e("f")]]
    page = [[e("d"), e("e"), e("f")], [e("g"), e("h"), e("i")]]
    assert merge(acc, page) == 1
    assert [x.card_id for x in acc[-1]] == ["g", "h", "i"]
    assert merge(acc, [[e("x"), e("y"), e("z")]]) is None  # no overlap


def test_snapshot_and_diff():
    cards = {"A1-001": Card("A1", 1, "Bulbasaur", "C"), "A1-002": Card("A1", 2, "Ivysaur", "U")}
    old = build_snapshot([e("A1-001", 1)], cards, "full")
    new = build_snapshot([e("A1-001", 2), e("A1-002", 1)], cards, "full")
    assert new["total"] == 3
    changes = {c.id: (c.before, c.after) for c in diff(old, new)}
    assert changes == {"A1-001": (1, 2), "A1-002": (0, 1)}
    quick = build_snapshot([e("A1-002", 2)], cards, "quick", base=new)
    assert quick["total"] == 4  # Bulbasaur kept from the base snapshot


class FakeDevice:
    """A phone stuck on a screen without the card grid (e.g. a battle)."""

    def __init__(self):
        self.commands = []

    def screenshot(self):
        return Image.new("RGB", (1080, 2340), (20, 30, 90))

    def shell(self, command):
        self.commands.append(command)
        return ""

    def drag(self, *args, **kwargs):
        self.commands.append(("drag", args))


def test_scan_never_touches_another_screen():
    from ross_tcgp.scan import scan

    device = FakeDevice()
    index = Index(["a"], np.stack([fingerprint(Image.new("RGB", (208, 290), (1, 2, 3)))]))
    result = scan(device, index)
    assert device.commands == []
    assert not result.entries() and "My Cards" in result.stopped_because


def test_export_packprophet():
    from ross_tcgp.export import to_packprophet

    snap = {"cards": [
        {"id": "A1-096", "set": "A1", "number": 96, "name": "Pikachu ex", "rarity": "RR", "count": 2},
        {"id": "A1-001", "set": "A1", "number": 1, "name": "Bulbasaur", "rarity": "C", "count": 0},
    ]}
    lines = to_packprophet(snap).splitlines()
    assert lines == ["set,number,card_id,name,rarity,quantity", "A1,96,A1-96,Pikachu ex,RR,2"]


def test_export_tcg_tracker():
    from ross_tcgp.export import to_tcg_tracker, tracker_id

    assert tracker_id("A1-096") == "A1-96"
    assert tracker_id("PROMO-A-001") == "P-A-1"
    assert tracker_id("SP1--1") == "SP1--1"
    tracker = [
        {"card_id": "A1-1", "internal_id": 65600, "name": "Bulbasaur"},
        {"card_id": "A4b-1", "internal_id": 65600, "name": "Bulbasaur"},  # reprint: same id
        {"card_id": "P-A-1", "internal_id": 7, "name": "Potion"},
        {"card_id": "A1-2", "internal_id": 8, "name": "Ivysaur"},
    ]
    snap = {"cards": [
        {"id": "A1-001", "count": 3, "reprints": ["A4b-001"]},
        {"id": "PROMO-A-001", "count": 1},
        {"id": "SP1--1", "count": 1},
    ]}
    text, unknown = to_tcg_tracker(snap, tracker)
    rows = [r.split(",") for r in text.splitlines()[1:]]
    owned = {r[0]: (r[3], r[7]) for r in rows}
    assert owned == {"A1-1": ("3", "TRUE"), "A4b-1": ("3", "TRUE"), "P-A-1": ("1", "TRUE"), "A1-2": ("0", "FALSE")}
    assert unknown == ["SP1--1"]


def test_rows_behind_detects_a_jump_back():
    from ross_tcgp.scan import _rows_behind

    acc = [[e("a")], [e("b")], [e("c")], [e("d")]]
    assert _rows_behind(acc, [[e("b")], [e("c")]]) == 2
    assert _rows_behind(acc, [[e("z")]]) == 0


def test_merge_tolerates_unreadable_counts():
    acc = [[e("a"), e("b"), e("c")], [Entry("d", None, 1, .5), Entry("e", None, 1, .5), e("f", 4)]]
    page = [[e("d", 5), e("e", 8), e("f", 4)], [e("g"), e("h"), e("i")]]
    assert merge(acc, page) == 1
    assert [x.count for x in acc[1]] == [5, 8, 4]
