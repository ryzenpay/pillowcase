from pathlib import Path

import pytest

from pillowcase.errors import ConfigError
from pillowcase.naming import CollisionRegistry, render

VALUES = {"stem": "photo", "ext": "webp", "width": 800,
          "height": 600, "width_suffix": "-600x800"}


def test_renders_tokens():
    assert render("{stem}{width_suffix}.{ext}", VALUES) == "photo-600x800.webp"


@pytest.mark.parametrize("template", [
    "/etc/cron.d/{stem}",           # absolute — escapes output entirely
    "/tmp/PWNED-{stem}.{ext}",      # the verified exploit
    "../../{stem}.{ext}",           # parent traversal
    "..",                           # bare parent
    "sub/{stem}.{ext}",             # separator
    "sub\\{stem}.{ext}",            # windows separator
    "D:{stem}.{ext}",               # windows drive-relative (no separator)
])
def test_rejects_paths_that_escape_the_output_dir(template):
    with pytest.raises(ConfigError, match="must be a plain filename"):
        render(template, VALUES)


def test_rejects_unknown_token():
    with pytest.raises(ConfigError, match="unknown token"):
        render("{nope}.{ext}", VALUES)


@pytest.mark.parametrize("template", [
    "{stem.__class__}.{ext}",
    "{stem[0]}.{ext}",
])
def test_rejects_attribute_or_index_access_in_template(template):
    with pytest.raises(ConfigError, match="unknown token"):
        render(template, VALUES)


@pytest.mark.parametrize("template", [
    "{stem-{width}.{ext}",
    "{width:invalid}.{ext}",
])
def test_rejects_malformed_template_as_config_error(template):
    with pytest.raises(ConfigError, match="invalid filename template"):
        render(template, VALUES)


def test_rejects_empty_result():
    with pytest.raises(ConfigError, match="must be a plain filename"):
        render("", VALUES)


def test_registry_allows_distinct_paths():
    reg = CollisionRegistry()
    assert reg.reserve(Path("/out/a.jpg"), Path("/in/a.jpg")) is True
    assert reg.reserve(Path("/out/b.jpg"), Path("/in/b.jpg")) is True
    assert reg.conflicts == []


def test_registry_records_collision_without_raising():
    reg = CollisionRegistry()
    reg.reserve(Path("/out/a.jpg"), Path("/in/one.jpg"))
    assert reg.reserve(Path("/out/a.jpg"), Path("/in/two.jpg")) is False
    assert len(reg.conflicts) == 1
    assert "/out/a.jpg" in reg.conflicts[0]
    assert "one.jpg" in reg.conflicts[0]
    assert "two.jpg" in reg.conflicts[0]


def test_registry_collects_all_conflicts():
    """Report every collision at once, not just the first."""
    reg = CollisionRegistry()
    for src in ("one", "two", "three"):
        reg.reserve(Path("/out/a.jpg"), Path(f"/in/{src}.jpg"))
    assert len(reg.conflicts) == 2
