import pytest

from c9data.patch import canonical_patch, parse_patch


@pytest.mark.parametrize(
    "raw,want",
    [
        ("15.1", "15.1"),
        ("15.01", "15.1"),
        ("25.S1.1", "15.1"),
        ("25.S2.12", "15.12"),
        ("25.05", "15.5"),
        ("25.20", "15.20"),
        ("26.20", "16.20"),
        ("26.S1.3", "16.3"),
        ("16.23", "16.23"),
        (" 15.10 ", "15.10"),
    ],
)
def test_forms(raw, want):
    assert canonical_patch(raw) == want


def test_parts():
    p = parse_patch("25.S1.2")
    assert (p.canonical, p.major, p.minor) == ("15.2", 15, 2)


@pytest.mark.parametrize("raw", [None, "", "  "])
def test_empty_is_none(raw):
    assert parse_patch(raw) is None


@pytest.mark.parametrize("raw", ["latest", "15", "15.1.2", "abc", "25.X1.1", "1.2.3.4"])
def test_unknown_raises(raw):
    with pytest.raises(ValueError):
        parse_patch(raw)


def _inputs():
    for a in range(100):
        for b in range(100):
            yield f"{a}.{b}"
            yield f"{a:02d}.{b:02d}"
            yield f"{a:02d}.S1.{b}"


def test_canonical_is_a_fixed_point():
    seen = 0
    for raw in _inputs():
        try:
            once = canonical_patch(raw)
        except ValueError:
            continue
        seen += 1
        assert canonical_patch(once) == once, raw
    assert seen > 1000


def test_non_ascii_digits_rejected():
    with pytest.raises(ValueError):
        parse_patch("１５.１")
