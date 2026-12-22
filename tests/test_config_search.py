"""The search up for a project config remembers folders that hold none (config_loaders._NO_CONFIG)."""
import os
import pathlib
import time

import pytest

from ymprint.config import config_loaders
from ymprint.config.config_loaders import locate_config_file

HOUR_AGO = time.time() - 3600


@pytest.fixture
def listed(monkeypatch):
    """The folders globbed for a config, in order; the memo starts empty."""
    monkeypatch.setattr(config_loaders, "_NO_CONFIG", {})
    seen: list[pathlib.Path] = []
    glob = pathlib.Path.glob

    def counting(self, pattern, *args, **kwargs):
        if pattern == "*.ymprint.yml":
            seen.append(self)
        return glob(self, pattern, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "glob", counting)
    return seen


def settle(*folders: pathlib.Path, at: float = HOUR_AGO) -> None:
    for f in folders:
        os.utime(f, (at, at))


def test_a_folder_without_a_config_is_listed_once(tmp_path, listed):
    doc = tmp_path / "shared" / "projects" / "job"
    doc.mkdir(parents=True)
    settle(doc, doc.parent, doc.parent.parent)
    assert locate_config_file(doc) is None
    first = len(listed)
    assert locate_config_file(doc) is None
    # Only folders the memo can't vouch for (above tmp_path, which pytest may have just made) are listed again.
    again = listed[first:]
    assert doc not in again and doc.parent not in again and doc.parent.parent not in again


def test_a_config_added_later_is_found(tmp_path, listed):
    doc = tmp_path / "job" / "notes"
    doc.mkdir(parents=True)
    settle(doc, doc.parent)
    assert locate_config_file(doc) is None
    config = doc.parent / "job.ymprint.yml"
    config.write_text("{}\n")
    settle(doc.parent, at=HOUR_AGO + 60)  # the folder's time moved on, as adding a file does
    assert locate_config_file(doc) == config


def test_a_folder_changed_just_now_is_not_remembered(tmp_path, listed):
    doc = tmp_path / "new-project"
    doc.mkdir()  # modified now: a config could arrive within the clock's tick
    assert locate_config_file(doc) is None
    assert doc not in config_loaders._NO_CONFIG
    (doc / "new-project.ymprint.yml").write_text("{}\n")
    assert locate_config_file(doc) == doc / "new-project.ymprint.yml"


def test_the_nearest_config_still_wins(tmp_path, listed):
    outer = tmp_path / "outer"
    inner = outer / "inner"
    inner.mkdir(parents=True)
    (outer / "outer.ymprint.yml").write_text("{}\n")
    (inner / "inner.ymprint.yml").write_text("{}\n")
    settle(inner, outer)
    assert locate_config_file(inner) == inner / "inner.ymprint.yml"
    assert locate_config_file(inner) == inner / "inner.ymprint.yml"
