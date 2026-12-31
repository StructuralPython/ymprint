"""tree_choices: ready-made choices from nested data, in Python and in a partial's `_choices`."""
import io
import json
import pathlib
import textwrap
from typing import Optional

import pymupdf
import pytest
from pydantic import BaseModel, ConfigDict
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph

from ymprint import Ymprint
from ymprint.choices import ChoicesContext, field_choices, tree_choices
from ymprint.choice_tree import ChoicesDataError
from ymprint.cli.daemon import run_daemon
from ymprint.errors import BlockError
from ymprint.partial_blocks import project_blocks
from ymprint.schema import document_schema

PLACES = """
    country:
      Canada:
        region:
          BC:
            city: [Vancouver, Victoria]
            business_unit: &units [Sales, Service]
          ON:
            city: [Toronto, Ottawa]
            business_unit: *units
          YT:
      United States:
        region:
          WA:
            city: [Seattle]
"""


def write(path: pathlib.Path, text: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return path


def pdf_text(path) -> str:
    with pymupdf.open(path) as pdf:
        return " ".join("".join(page.get_text() for page in pdf).split())


def ask(fn, value, root=None):
    where = ChoicesContext(root, root) if root else None
    return {k: (f.values, f.note) for k, f in field_choices("_address", fn, value, where).items()}


@pytest.fixture
def places(tmp_path):
    write(tmp_path / "places.yml", PLACES)
    return tmp_path


def test_each_field_lists_what_is_under_the_picks_above(places):
    fn = tree_choices("places.yml")
    found = ask(fn, {"country": "Canada", "region": "BC"}, places)
    assert found["country"] == (["Canada", "United States"], None)
    assert found["region"] == (["BC", "ON", "YT"], None)
    assert found["city"] == (["Vancouver", "Victoria"], None)
    assert found["business_unit"] == (["Sales", "Service"], None)  # a second child, from an anchor


def test_fields_below_an_unpicked_one_say_what_to_pick(places):
    found = ask(tree_choices("places.yml"), {}, places)
    assert found["region"] == ([], "Pick the country first.")
    assert found["city"] == ([], "Pick the country, then the region.")
    assert found["business_unit"] == ([], "Pick the country, then the region.")
    stray = ask(tree_choices("places.yml"), {"country": "United States", "region": "BC"}, places)
    assert stray["region"][0] == ["WA"] and stray["city"] == ([], "Pick the region first.")


def test_a_branch_without_a_field_has_none_for_it(places):
    found = ask(tree_choices("places.yml"), {"country": "Canada", "region": "YT"}, places)
    assert found["city"] == ([], "There are none for YT.")
    wa = ask(tree_choices("places.yml"), {"country": "United States", "region": "WA"}, places)
    assert wa["city"] == (["Seattle"], None) and wa["business_unit"] == ([], "There are none for WA.")


def test_labels_are_given_by_field(places):
    write(places / "regions.yml", "BC: British Columbia\nON: Ontario\n")
    fn = tree_choices("places.yml", labels={"region": "regions.yml", "country": {"Canada": "Canada (CA)"}})
    found = field_choices("_address", fn, {"country": "Canada"}, ChoicesContext(places, places))
    assert found["region"].labels == ["British Columbia", "Ontario", "YT"]
    assert found["country"].labels == ["Canada (CA)", "United States"]
    assert found["region"].values == ["BC", "ON", "YT"]


def test_data_can_be_written_in_python_and_numbers_match():
    fn = tree_choices({"series": {"TJI 110": {"depth": [9.5, 11.875]}, "TJI 230": {"depth": [9.5, 14]}}})
    assert ask(fn, {"series": "TJI 230"})["depth"] == ([9.5, 14], None)
    field_choices("_joist", fn, {"series": "TJI 230", "depth": "14"})


def test_a_file_is_read_again_when_it_changes(places):
    import os

    fn = tree_choices("places.yml")
    assert ask(fn, {}, places)["country"][0] == ["Canada", "United States"]
    path = write(places / "places.yml", "country: [Mexico]\n")
    os.utime(path, ns=(1, 10**18))
    assert ask(fn, {}, places)["country"][0] == ["Mexico"]


@pytest.mark.parametrize("data, message", [
    ({"country": "Canada"}, "country must hold its choices"),
    ({"country": {"Canada": ["BC"]}}, "country.Canada must hold the fields under that choice"),
    ({"country": [{"Canada": 1}]}, "A list holds plain choices"),
    ({"bad name": [1]}, "must be a field name"),
    ({"a": {"x": {"a": [1]}}}, "a.x.a is under a choice of a itself"),
    ([], "must be a mapping of field names"),
])
def test_data_in_the_wrong_shape_says_where(data, message):
    with pytest.raises(ChoicesDataError, match=message):
        tree_choices(data)


def test_a_missing_or_bad_file_is_a_block_error(tmp_path):
    with pytest.raises(BlockError, match="places.yml wasn't found in"):
        field_choices("_address", tree_choices("places.yml"), {}, ChoicesContext(tmp_path, tmp_path))
    write(tmp_path / "places.yml", "country: Canada\n")
    with pytest.raises(BlockError, match=r"Block '_address': places.yml: country must hold its choices"):
        field_choices("_address", tree_choices("places.yml"), {}, ChoicesContext(tmp_path, tmp_path))


class Address(BaseModel):
    model_config = ConfigDict(extra="forbid")
    country: Optional[str] = None
    region: Optional[str] = None
    city: Optional[str] = None
    business_unit: Optional[str] = None


def convert(key, value, context):
    return [Paragraph(f"{value.city}, {value.region}", getSampleStyleSheet()["Normal"])]


def test_a_python_block_renders_and_checks(places):
    app = Ymprint()
    app.register_block("_address", convert, schema=Address, choices=tree_choices("places.yml"))
    write(places / "p.ymprint.yml", "_build:\n  documents: [doc.yml]\n")
    doc = write(places / "doc.yml", "Office:\n  - _address: {country: Canada, region: ON, city: Ottawa}\n")
    app.render(doc, places / "doc.pdf")
    assert "Ottawa, ON" in pdf_text(places / "doc.pdf")
    write(places / "doc.yml", "Office:\n  - _address: {country: Canada, region: ON, city: Seattle}\n")
    with pytest.raises(BlockError, match="city: 'Seattle' isn't one of its choices: Toronto, Ottawa."):
        app.render(doc, places / "doc.pdf")


def test_choices_for_a_field_the_block_lacks_are_an_error(places):
    class Short(BaseModel):
        country: Optional[str] = None
        region: Optional[str] = None

    app = Ymprint()
    app.register_block("_address", convert, schema=Short, choices=tree_choices("places.yml"))
    doc = write(places / "doc.yml", "Office:\n  - _address: {country: Canada}\n")
    with pytest.raises(BlockError, match=r"its choices name 'city', 'business_unit', which aren't among its fields"):
        app.render(doc, places / "doc.pdf")


# --- partials ---------------------------------------------------------------------------------

PARTIAL = """
    # A mailing address.
    _vars:
      country: ""
      region: ""
      city: ""
    _choices: places.yml
    _choices_labels:
      region: {BC: British Columbia, ON: Ontario, WA: Washington}
    _content:
      - "{{ city }}, {{ region }}, {{ country }}"
"""


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    write(root / "project.ymprint.yml", """
        _data:
          address: partials/address.yml
        _blocks:
          _address: address
    """)
    write(root / "partials" / "address.yml", PARTIAL)
    write(root / "partials" / "places.yml", """
        country:
          Canada:
            region:
              BC: {city: [Vancouver, Victoria]}
              ON: {city: [Toronto]}
          United States:
            region:
              WA: {city: [Seattle]}
    """)
    return root


def test_a_partial_block_takes_its_choices_from_the_partial(project):
    doc = write(project / "doc.yml", "Office:\n  - _address: {country: Canada, region: BC, city: Victoria}\n")
    Ymprint().render(doc, project / "doc.pdf")
    assert "Victoria, BC, Canada" in pdf_text(project / "doc.pdf")
    write(project / "doc.yml", "Office:\n  - _address: {country: United States, region: BC}\n")
    with pytest.raises(BlockError, match="region: 'BC' isn't one of its choices: Washington."):
        Ymprint().render(doc, project / "doc.pdf")


def test_a_partial_with_choices_is_marked_and_answers_the_daemon(project):
    doc = write(project / "doc.yml", "Office: []\n")
    schema = json.dumps(document_schema(Ymprint(), blocks=project_blocks(project)))
    assert '"x-ym-choices": true' in schema
    stdin = io.StringIO(json.dumps({"id": 1, "cmd": "choices", "code": "_address",
                                    "value": {"country": "Canada"}, "doc": str(doc)}) + "\n")
    stdout = io.StringIO()
    run_daemon(Ymprint(), stdin=stdin, stdout=stdout, watch=False)
    answer = next(json.loads(l) for l in stdout.getvalue().splitlines() if '"id": 1' in l)
    assert answer["error"] is None
    assert answer["fields"]["region"]["choices"] == [{"value": "BC", "label": "British Columbia"},
                                                    {"value": "ON", "label": "Ontario"}]
    assert answer["fields"]["city"]["note"] == "Pick the region first."


def test_choices_can_be_written_inline_in_the_partial(project):
    write(project / "partials" / "address.yml", """
        _vars: {country: "", region: ""}
        _choices:
          country:
            Canada: {region: [BC, ON]}
        _content:
          - "{{ region }}"
    """)
    doc = write(project / "doc.yml", "Office:\n  - _address: {country: Canada, region: QC}\n")
    with pytest.raises(BlockError, match="region: 'QC' isn't one of its choices: BC, ON."):
        Ymprint().render(doc, project / "doc.pdf")


def test_bad_choices_in_a_partial_say_so_where_the_block_is_used(project):
    write(project / "partials" / "address.yml", """
        _vars: {country: ""}
        _choices: {country: Canada}
        _content:
          - "{{ country }}"
    """)
    doc = write(project / "doc.yml", "Office:\n  - _address: {country: Canada}\n")
    with pytest.raises(BlockError, match=r"`_choices` in address.yml: country must hold its choices"):
        Ymprint().render(doc, project / "doc.pdf")


def test_a_partial_without_choices_has_none(project):
    write(project / "partials" / "address.yml", '_vars: {country: ""}\n_content:\n  - "{{ country }}"\n')
    doc = write(project / "doc.yml", "Office: []\n")
    assert '"x-ym-choices"' not in json.dumps(document_schema(Ymprint(), blocks=project_blocks(project)))


def test_a_partial_rendered_on_its_own_ignores_its_choices(project, recwarn):
    path = project / "partials" / "address.yml"
    write(path, '_vars: {country: "Canada"}\n_choices: places.yml\n_choices_labels: {}\nAddress:\n  - "{{ country }}"\n')
    Ymprint().render(path, project / "alone.pdf")
    text = pdf_text(project / "alone.pdf")
    assert "Canada" in text and "_choices" not in text
