"""validate(): a failed source blocks publishing unless the build was partial."""

import json
import pathlib
import shutil

import pytest

from props import validate

DATA = pathlib.Path(__file__).resolve().parents[2] / "data" / "v1"


@pytest.fixture
def published(tmp_path):
    if not (DATA / "manifest.json").exists():
        pytest.skip("no published data/v1 to copy")
    out = tmp_path / "v1"
    shutil.copytree(DATA, out)
    return out


def _fail_source(out, name="teamrankings"):
    path = out / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["sources"][name] = {"ok": False, "error": "ScrapeError: no table"}
    path.write_text(json.dumps(manifest))


def _source_problems(problems):
    return [p for p in problems if p.startswith("source ")]


def test_failed_source_is_a_problem_by_default(published):
    _fail_source(published)
    assert _source_problems(validate.validate(str(published))) == [
        "source teamrankings failed: ScrapeError: no table"
    ]


def test_failed_source_allowed_after_a_partial_build(published, capsys):
    _fail_source(published)
    assert _source_problems(validate.validate(str(published), allow_failed_sources=True)) == []
    validate.main(str(published), allow_failed_sources=True)
    assert "warning: source teamrankings failed" in capsys.readouterr().out


def test_allowing_failed_sources_still_checks_payloads(published):
    _fail_source(published)
    (published / "stats.json").unlink()
    problems = validate.validate(str(published), allow_failed_sources=True)
    assert "stats.json is missing" in problems
