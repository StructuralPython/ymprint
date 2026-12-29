from typing import Dict, List, Literal
from pydantic import BaseModel, Field, ConfigDict, field_validator
from reportlab.platypus import TableStyle as RLTableStyle

# Import the core text style class as requested
from .docstyles import TextStyle
from .helpers import convert_color


# --- Mixins ---
class BoldMixin:
    bold: bool


# --- Specialized Text Styles ---
class HeaderTextStyle(BoldMixin, TextStyle):
    pass


# --- Structural Models ---
class CellPadding(BaseModel):
    top: float
    left: float
    right: float
    bottom: float


class RowPadding(BaseModel):
    """Padding for one kind of row, over `cell-padding`: only the sides given change."""
    top: float | None = None
    left: float | None = None
    right: float | None = None
    bottom: float | None = None

    @classmethod
    def of(cls, value: "RowPadding | float | None") -> "RowPadding | None":
        """A number is every side."""
        if isinstance(value, (int, float)):
            return cls(top=value, left=value, right=value, bottom=value)
        return value

    def commands(self, start, stop) -> list:
        """The ReportLab padding commands for the cells from `start` to `stop`."""
        return [
            (f"{side.upper()}PADDING", start, stop, amount)
            for side, amount in (("top", self.top), ("bottom", self.bottom), ("left", self.left), ("right", self.right))
            if amount is not None
        ]


class RowColors(BaseModel):
    even: str
    odd: str


class HeaderRow(BaseModel):
    color: str
    lines: List[Literal["above", "below", "between"]]
    # A number for every side, or the sides to change.
    padding: float | RowPadding | None = None

    @field_validator("padding")
    @classmethod
    def every_side(cls, value):
        return RowPadding.of(value)
    
    @property
    def rl_color(self):
        return convert_color(self.color)


# Row styles a table can apply to individual rows (see the `_table` block's
# `row_style`). A config's `styles` are added to these.
DEFAULT_ROW_STYLES = {"danger": "#f8d7da", "warning": "#fff3cd"}


class BodyRows(BaseModel):
    color: str | RowColors
    lines: List[Literal["above", "below", "between"]]
    # A number for every side, or the sides to change.
    padding: float | RowPadding | None = None

    @field_validator("padding")
    @classmethod
    def every_side(cls, value):
        return RowPadding.of(value)
    # Named row background colours, e.g. {"danger": "#f8d7da"}.
    styles: Dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_ROW_STYLES))

    @field_validator("styles", mode="before")
    @classmethod
    def add_default_styles(cls, value):
        return {**DEFAULT_ROW_STYLES, **(value or {})}

    @property
    def rl_color(self):
        if isinstance(self.color, str):
            return convert_color(self.color)
        elif isinstance(self.color, RowColors):
            return [convert_color(self.color.odd), convert_color(self.color.even)]


class Headers(BaseModel):
    text: HeaderTextStyle
    row: HeaderRow


class Body(BaseModel):
    text: TextStyle
    rows: BodyRows


# --- Main Style Container Model ---
class TableStyle(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    cell_padding: CellPadding = Field(..., alias="cell-padding")
    headers: Headers
    body: Body

    def build(self) -> RLTableStyle:
        """
        Returns a ReportLab TableStyle Object
        """
        # Font names are case-sensitive (e.g. "NotoSans", "Helvetica-Bold")
        if self.headers.text.bold:
            fontname = f"{self.headers.text.font}-Bold"
        else:
            fontname = self.headers.text.font
        table_commands = [
            # HEADER STYLES
            ("BACKGROUND", (0, 0), (-1, 0), self.headers.row.color),
            ("TEXTCOLOR", (0, 0), (-1, 0), self.headers.text.color),
            ("FONTNAME", (0, 0), (-1, 0), fontname),
            ("FONTSIZE", (0, 0), (-1, 0), self.headers.text.size),
            ("LEADING", (0, 0), (-1, 0), self.headers.text.size * 1.4),


            # BODY STYLES
            ("FONTNAME", (0, 1), (-1, -1), self.body.text.font),
            ("FONTSIZE", (0, 1), (-1, -1), self.body.text.size),
            ("LEADING", (0, 1), (-1, -1), self.body.text.size * 1.4),
            ("TEXTCOLOR", (0, 1), (-1, -1), self.body.text.rl_color),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), self.body.rows.rl_color),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), self.cell_padding.top),
            ("BOTTOMPADDING", (0, 0), (-1, -1), self.cell_padding.bottom),
            ("LEFTPADDING", (0, 0), (-1, -1), self.cell_padding.left),
            ("RIGHTPADDING", (0, 0), (-1, -1), self.cell_padding.right),
        ]
        # A row kind's own padding, after the cells' (the later command wins).
        if self.headers.row.padding:
            table_commands += self.headers.row.padding.commands((0, 0), (-1, 0))
        if self.body.rows.padding:
            table_commands += self.body.rows.padding.commands((0, 1), (-1, -1))
        header_lines = []
        for line_spec in self.headers.row.lines:
            style_spec = (f"LINE{line_spec.upper()}", (0, 0), (-1, 0), 1, 'black')
            header_lines.append(style_spec)
        body_lines = []
        for line_spec in self.body.rows.lines:
            if line_spec == "between":
                style_spec_1 = (f"LINEBEFORE", (0, 1), (-1, -1), 1, 'black')
                style_spec_2 = (f"LINEAFTER", (0, 1), (-1, -1), 1, 'black')
                table_commands.append(style_spec_1)
                table_commands.append(style_spec_2)

            style_spec = (f"LINE{line_spec.upper()}", (0, 1), (-1, -1), 1, 'black')
            body_lines.append(style_spec)
        table_commands.extend(header_lines)
        table_commands.extend(body_lines)
        return RLTableStyle(table_commands)