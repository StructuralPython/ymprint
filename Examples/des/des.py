"""
des: engineering design notes, one YAML file each, that grow into a project.

    python des.py add deck-slab.yml       # the first note starts the project
    python des.py add stringers.yml       # DN02, which can read DN01's results
    python des.py add loads.xlsx --data loads
    python des.py build                   # renders what changed, in order

des is a project template (project-template/): a house style and note numbering
for the project config, the letterhead, a note template and project.yml. Projects
it makes are plain ymprint projects, so `ym build` builds them the same way.
"""
import pathlib

from ymprint import Ymprint

app = Ymprint(name="des", project_template=pathlib.Path(__file__).parent / "project-template")
cli = app.project_cli()

if __name__ == "__main__":
    cli()
