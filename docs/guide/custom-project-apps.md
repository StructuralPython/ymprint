# Custom project apps

A project app is an application for a kind of project: design notes, inspection reports,
a calc package. It knows how a project of that kind starts and how its documents are
named and laid out. `des`, below, makes engineering design notes that grow into a project
one note at a time, each note reading the results of the notes before it.

The rule for a project app is:

> **An app may change how files are made, never how they render.**

Everything a render needs lives in the project: in its config, its data, its documents and
installed plugins. Then the project builds the same with `ym build` as with the app,
on any machine, today and in ten years, with or without the app installed.

| A project app can | It shouldn't |
| --- | --- |
| Start projects from a [project template](starting-a-project.md#project-templates) | Have a house style of its own (`config_path`) that projects don't hold |
| Name, number and template new documents ([`_add` rules](starting-a-project.md#add-rules-add), add hooks) | Fill in documents with render hooks (`before_render`, `on_context`, `after_render`) of its own. Name them in the project's [`_hooks`](starting-a-project.md#project-hooks-hooks) instead, so `ym` runs them too |
| Offer `build`, `graph` and `live`, which are `ym`'s | Render blocks that aren't built in or [installed plugins](../reference/api.md#plugin-blocks) |

`app.project_cli()` warns when an application breaks the rule, and
`app.render_differences()` lists why.

## des: a project template and four lines of Python

```python
# des.py
import pathlib
from ymprint import Ymprint

app = Ymprint(name="des", project_template=pathlib.Path(__file__).parent / "project-template")
cli = app.project_cli()
```

```text
project-template/
  config.yml           # house style, add rules, `project` data source
  project.yml          # name, number, client
  _des/letterhead.pdf  # the design-note sheet, with form fields for the title block
  _des/note.yml        # the note template
```

`config.yml` holds the house style, the add rules and the project's details:

<!-- snippet: skip a project template's config; it draws nothing -->
```yaml
_doc:
  page-size: a4
  templates:
    default:
      margins: {top: 140.0, left: 46.0, right: 112.0, bottom: 54.0}
      background:
        filepath: _des/letterhead.pdf
_add:
  documents:
    name: "DN{n:02d}-{name}"
    data: "DN{n:02d}"
    template: _des/note.yml
    notes: true
_data:
  project: project.yml
```

The note template says, in each note, everything the note needs: its title block fields,
mapped from the project's details by [`_vars`](variables.md#values-from-data), and its
units, set up in a hidden `_py` block:

<!-- snippet: skip a template; {{ new.* }} is filled in by add -->
```yaml
_vars:
  note_no: {{ new.data_name }}
  note_title: {{ new.title }}
  designer: {{ new.author }}
  date: {{ new.date }}
  name: "{{ project.name }}"
  number: "{{ project.number }}"
  client: "{{ project.client }}"

_export:
  title: $note_title

{{ new.title }}:
  - _py:
      echo: false
      source: |
        import forallpeople as si
        si.environment("structural", top_level=True)
  - _hc: |
      ## Inputs
```

The letterhead's form fields have plain names (`name`, `number`, `client`), so the same
sheet suits any project, and each note says where their values come from.

In a folder with no project, the first `des add deck-slab.yml` offers to start one. The
project config begins with `config.yml`, the template's other files are copied in, and the note is
written as `DN01-deck-slab.yml`, producing the data source `DN01`. The next note can use
`{{ DN01.w_D }}`, and `des build` (or `ym build`) builds the notes in the order they read
each other. Changing `project.yml` rebuilds every note; changing a load rebuilds the notes
that depend on it, and stops where a note's results come out the same.

Because the rules live in the project config, plain `ymproj add abutment.yml` continues a
des project too: it writes `DN05-abutment.yml` from the same template.

## When an app needs code

Add hooks (`before_add`, `add_template`, `after_add`) are still there for what a project template
can't say, such as asking a question or choosing a template. They run when files are made, so
they keep to the rule. For a block of your own, publish it as a
[plugin block](../reference/api.md#plugin-blocks) so that `ym` renders it too.
