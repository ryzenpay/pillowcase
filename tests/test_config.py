import pytest

from pillowcase.config import Settings, load_profiles, load_settings
from pillowcase.errors import ConfigError


def test_defaults():
    s = load_settings({})
    assert str(s.input) == "/input"
    assert str(s.output) == "/output"
    assert s.quality == 82
    assert s.strip_metadata is False
    assert s.reencode is True
    assert s.jobs >= 1


@pytest.mark.parametrize("raw,expected", [
    ("true", True), ("TRUE", True), ("  True  ", True),
    ("false", False), ("FALSE", False), ("  false  ", False),
])
def test_bool_parsing_accepted(raw, expected):
    assert load_settings({"PILLOWCASE_STRIP_METADATA": raw}).strip_metadata is expected


@pytest.mark.parametrize("raw", ["no", "yes", "1", "0", "", "on", "off", "ture"])
def test_bool_parsing_rejects_invalid(raw):
    with pytest.raises(ConfigError, match="PILLOWCASE_STRIP_METADATA"):
        load_settings({"PILLOWCASE_STRIP_METADATA": raw})


@pytest.mark.parametrize("raw", ["abc", "", "82.5", "-1", "0", "101"])
def test_bad_quality_raises_config_error_not_valueerror(raw):
    with pytest.raises(ConfigError, match="PILLOWCASE_QUALITY"):
        load_settings({"PILLOWCASE_QUALITY": raw})


def test_quality_bounds_are_inclusive():
    assert load_settings({"PILLOWCASE_QUALITY": "1"}).quality == 1
    assert load_settings({"PILLOWCASE_QUALITY": "100"}).quality == 100


def test_overrides_beat_env():
    s = load_settings({"PILLOWCASE_QUALITY": "50"}, overrides={"quality": 90})
    assert s.quality == 90


def test_override_quality_validated():
    with pytest.raises(ConfigError, match="override.*quality"):
        load_settings({}, overrides={"quality": 999})


def test_override_jobs_validated():
    with pytest.raises(ConfigError, match="override.*jobs"):
        load_settings({}, overrides={"jobs": 0})


def test_override_max_pixels_validated():
    with pytest.raises(ConfigError, match="override.*max_pixels"):
        load_settings({}, overrides={"max_pixels": -1})


def test_override_bool_validated():
    with pytest.raises(ConfigError, match="override.*reencode"):
        load_settings({}, overrides={"reencode": "yes"})


def test_unknown_override_key_rejected():
    with pytest.raises(ConfigError, match="unknown override key"):
        load_settings({}, overrides={"nonexistent_key": 42})


def test_missing_config_file_is_not_an_error(tmp_path):
    assert load_profiles(tmp_path / "nope.yml") == []


def test_non_mapping_root(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text("- just\n- a list\n")
    with pytest.raises(ConfigError, match="must be a mapping"):
        load_profiles(p)


def test_unknown_key(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text('profiles:\n  - match: "*"\n    qualtiy: 80\n')
    with pytest.raises(ConfigError, match="unknown keys"):
        load_profiles(p)


def test_missing_match(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text("profiles:\n  - quality: 80\n")
    with pytest.raises(ConfigError, match="missing required 'match'"):
        load_profiles(p)


def test_string_widths_rejected(tmp_path):
    """widths: "800" would silently become ['8','0','0']."""
    p = tmp_path / "c.yml"
    p.write_text('profiles:\n  - match: "*"\n    widths: "800"\n')
    with pytest.raises(ConfigError, match="'widths'.*must be a list"):
        load_profiles(p)


def test_bad_width_entry_rejected(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text('profiles:\n  - match: "*"\n    widths: [800, "huge"]\n')
    with pytest.raises(ConfigError, match="widths"):
        load_profiles(p)


def test_profile_quality_bounds(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text('profiles:\n  - match: "*"\n    quality: 900\n')
    with pytest.raises(ConfigError, match="quality"):
        load_profiles(p)


def test_bad_bool_type(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text('profiles:\n  - match: "*"\n    strip_metadata: "yes please"\n')
    with pytest.raises(ConfigError, match="strip_metadata"):
        load_profiles(p)


def test_error_names_the_profile_index(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text('profiles:\n  - match: "a"\n  - match: "b"\n    quality: 900\n')
    with pytest.raises(ConfigError, match="profile #2"):
        load_profiles(p)


def test_valid_profile_loads(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text(
        'profiles:\n  - match: "*.hero.*"\n    quality: 90\n'
        '    widths: [800, original]\n    formats: [webp]\n'
    )
    got = load_profiles(p)
    assert len(got) == 1
    assert got[0].widths == [800, "original"]


def test_unknown_top_level_key_rejected(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text('profile:\n  - match: "*"\n')
    with pytest.raises(ConfigError, match="unknown top-level keys"):
        load_profiles(p)


def test_empty_profiles_key_is_valid(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text("profiles:\n")
    assert load_profiles(p) == []


@pytest.mark.parametrize("raw", ["match: null", 'match: ""'])
def test_empty_or_null_match_rejected(tmp_path, raw):
    p = tmp_path / "c.yml"
    p.write_text(f"profiles:\n  - {raw}\n")
    with pytest.raises(ConfigError, match="match"):
        load_profiles(p)


def test_empty_widths_rejected(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text('profiles:\n  - match: "*"\n    widths: []\n')
    with pytest.raises(ConfigError, match="'widths'.*non-empty list"):
        load_profiles(p)


def test_empty_formats_rejected(tmp_path):
    p = tmp_path / "c.yml"
    p.write_text('profiles:\n  - match: "*"\n    formats: []\n')
    with pytest.raises(ConfigError, match="'formats'.*non-empty list"):
        load_profiles(p)
