from pillowcase.config import load_settings
from pillowcase.profiles import Profile, match_profile, resolve


def s(**kw):
    return load_settings({}, overrides=kw)


def test_first_match_wins():
    profiles = [Profile(match="*.jpg", quality=10),
                Profile(match="*", quality=20)]
    assert match_profile("a.jpg", profiles).quality == 10


def test_no_match_returns_none():
    assert match_profile("a.jpg", [Profile(match="*.png")]) is None


def test_match_is_against_the_relative_posix_path():
    profiles = [Profile(match="thumbnails/*", quality=65)]
    assert match_profile("thumbnails/a.jpg", profiles) is not None
    assert match_profile("other/a.jpg", profiles) is None


def test_profile_overrides_settings():
    eff = resolve(s(quality=82), Profile(match="*", quality=90))
    assert eff.quality == 90


def test_unset_profile_field_falls_back_to_settings():
    eff = resolve(s(quality=82), Profile(match="*"))
    assert eff.quality == 82


def test_defaults_without_profile():
    eff = resolve(s(), None)
    assert eff.widths == ["original"]
    assert eff.formats == ["original"]
    assert eff.filename == "{stem}{width_suffix}.{ext}"


def test_resize_gate_collapses_widths():
    """Documented: resize=false collapses widths regardless of the profile."""
    eff = resolve(s(), Profile(match="*", widths=[400, 800], resize=False))
    assert eff.widths == ["original"]


def test_convert_gate_collapses_formats():
    eff = resolve(s(), Profile(match="*", formats=["webp"], convert=False))
    assert eff.formats == ["original"]


def test_settings_level_gate_applies():
    eff = resolve(s(resize=False), Profile(match="*", widths=[400]))
    assert eff.widths == ["original"]


def test_profile_gate_beats_settings_gate():
    eff = resolve(s(resize=False), Profile(match="*", widths=[400], resize=True))
    assert eff.widths == [400]
