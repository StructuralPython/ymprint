from ..yaml_loader import load_yaml
import collections
import pathlib
import time
from typing import Optional, Sequence

ConfigPath = str | pathlib.Path

class DeepChainMap(collections.ChainMap):
    """
    A ChainMap that recursively retrieves teh 
    """
    def __getitem__(self, key):
        # Gather all existing values for this key across all mapped layers
        values = [mapping[key] for mapping in self.maps if key in mapping]
        
        if not values:
            return self.__missing__(key)
            
        # If the first resolved value is a dictionary, deeply chain all found maps
        if isinstance(values[0], dict):
            sub_maps = [v for v in values if isinstance(v, dict)]
            return self.__class__(*sub_maps)
            
        return values[0]
    

def load_report_config(
    source_data: Optional[dict] = None,
    report_config_path: Optional[ConfigPath | Sequence[Optional[ConfigPath]]] = None,
) -> tuple[dict, dict, dict]:
    """
    Returns the merged config data from the ymprint defaults, the config layer(s)
    given by 'report_config_path', and the config embedded in 'source_data'.

    'report_config_path' is a directory of config files, a specific config file,
    or a sequence of either, ordered from lowest to highest priority (None entries
    are skipped). Each layer only overrides the keys it sets.
    """
    # First load defaults
    default_styles, default_tablestyles, default_doctemplate = load_config_directory(
        pathlib.Path(__file__).parent / 'defaults'
    )
    # Next load supplied config layers, lowest priority first
    config_layers = [load_config_layer(path) for path in config_layer_paths(report_config_path)]
    config_styles = [layer[0] for layer in reversed(config_layers)]
    config_tablestyles = [layer[1] for layer in reversed(config_layers)]
    config_doctemplate = [layer[2] for layer in reversed(config_layers)]

    # Third, load content-level config
    if source_data is None:
        source_data = {}
    content_styles = {"_style": source_data.pop("_style", {})}
    content_tablestyles = {"_tablestyle": source_data.pop("_tablestyle", {})}
    content_doctemplate = {"_doc": source_data.pop("_doc", {})}
    # Use chainmaps and recursively iterate over all keys within the config tree
    # (using the default trees as the source of all current keys) to build a dict
    # of only the governing keys from all sources.
    style_config = build_current_config(
        default_styles,
        DeepChainMap(
            content_styles,
            *config_styles,
            default_styles,
        )
    )

    tablestyle_config = build_current_config(
        default_tablestyles,
        DeepChainMap(   
            content_tablestyles,
            *config_tablestyles,
            default_tablestyles
        )
    )

    doctemplate_config = build_current_config(
        default_doctemplate,    
        DeepChainMap(
            content_doctemplate,
            *config_doctemplate,
            default_doctemplate
        )
    )

    return style_config, tablestyle_config, doctemplate_config


def build_current_config(default_config: dict, config_data: DeepChainMap):
    """
    Returns a recursive mapping of the most current config in 'config_data' by referencing
    the keys in the 'default_config' which is assumed to have the complete set of
    all the most current keys.
    """
    style_map = {}
    for key in default_config:
        # 'templates' is a user-extensible mapping whose keys are arbitrary
        # template names, so it must not be merged key-by-key against the
        # defaults (which would drop any user-named templates and inject the
        # default one). Instead, take the whole mapping from the highest-priority
        # layer that defines a non-empty 'templates'.
        if key == 'templates':
            for mapping in config_data.maps:
                templates = mapping.get('templates')
                if templates:
                    style_map['templates'] = templates
                    break
            continue
        value = config_data[key]
        if isinstance(value, DeepChainMap):
            default_value = default_config[key]
            # This condition only exists for the background key which is None in the defaults
            if default_value is not None:
                value = build_current_config(default_config[key], value)
        style_map.update({key: value})

    # Carry forward user-defined extension keys that the defaults have no schema for
    # (e.g. named text `styles`). They are taken wholesale from the highest-priority
    # layer that defines a non-empty value, rather than merged key-by-key.
    for mapping in config_data.maps:
        for key, value in mapping.items():
            if key in style_map or key in default_config:
                continue
            if key == 'layouts':
                # Slide layouts are merged by name across layers, so a document can
                # add layouts to those a project config file defines. A layout itself
                # is taken whole from the highest-priority layer that names it.
                merged = {}
                for layer in reversed(config_data.maps):
                    merged.update(layer.get('layouts') or {})
                if merged:
                    style_map[key] = merged
                continue
            if value:
                style_map[key] = value
    return style_map


def load_config_directory(config_dir: str | pathlib.Path | None) -> tuple[dict, dict, dict]:
    """
    Returns the config data for the configuration files contained within 'config_dir'.

    'config_dir': a directory containing a *.ymprint.yml file.
    """
    if config_dir is None:
        return {}, {}, {}
    config_dir = pathlib.Path(config_dir)
    dir_contents = list(config_dir.glob('*.ymprint.yml'))
    config_data = {}
    if len(dir_contents) == 1:
        config_data = load_yaml(dir_contents[0])
    if config_data is None: # Occurs when the file exists but is empty
        return {}, {}, {}
    style = {"_style": config_data.get("_style", {})}
    tablestyle = {"_tablestyle": config_data.get("_tablestyle", {})}
    doctemplate = {"_doc": config_data.get("_doc", {})}
    return (
        style, tablestyle, doctemplate
    )


def config_layer_paths(
    report_config_path: Optional[ConfigPath | Sequence[Optional[ConfigPath]]],
) -> list[pathlib.Path]:
    """Returns 'report_config_path' as a list of config layer paths, lowest priority first."""
    if report_config_path is None:
        return []
    if isinstance(report_config_path, (str, pathlib.Path)):
        report_config_path = [report_config_path]
    return [pathlib.Path(path) for path in report_config_path if path is not None]


def config_base_dir(config_path: ConfigPath) -> pathlib.Path:
    """The directory that `relative-to: config` paths in this config layer resolve against."""
    config_path = pathlib.Path(config_path)
    return config_path if config_path.is_dir() else config_path.parent


def load_config_layer(report_config_path: pathlib.Path) -> tuple[dict, dict, dict]:
    """
    Returns the (styles, tablestyles, doctemplate) config data of one config layer:
    a config file, or a directory containing a *.ymprint.yml file.
    """
    if not report_config_path.exists():
        raise FileNotFoundError(f"The supplied path for the report_config_path does not exist. Here is what you passed:\n\n{str(report_config_path.resolve())}")

    if report_config_path.is_file():
        # load_yaml returns None when the file exists but is empty; treat that as
        # "no config here" rather than crashing on the .get() lookups below.
        config_data = load_yaml(report_config_path) or {}
        layer = (
            config_data.get("_style", {}),
            config_data.get("_tablestyle", {}),
            config_data.get("_doc", {}),
        )
    else:
        styles, tablestyles, doctemplate = load_config_directory(report_config_path)
        layer = (styles.get("_style", {}), tablestyles.get("_tablestyle", {}), doctemplate.get("_doc", {}))
    styles, tablestyles, doctemplate = layer
    resolve_config_relative_backgrounds(doctemplate, config_base_dir(report_config_path))
    return {"_style": styles}, {"_tablestyle": tablestyles}, {"_doc": doctemplate}


def resolve_config_relative_backgrounds(doctemplate: dict, base_dir: pathlib.Path) -> None:
    """
    Rewrites the background paths in 'doctemplate' (in place) that resolve
    against the config file, `relative-to: config` or no `relative-to` at all,
    to absolute paths against 'base_dir'. With several config layers, "config"
    means the layer that defines the background, which is only known while
    loading it.
    """
    templates = (doctemplate or {}).get("templates") or {}
    for template in templates.values():
        background = (template or {}).get("background")
        if not isinstance(background, dict) or background.get("relative-to") not in ("config", None):
            continue
        background["filepath"] = str((base_dir / background["filepath"]).resolve())
        background["relative-to"] = None


# Folders found to hold no project config, with their modification time then.
# Finding a document's project lists every folder above it, and a render, each
# include and the project pane all do: on a network drive, a shared projects
# folder with hundreds of entries can take seconds to list. A long-running
# process (the daemon) lists each such folder once; adding or removing a file in
# a folder changes its modification time, so a folder changed since is listed
# again. One changed in the last few seconds isn't remembered: a coarse clock
# could give a config added in the same tick the same time.
_NO_CONFIG: dict[pathlib.Path, int] = {}
_SETTLED_NS = 5_000_000_000


def _configs_in(folder: pathlib.Path) -> list[pathlib.Path]:
    """The ``*.ymprint.yml`` files in 'folder', sorted; [] for a folder remembered without one."""
    try:
        mtime = folder.stat().st_mtime_ns
    except OSError:
        mtime = None
    if mtime is not None and _NO_CONFIG.get(folder) == mtime:
        return []
    matches = sorted(folder.glob("*.ymprint.yml"))
    if matches or mtime is None:
        _NO_CONFIG.pop(folder, None)
    elif time.time_ns() - mtime > _SETTLED_NS:
        _NO_CONFIG[folder] = mtime
    return matches


def locate_config_file(start_dir: pathlib.Path) -> Optional[pathlib.Path]:
    """Return the nearest ``*.ymprint.yml`` at or above ``start_dir`` as a full path."""
    for parent in [start_dir, *start_dir.parents]:
        matches = _configs_in(parent)
        if matches:
            return matches[0]
    return None
