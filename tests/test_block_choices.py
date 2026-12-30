"""Choices that depend on a block's other fields: register(..., choices=), the render check, the daemon."""
import io
import json
import pathlib
import textwrap
from typing import Optional

import pymupdf
import pytest
from pydantic import BaseModel, ConfigDict
from reportlab.platypus import Paragraph

from ymprint import Ymprint
from ymprint.choices import ChoicesContext, check_choices, field_choices
from ymprint.cli.daemon import run_daemon
from ymprint.errors import BlockError
from ymprint.schema import document_schema

PLACES = {
    "Canada": [("AB", "Alberta"), ("BC", "British Columbia"), ("ON", "Ontario")],
    "United States": [("CA", "California"), ("WA", "Washington")],
}


class Address(BaseModel):
    model_config = ConfigDict(extra="forbid")
    country: Optional[str] = None
    region: Optional[str] = None
    city: Optional[str] = None


def address_choices(value):
    out = {"country": list(PLACES)}
    country = value.get("country")
    if country in PLACES:
        out["region"] = [{"value": code, "label": name} for code, name in PLACES[country]]
    else:
        out["region"] = {"choices": [], "note": "Pick a country first"}
    return out


def convert_address(key, value, context):
    from reportlab.lib.styles import getSampleStyleSheet
    return [Paragraph(f"{value.region}, {value.country}", getSampleStyleSheet()["Normal"])]


@pytest.fixture
def app():
    app = Ymprint()
    app.register_block("_address", convert_address, schema=Address, choices=address_choices)
    return app


def write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return path


def pdf_text(path) -> str:
    with pymupdf.open(path) as pdf:
        return "".join(page.get_text() for page in pdf)


def test_choices_narrow_by_the_fields_set():
    found = field_choices("_address", address_choices, {"country": "Canada"})
    assert found["country"].values == ["Canada", "United States"]
    assert found["region"].values == ["AB", "BC", "ON"]
    assert found["region"].labels == ["Alberta", "British Columbia", "Ontario"]
    none_yet = field_choices("_address", address_choices, None)["region"]
    assert none_yet.values == [] and none_yet.note == "Pick a country first"


def test_a_value_that_fits_renders(app, tmp_path):
    doc = write(tmp_path / "doc.yml", """
        Office:
          - _address:
              country: Canada
              region: BC
    """)
    app.render(doc, tmp_path / "doc.pdf")
    assert "BC, Canada" in pdf_text(tmp_path / "doc.pdf")


def test_a_value_that_no_longer_fits_names_the_choices(app, tmp_path):
    doc = write(tmp_path / "doc.yml", """
        Office:
          - _address:
              country: United States
              region: BC
    """)
    with pytest.raises(BlockError) as err:
        app.render(doc, tmp_path / "doc.pdf")
    assert "region: 'BC' isn't one of its choices: California, Washington." in str(err.value)


def test_a_value_with_no_choices_yet_says_why():
    with pytest.raises(BlockError, match=r"region: 'BC' can't be chosen yet\. Pick a country first\."):
        check_choices("_address", address_choices, {"region": "BC"})


def test_numbers_match_choices_as_written():
    def sizes(value):
        return {"depth": [9.5, 11.875, "14"]}
    check_choices("_joist", sizes, {"depth": 11.875})
    check_choices("_joist", sizes, {"depth": 14})
    with pytest.raises(BlockError, match="isn't one of its choices"):
        check_choices("_joist", sizes, {"depth": 12})


def test_fields_not_named_are_not_narrowed():
    check_choices("_address", address_choices, {"country": "Canada", "region": "AB", "city": "Anywhere"})


def test_a_choices_function_can_read_the_project(tmp_path):
    seen = []

    def from_files(value, where: ChoicesContext):
        seen.append(where)
        return {"client": sorted(p.stem for p in (where.project_root / "clients").glob("*.yml"))}

    write(tmp_path / "clients" / "acme.yml", "name: Acme\n")
    write(tmp_path / "clients" / "zenith.yml", "name: Zenith\n")
    found = field_choices("_letter", from_files, {}, ChoicesContext(tmp_path, tmp_path))
    assert found["client"].values == ["acme", "zenith"]


def test_a_failing_choices_function_is_an_authoring_error():
    def broken(value):
        raise KeyError("region")
    with pytest.raises(BlockError, match=r"its choices couldn't be worked out \(KeyError"):
        field_choices("_address", broken, {})
    with pytest.raises(BlockError, match="must be a list"):
        field_choices("_address", lambda v: {"country": "Canada"}, {})
    with pytest.raises(BlockError, match="not a mapping"):
        field_choices("_address", lambda v: ["Canada"], {})


def test_register_refuses_choices_that_arent_a_function():
    with pytest.raises(TypeError, match="must be a function"):
        Ymprint().register_block("_x", convert_address, choices=["a", "b"])


def test_the_schema_marks_a_block_with_choices(app):
    schema = document_schema(app)
    text = json.dumps(schema)
    assert '"x-ym-choices": true' in text


def test_the_daemon_answers_a_choices_request(app, tmp_path):
    doc = write(tmp_path / "doc.yml", "Office: []\n")
    requests = [
        {"id": 1, "cmd": "choices", "code": "_address_home", "value": {"country": "Canada"}, "doc": str(doc)},
        {"id": 2, "cmd": "choices", "code": "_p", "value": {}},
        {"id": 3, "cmd": "choices", "code": "_nothing", "value": {}},
        {"id": 4, "cmd": "choices", "code": "Heading"},
    ]
    stdin = io.StringIO("".join(json.dumps(r) + "\n" for r in requests))
    stdout = io.StringIO()
    run_daemon(app, stdin=stdin, stdout=stdout, watch=False)
    events = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert "block_choices" in events[0]["features"]
    by_id = {e.get("id"): e for e in events}
    region = by_id[1]["fields"]["region"]
    assert by_id[1]["event"] == "choices" and by_id[1]["code"] == "_address" and by_id[1]["error"] is None
    assert region == {"choices": [{"value": "AB", "label": "Alberta"}, {"value": "BC", "label": "British Columbia"},
                                  {"value": "ON", "label": "Ontario"}], "note": None}
    assert by_id[2]["fields"] == {} and by_id[2]["error"] is None
    assert "no block '_nothing'" in by_id[3]["error"]
    assert by_id[4]["event"] == "error"
