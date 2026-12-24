"""
Hooks named in the project config, so that a folder of documents has its own
behaviour with plain `ym`, `ymproj` and any other application:

    # site_review.ymprint.yml
    _hooks:
      before_add: site_report.name_file
      before_render: [site_report.carry_over, site_report.weather]

Each name is an entry point of an installed package, in the `ymprint.hooks`
group. An installed hook does nothing until a config names it, and a config can
only run hooks that are installed.

The stages and what a hook is called with are those of the application's own
hooks (Ymprint.before_render and the rest). The application's hooks run first,
then each config layer's, lowest priority first, each in the order listed. A hook
named twice for a stage runs once.
"""
from __future__ import annotations

import difflib
import pathlib
from dataclasses import fields, replace
from typing import TYPE_CHECKING, Callable, Iterable

from .errors import YmprintAuthoringError
from .plugins import installed_hooks

if TYPE_CHECKING:
    from .render import RenderHooks
    from .scaffold import AddHooks

HOOKS_KEY = "_hooks"
RENDER_STAGES = ("before_render", "on_context", "after_render")
ADD_STAGES = ("before_add", "add_template", "after_add")
STAGES = (*RENDER_STAGES, *ADD_STAGES)


class ConfigHookError(YmprintAuthoringError):
    """A `_hooks` setting is invalid, its hook isn't installed or can't be loaded, or an add hook failed."""


def config_hooks(config_paths: Iterable[pathlib.Path], stages: Iterable[str]) -> dict[str, dict[str, Callable]]:
    """
    Returns {stage: {name: hook}} for 'stages', from the `_hooks` of each config
    layer. The hooks' modules are imported. Raises ConfigHookError for an unknown
    stage (of any kind), and for a hook of 'stages' that can't be used.
    """
    from .data_sources import config_declarations

    found: dict[str, dict[str, Callable]] = {stage: {} for stage in stages}
    for section, path in config_declarations(config_paths, HOOKS_KEY):
        where = f"`{HOOKS_KEY}` in {path.name}"
        if not isinstance(section, dict):
            raise ConfigHookError(f"{where} must be a mapping of stages to hook names, e.g. `before_render: [site_report.carry_over]`.")
        unknown = [str(stage) for stage in section if stage not in STAGES]
        if unknown:
            raise ConfigHookError(f"{where} has {', '.join(map(repr, unknown))}; the stages are {', '.join(STAGES)}.")
        for stage in found:
            names = section.get(stage)
            names = [names] if isinstance(names, str) else names or []
            if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
                raise ConfigHookError(f"`{stage}` under {where} must be a hook's name, or a list of them.")
            for name in names:
                if name not in found[stage]:
                    found[stage][name] = _load(name, where)
    return found


def _load(name: str, where: str) -> Callable:
    installed = installed_hooks()
    if name not in installed:
        close = difflib.get_close_matches(name, installed, n=1)
        hint = f" Did you mean {close[0]!r}?" if close else ""
        known = ", ".join(sorted(installed)) or "none"
        raise ConfigHookError(
            f"{where} names the hook {name!r}, which is not installed.{hint} "
            f"Install the package that provides it. Installed hooks: {known}."
        )
    entry_point = installed[name]
    try:
        hook = entry_point.load()
        if not callable(hook):
            raise TypeError(f"{entry_point.value} is not callable")
    except Exception as exc:
        raise ConfigHookError(
            f"{where} names the hook {name!r}, which failed to load ({type(exc).__name__}: {exc})."
        ) from exc
    return hook


def with_render_hooks(hooks: "RenderHooks", config_paths: Iterable[pathlib.Path]) -> "RenderHooks":
    """A copy of 'hooks' (an application's) with the render hooks of the config layers after them."""
    found = config_hooks(config_paths, RENDER_STAGES)
    return _extended(hooks, {stage: list(named.values()) for stage, named in found.items()})


def with_add_hooks(hooks: "AddHooks", config_paths: Iterable[pathlib.Path]) -> "AddHooks":
    """A copy of 'hooks' (an application's) with the add hooks of the config layers after them."""
    found = config_hooks(config_paths, ADD_STAGES)
    return _extended(hooks, {
        stage: [_reported(stage, name, hook) for name, hook in named.items()] for stage, named in found.items()
    })


def _extended(hooks, more: dict[str, list[Callable]]):
    return replace(hooks, **{f.name: [*getattr(hooks, f.name), *more[f.name]] for f in fields(hooks)})


def _reported(stage: str, name: str, hook: Callable) -> Callable:
    """
    'hook', with an unexpected exception raised as a ConfigHookError that names it.
    `add` is also run by `ym daemon`, which must report a hook's bug and carry on.
    (Render hooks are wrapped where they run: see render.run_hooks.)
    """
    from .scaffold import ScaffoldError

    def run(event):
        try:
            return hook(event)
        except (YmprintAuthoringError, ScaffoldError):
            raise
        except Exception as exc:
            raise ConfigHookError(f"The {stage} hook {name!r} raised {type(exc).__name__}: {exc}") from exc

    return run
