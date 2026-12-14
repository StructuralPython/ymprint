# Editor support

ymprint can write a [JSON Schema](https://json-schema.org/) for your documents. An editor
that reads it checks a document as you type: it underlines a misspelt block or field, or a
value of the wrong kind, and it suggests blocks and their fields, with their descriptions,
as you write. You find the mistake while you're writing, not when the PDF fails to build.

The schema covers:

- every block of the application (`ym`, or a [custom application](custom-applications.md))
  and of the plugins installed with it, such as `_hc` or `_beam`;
- each block's fields: their types, which are required and the values allowed;
- `_ul`, `_ol` and `_include`; in a project's schema file, `_include` also suggests the
  project's partials and, inside `with:`, each one's parameters (see
  [Describing a partial](partials.md#describing-a-partial));
- the front matter: `_doc`, `_style`, `_tablestyle`, `_vars`, `_data` and `_export`.

Headings and text are free, and any value in a block may be a `$var`.

## In a project: nothing to do

In a [project](starting-a-project.md), `add` does it for you. A new document starts with a
line that points editors at the project's schema:

```text
$ ymproj add reports/beam_check.yml
Created reports/beam_check.yml.
Registered in bridge.ymprint.yml: `_build.documents`: reports/beam_check.yml
Editors check it against bridge/ym.schema.json.
```

<!-- snippet: skip an editor modeline; it draws nothing -->
```yaml
# yaml-language-server: $schema=../ym.schema.json
Beam check:
  - Start writing your report here.
```

- **The schema file** is `ym.schema.json` at the project root, next to the project
  config. A custom application writes its own, named after it: `des add` writes
  `des.schema.json`.
- **The line** is a comment: ymprint ignores it. The path in it is relative to the
  document, so the project can move.
- **Keeping it current.** `add` writes the schema file if it isn't there and refreshes it
  if it is. `ym build` refreshes it too, so it follows the plugins you install or update,
  and the partials and parameters you add.
- **Opting out.** `add --no-schema` leaves the line out. A document template that has its
  own `yaml-language-server` line keeps it.

### Documents written before `add` did this

`ymproj schema` brings an older project up to date. It writes the project's schema file, or
refreshes it, and starts every document that has no `yaml-language-server` line yet with
one. That covers build documents, other documents under the project, and the partials
`_data` names. Before changing anything it lists the documents and asks:

```text
$ ymproj schema
Schema file: ym.schema.json (write).
These get a first line naming the schema:
  calcs/bar_b1.yml
  lib/rect_section.yml
Go ahead? [Y/n]:
Wrote ym.schema.json; 2 documents pointed at it.
```

`--dry-run` only lists them, and `--yes` doesn't ask. A document that already has a line
keeps it, whatever it names. Data files, the project config, hidden folders and the build
folder are left alone. The line goes first, with the file's line endings, so a partial's
description (its first comment lines) is unchanged. For a custom application whose command
also renders, such as `des`, the command is `des project-schema`, since `des schema`
prints the schema.

Commit the schema file with the project, so the editor checks documents as soon as someone
clones it. It reflects the plugins installed where it was last written: when a colleague's
plugin versions differ, their next `add` or `ym build` rewrites it, and the diff shows what
changed.

## Outside a project

Write the schema yourself, then add the line to the document:

```bash
ym schema -o ym.schema.json
```

<!-- snippet: skip an editor modeline; it draws nothing -->
```yaml
# yaml-language-server: $schema=ym.schema.json
```

Run `ym schema` again after installing or updating a plugin. A custom application has the
same command (`calcsheet schema -o calcsheet.schema.json`). `--sources` lists where each
block's schema came from; see [`ym schema`](../reference/cli.md#ym-schema).

## VS Code

1. Install the **YAML** extension by Red Hat (`redhat.vscode-yaml`). It reads the
   `yaml-language-server` line; no other set-up is needed.
2. Open a document. Mistakes are underlined, and the Problems panel lists them.

What it shows:

| You write | VS Code says |
| --- | --- |
| `_tabel: {data: $rows}` | Not a block or document key: ymprint would render it as a heading. Blocks: ... |
| `_code: {source: x, size: big}` | Incorrect type. Expected "number". |
| `_hrule: {cap: flat}` | Value is not accepted. Valid values: "square", "round", "butt". |
| `_p: {style: fine-print}` | Missing property "content". |
| `_img: {src: photo.png}` | `src` is deprecated: use `source`. |

- **Completion:** <kbd>Ctrl</kbd>+<kbd>Space</kbd> after `_` lists the blocks; inside a
  block, it lists the block's fields.
- **Hover** over a block or a field to read its description.

### Documents without the line

In a project, [`ymproj schema`](#documents-written-before-add-did-this) adds the line to every
document that lacks it. Outside a project, either add it at the top of each document, or
map the schema to them in the workspace settings, `.vscode/settings.json`:

```json
{
  "yaml.schemas": {
    "./ym.schema.json": ["reports/**/*.yml", "slides/*.yml"]
  }
}
```

Name the folders that hold documents. A pattern as wide as `**/*.yml` also matches the
project config and YAML data files, which aren't documents, and the editor would flag them.

## Other editors

- **Neovim, Helix, Zed, Sublime Text and Emacs** use the same YAML language server
  ([yaml-language-server](https://github.com/redhat-developer/yaml-language-server)), so
  the `yaml-language-server` line works once it is set up for YAML files.
- **PyCharm and other JetBrains IDEs:** add the schema under *Settings → Languages &
  Frameworks → Schemas and DTDs → JSON Schema Mappings*, with the schema file and the
  folders or file patterns of your documents.

## Checking without an editor

`ym convert` checks each block's value as it renders, with the same rules, so a document
that the editor accepts renders without value errors. The schema is for writing, not a
replacement for rendering.
