"""
The values of the built-in blocks, as Pydantic models.

Each converter declares its model as `convert.ym_schema`, as any block can: ymprint
validates the value against it (after `$var` substitution) and passes the converter
the model instance. The same models describe the blocks in the document JSON Schema
(`ym schema`) and give `_help` its list of keys.

Field descriptions are written for `_help`: short, one line. `_help` adds
"Required." and "Default ..." itself, from the field.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, ClassVar, Literal, Optional

from pydantic import (
    AliasChoices,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainValidator,
    WithJsonSchema,
    model_validator,
)

from .templating import Verbatim

# A `$name` reference, as written in the document.
from ..variables import PATTERN as VAR_PATTERN  # noqa: E402


class BlockModel(BaseModel):
    """
    The value of a block. Unknown keys are errors, so a misspelt option is caught
    rather than ignored.

    A block whose value may also be written bare sets `bare` (the field a bare value
    fills, as in `_p: text`), and one whose value may be left empty sets `empty_ok`
    (as in `_hrule:`).
    """
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    bare: ClassVar[Optional[str]] = None
    empty_ok: ClassVar[bool] = False

    @model_validator(mode="before")
    @classmethod
    def _accept_short_forms(cls, value: Any) -> Any:
        if value is None and cls.empty_ok:
            return {}
        if cls.bare is not None and not isinstance(value, Mapping):
            return {cls.bare: value}
        return value

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema, handler):
        schema = handler(core_schema)
        target = handler.resolve_ref_schema(schema)
        cls._add_old_names(target)
        others = []
        if cls.bare is not None:
            field = dict(target["properties"][cls.bare])
            field.pop("title", None)
            field.pop("default", None)
            if {"type": "null"} in field.get("anyOf", []):  # a bare value is never null
                rest = [b for b in field.pop("anyOf") if b != {"type": "null"}]
                field |= rest[0] if len(rest) == 1 else {"anyOf": rest}
            others.append(field)
        if cls.empty_ok:
            others.append({"type": "null"})
        if others:
            # Checked by type (if a mapping, as the mapping), so a mistake in the
            # mapping is reported as itself rather than as "not valid under any".
            mapping = {k: target.pop(k) for k in list(target) if k not in ("title", "description")}
            target["if"] = {"type": "object"}
            target["then"] = mapping
            target["else"] = others[0] if len(others) == 1 else {"anyOf": others}
        return schema


    @classmethod
    def _add_old_names(cls, target: dict) -> None:
        """Lists a field's deprecated names (`src` for `source`), which still work."""
        for name, field in cls.model_fields.items():
            alias = field.validation_alias
            if not isinstance(alias, AliasChoices):
                continue
            for old in alias.choices[1:]:
                target["properties"][old] = {
                    "deprecated": True,
                    "description": f"Deprecated: use {name}.",
                    "deprecationMessage": f"`{old}` is deprecated: use `{name}`.",  # VS Code shows this
                }
            if name in target.get("required", []):
                target["required"].remove(name)
                if not target["required"]:
                    del target["required"]
                target["anyOf"] = [{"required": [choice]} for choice in alias.choices]


def _number_as_text(value: Any) -> Any:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return value


# Text the reader sees. A number is text too (`caption: 2026`).
Text = Annotated[str, BeforeValidator(_number_as_text), WithJsonSchema({"type": ["string", "number"]})]


def _listify(value: Any) -> Any:
    return [value] if isinstance(value, str) else value


# A string, or a list of them: `sort: -DCR` or `sort: [-DCR, Member]`.
Names = Annotated[
    list[str],
    BeforeValidator(_listify),
    WithJsonSchema({"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}),
]


def _template_ref(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("expected a page template's name or its 0-based index")
    return value


# A page template: its name, or its 0-based index.
TemplateRef = Annotated[
    Any,
    PlainValidator(_template_ref),
    WithJsonSchema({
        "anyOf": [{"type": "string"}, {"type": "integer", "minimum": 0}],
        "description": "A page template's name, or its 0-based index.",
    }),
]

Ratio = Annotated[float, Field(gt=0)]
Theme = Literal["light", "dark"]


# --- text ----------------------------------------------------------------------------


class ParagraphParams(BlockModel):
    """A paragraph with no heading, optionally in a named text style."""
    # content, unless text is given: an `if`, so a missing one reads "'content' is a required property".
    model_config = ConfigDict(json_schema_extra={"if": {"required": ["text"]}, "then": True,
                                                 "else": {"required": ["content"]}})
    bare: ClassVar[str] = "content"

    # Verbatim here: the paragraph renders its {{ }} itself, after its markdown.
    content: Optional[Annotated[Text, Verbatim()]] = Field(None, description="The text (or give it as the value). text is an alias.")
    text: Optional[Annotated[Text, Verbatim()]] = Field(None, description="Another name for content.")
    style: str = Field("default", description="A text style family from _style.styles.")

    @model_validator(mode="after")
    def _one_text(self) -> "ParagraphParams":
        if self.content is None and self.text is None:
            raise ValueError("give the paragraph's text as `content` (or `text`)")
        if self.content is None:
            self.content = self.text
        return self


# An admonition's value is its text.
AdmonitionText = Annotated[Text, Field(description="The callout's text.")]


class QuoteParams(BlockModel):
    """A quotation with an attribution line."""
    quote: Text = Field(description="The quotation.")
    attribution: Optional[Text] = Field(None, description="Who said it.")


class CodeParams(BlockModel):
    """Code or text shown verbatim (not run). Use _py to run Python."""
    source: Annotated[str, Verbatim()] = Field(description="The text; use a | block scalar to keep line breaks.")
    caption: Optional[Text] = Field(None, description="Caption shown with the code.")
    line_numbers: Optional[bool] = Field(None, description="Show line numbers.")
    width_ratio: Ratio = Field(0.75, description="Fraction of the content width.")
    theme: Optional[Theme] = Field(None, description="light or dark. Default from the text style.")
    size: Optional[Annotated[float, Field(gt=0)]] = Field(
        None, description="Text size in points. Default from the text style.")


class PythonParams(CodeParams):
    """Runs Python in the document's variables; what it creates is usable afterwards."""
    source: Annotated[str, Verbatim()] = Field(description="The Python to run.")
    echo: bool = Field(True, description="Show the source as a code block.")
    namespace: Optional[str] = Field(None, description="Put the new variables under this name ({{ns.var}}).")


# --- figures and tables -----------------------------------------------------------------


class ImageParams(BlockModel):
    """An image (PNG, JPEG, ...) with an optional caption. For a drawing, use _drawing."""
    source: str = Field(
        validation_alias=AliasChoices("source", "src"),
        description="Path to the image, relative to the .yml file, or absolute.",
    )
    caption: Optional[Text] = Field(None, description="Text below the image.")
    width_ratio: Ratio = Field(
        1.0,
        validation_alias=AliasChoices("width_ratio", "scale_ratio"),
        description="Fraction of the content width; shrunk to fit. "
                    "A drawing with a scale prints at its true size instead.",
    )
    link: Optional[str] = Field(None, description="A URL or file path that opens when the image is clicked.")
    namespace: Optional[str] = Field(
        None,
        description="Deprecated: give the drawing a _drawing block, with its namespace there.",
    )


class DrawingParams(BlockModel):
    """A drawing from YmStudio's drawing editor (an .svg), printed to scale."""
    source: str = Field(
        description="Path to the drawing (.svg), relative to the .yml file, or absolute. "
                    "YmStudio keeps its drawings in _drawings/.",
    )
    caption: Optional[Text] = Field(None, description="Text below the drawing.")
    width_ratio: Ratio = Field(
        1.0,
        description="For a drawing without a scale: fraction of the content width; shrunk to fit. "
                    "A drawing with a scale prints at its true size.",
    )
    namespace: Optional[str] = Field(
        None,
        description="Put the drawing's shapes under this name, as a list of Drawing objects "
                    "(lines, shapes; not text or dimensions), for the blocks after it: each has "
                    "its shapely .geometry and how it's drawn (line_color, fill_color, line_weight, "
                    "line_type...). Lengths in the drawing's unit, y up. Needs shapely (ymprint[drawings]).",
    )
    export: Optional[str] = Field(
        None,
        description="A file name (.pdf): `ym build` writes the drawing there, in the build folder, as one PDF "
                    "page of annotations (shapes, notes, leaders, dimensions) over the PDF page it was drawn "
                    "on, or a blank page, for a PDF markup tool. `ym convert` and live previews skip it.",
    )


class FigureParams(BlockModel):
    """A matplotlib Figure built in a _py block, passed as $var."""
    fig: Annotated[Any, WithJsonSchema({"type": "string", "pattern": VAR_PATTERN})] = Field(
        description="The Figure, as $var.")
    caption: Text = Field("", description="Text below the figure.")
    scale_ratio: Ratio = Field(0.8, description="Fraction of the content width.")
    raster: bool = Field(False, description="Print the figure as a PNG at the figure's dpi instead of as vector graphics: for a figure too heavy, or one that doesn't draw right as vector.")


class TableParams(BlockModel):
    """A table from data (a list of mappings, or a DataFrame), with display options."""
    data: Annotated[Any, WithJsonSchema({
        "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "object"}}],
    })] = Field(description="A $var, a variable or _data name (a list of mappings or a DataFrame from any library: pandas, polars, pyarrow, DuckDB...), or a list of mappings.")
    columns: Optional[list[str]] = Field(None, description="The columns to show, in order.")
    headers: dict[str, str] = Field(default_factory=dict, description="Header text per column.")
    format: dict[str, str] = Field(default_factory=dict, description='A format string per column, e.g. "{:.2f}".')
    sort: Names = Field(default_factory=list, description="Columns to sort by; prefix - for descending.")
    row_style: Optional[Annotated[str, Verbatim()]] = Field(None, description="A Jinja template (row = the row) giving a row style name.")
    caption: Optional[Text] = Field(None, description="Text below the table.")


# --- layout ----------------------------------------------------------------------------


class RuleParams(BlockModel):
    """A horizontal rule. Leave the value empty for the defaults."""
    empty_ok: ClassVar[bool] = True

    width_ratio: Annotated[float, Field(gt=0)] = Field(
        1.0, description="Fraction of the content width, or points if over 1.")
    thickness: Annotated[float, Field(gt=0)] = Field(1.0, description="Line thickness in points.")
    color: str = Field("#111111", description="The line colour.")
    cap: Literal["square", "round", "butt"] = Field("square", description="The line ends: square, round or butt.")


# `_spacer`: the height of the space, in points.
SpacerHeight = Optional[Annotated[float, Field(ge=0, description="The space's height in points.")]]

# `_pagebreak`: optionally, the page template for the pages after the break.
PageBreakTemplate = Optional[TemplateRef]


# --- data ------------------------------------------------------------------------------


class LoadJsonParams(BlockModel):
    """Loads variables from a JSON file at render time."""
    path: str = Field(description="The JSON file, relative to the .yml file.")
    namespace: Optional[str] = Field(None, description="Put the values under this name.")


class DumpJsonParams(BlockModel):
    """Writes variables to a JSON file at render time."""
    path: str = Field(description="The JSON file; may use {{ }}.")
    vars: Names = Field(description="The names to write; dotted names nest (beam.span).")
    namespace: Optional[str] = Field(None, description="Look the names up inside this mapping.")


# --- for _help ------------------------------------------------------------------------


def _shown_default(value: Any) -> Optional[str]:
    if value is None or value == "" or value == [] or value == {}:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def help_keys(schema: Any) -> Optional[list[tuple[str, str]]]:
    """
    The (name, meaning) rows `_help` lists for a block whose schema is a model, in
    field order; None for any other schema. A meaning starts with "Required." for
    a required field and ends with the default, when there is one worth showing.
    """
    if not (isinstance(schema, type) and issubclass(schema, BaseModel)):
        return None
    rows = []
    for name, field in schema.model_fields.items():
        meaning = (field.description or "").strip()
        if field.is_required():
            meaning = f"Required. {meaning}"
        else:
            default = _shown_default(field.get_default(call_default_factory=True))
            if default is not None and "Default" not in meaning:
                meaning = f"{meaning} Default {default}."
        rows.append((name, meaning.strip()))
    return rows
