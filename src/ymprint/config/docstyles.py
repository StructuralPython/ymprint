from enum import Enum
from pydantic import BaseModel, Field, ConfigDict, BeforeValidator
from typing import TypeAlias, Annotated, Literal, Optional
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.styles import StyleSheet1

from .helpers import convert_color, convert_alignment, YMPrintValueError

from enum import Enum


class FormatMixin:
    """Shared paragraph formatting attributes for text and heading styles."""
    align: Optional[str] = Field(default=None)
    underline: bool = Field(default=False)

class HeadingRatio(float, Enum):
    minor_second = 1.067
    major_second = 1.125
    minor_third = 1.2
    major_third = 1.250
    perfect_fourth = 1.333
    augmented_fourth = 1.414
    perfect_fifth = 1.5
    golden_ratio = 1.618

    @classmethod
    def from_ratio_name(cls, ratio_name: str):
        if isinstance(ratio_name, (float, cls)):
            return ratio_name
            
        ratio_name = str(ratio_name).replace(cls.__name__, "").replace(".", "").lower().replace(" ", "_")
        try:
            return cls[ratio_name]
        except KeyError:
            raise YMPrintValueError(
                f"Value of '{ratio_name}' is not a recognized size ratio.\n"
            )
        

class TextStyle(FormatMixin, BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    font: str
    size: float
    color: str

    @property
    def rl_color(self):
        return convert_color(self.color)

    @property
    def rl_alignment(self):
        return convert_alignment(self.align)


class HeadingStyle(FormatMixin, BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    font: str
    ratio: Annotated[HeadingRatio | float, BeforeValidator(HeadingRatio.from_ratio_name)]
    color: str

    @property
    def rl_color(self):
        return convert_color(self.color)

    @property
    def rl_alignment(self):
        return convert_alignment(self.align)


class SpacingMixin:
    spacing: float = Field(alias="spacing")


class SymbolMixin:
    symbols: str = Field(default="-", alias='symbol')

class BulletStyle(SymbolMixin, SpacingMixin, TextStyle):
    indent_bullet: float = Field(alias='indent-bullet')
    indent_text: float = Field(alias='indent-text')


class BodyTextStyle(SpacingMixin, TextStyle):
    bullets: BulletStyle


CODE_THEMES = ("light", "dark")


class CodeStyle(BaseModel):
    """
    How `_code` and `_py` blocks look in a text style family: the colour theme,
    the text size in points (default: 0.9 x the family's body size) and the line
    spacing as a multiple of the size. A block's own `theme` and `size` win.
    """
    model_config = ConfigDict(populate_by_name=True)
    theme: Literal["light", "dark"] = "light"
    size: Optional[float] = Field(default=None, gt=0)
    spacing: float = Field(default=1.55, gt=0)


def _deep_merge(base: dict, override: dict) -> dict:
    """
    Returns a new dict: 'override' recursively merged onto 'base'. Nested dicts are
    merged key-by-key; any other value in 'override' replaces the base value.
    """
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


class FontSettings(BaseModel):
    """
    `_style: fonts:` — where a project's own fonts are, and what draws a font
    that can't be found. See the Fonts reference.
    """
    # Unknown keys are ignored when rendering, as elsewhere in `_style`; the editor
    # schema still flags them.
    model_config = ConfigDict(populate_by_name=True, json_schema_extra={"additionalProperties": False})
    dirs: list[str] = Field(default_factory=list, description=(
        "Font folders, relative to the project root, besides its `fonts/` folder."))
    fallback: str = Field(default="DejaVuSans", description=(
        "The font that draws one that isn't in the project, ymprint or this computer."))
    substitute: dict[str, str] = Field(default_factory=dict, description=(
        "Fonts always drawn with another: {named font: font that draws it}."))
    strict: bool = Field(default=False, description=(
        "Stop the render, rather than warn, when a font can't be found."))


class StyleFamily(BaseModel):
    """A complete text family: a body paragraph style plus a derived heading family."""
    model_config = ConfigDict(populate_by_name=True)
    body: BodyTextStyle
    headings: HeadingStyle
    code: CodeStyle = Field(default_factory=CodeStyle)

    def build_sheet(self) -> StyleSheet1:
        """
        Returns a reportlab StyleSheet1 with a 'body' style and derived 'h1'..'h6'
        heading styles.
        """
        leading = self.body.spacing * self.body.size
        # leading = self.body.size * 1.2
        pstyle = ParagraphStyle(
            "body",
            fontName=self.body.font,
            fontSize=self.body.size,
            leading=leading,
            bulletFontName=self.body.bullets.font,
            bulletFontSize=self.body.bullets.size,
            textColor=self.body.rl_color,
            alignment=self.body.rl_alignment,
        )

        # Headings
        heading_ratio = self.headings.ratio
        headings = ['h6', 'h5', 'h4', 'h3', 'h2', 'h1']
        heading_ratios = {heading: heading_ratio**idx for idx, heading in enumerate(headings)}
        stylesheet = StyleSheet1()
        stylesheet.add(pstyle)
        for tag, ratio in heading_ratios.items():
            heading_size = self.body.size * ratio
            heading_leading = self.body.spacing * heading_size
            heading_style = ParagraphStyle(
                tag,
                fontName=self.headings.font,
                fontSize=heading_size,
                leading=heading_leading,
                textColor=self.headings.rl_color,
                spaceBefore=heading_size/4,
                spaceAfter=heading_size/4,
                alignment=self.headings.rl_alignment,
            )
            stylesheet.add(heading_style)

        return stylesheet


class ReportStyles(StyleFamily):
    # Named text families. Each value is a *sparse* override of the default family
    # (this instance's body, headings and code); unspecified fields are inherited.
    styles: dict[str, dict] = Field(default_factory=dict)
    # Where the project's own fonts are, and the fallback for a missing one.
    fonts: FontSettings = Field(default_factory=FontSettings)

    @property
    def default_family(self) -> StyleFamily:
        return StyleFamily(body=self.body, headings=self.headings, code=self.code)

    def build(self) -> StyleSheet1:
        """Returns the default family's stylesheet (back-compat)."""
        return self.default_family.build_sheet()

    def build_families(self) -> dict[str, tuple["StyleFamily", StyleSheet1]]:
        """
        Returns a mapping of style name -> (StyleFamily, StyleSheet1). The 'default'
        family is always present; each named style under 'styles' is deep-merged onto
        the default family before being validated and built.
        """
        default_family = self.default_family
        families: dict[str, tuple[StyleFamily, StyleSheet1]] = {
            "default": (default_family, default_family.build_sheet())
        }
        base_raw = default_family.model_dump(by_alias=True)
        for name, override in self.styles.items():
            merged = _deep_merge(base_raw, override or {})
            family = StyleFamily.model_validate(merged)
            families[name] = (family, family.build_sheet())
        return families