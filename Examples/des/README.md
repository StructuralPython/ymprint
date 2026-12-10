# des: design notes that grow into a project

A small ymprint application, standing in for a design-notes tool. Each design note is a
YAML file. The first note starts a project, and later notes read earlier notes' results,
so the project becomes a web of linked notes as the work goes on.

des only changes how files are made, never how they render. Every project it makes is a
plain ymprint project: `ym build` builds it exactly as `des build` does, and plain
`ymproj add` continues it.

```
des.py                  the application: four lines of Python
project-template/       what a new project starts from
  config.yml            house style, add rules (DN01-...), the `project` data source
  project.yml           the project's name, number and client
  _des/letterhead.pdf   the design-note sheet, with form fields for the title block
  _des/note.yml         the note template
make_letterhead.py      draws project-template/_des/letterhead.pdf
riverside-footbridge/   a project made with it: four notes, a workbook and a CSV
```

## Running it

It needs ymprint with the `hc` and `xlsx` extras, beamz9000 and forallpeople:

```bash
uv pip install "ymprint[hc,xlsx]" "beamz9000[ymprint,pycba]" forallpeople
cd riverside-footbridge
ym build                    # or: python ../des.py build
ym graph                    # which note reads which
```

## How it works

- **A project by accident.** In a folder with no project, the first
  `python des.py add deck-slab.yml` offers to start one from the project template:
  `config.yml` becomes the project config, and `project.yml` and `_des/` are copied in.
- **Numbered notes.** The `_add` rules (copied in from `config.yml`) name the note
  `DN01-deck-slab.yml`, register it as the producer of the data source `DN01`, and start
  it from `_des/note.yml`, with a header listing the earlier notes and what each exports.
- **Every note is a data source.** A later note uses `{{ DN01.w_D }}` in text, `$DN01` in
  blocks and `DN01["w_D"]` in `_py` / `_hc`. The build orders the notes by what they read
  and rebuilds only those whose inputs changed.
- **The title block.** The letterhead's fields have plain names (`name`, `number`,
  `client`, `note_no`, ...). Each note fills them from its own `_vars`, the project ones
  from `project.yml`: `name: "{{ project.name }}"`. Changing `project.yml` rebuilds every
  note.
- **Units.** Each note sets up forallpeople's structural units in a hidden `_py` block at
  its top, written by the template, so the setup is in the note for anyone to see.

Data files are registered as they are: `python des.py add loads.xlsx --data loads` and
`python des.py add members.csv --data members`. A workbook reads as `{sheet: [rows]}` and a
CSV as `[rows]`, each row a mapping keyed by the header.
