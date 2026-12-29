"""Code belongs to a release. The working tree, Git common directory and preferences do not."""
from pathlib import Path
import re

HERE = Path(__file__).resolve().parents[1]
BUNDLE = HERE.parents[2]
RUNTIME_ID = None
if (re.fullmatch("[0-9a-f]{64}", BUNDLE.name) and BUNDLE.parent.name == "releases"
        and BUNDLE.parent.parent.parent == Path.home().resolve() / ".local/share/hive/runtime"
        and HERE == BUNDLE / "template/workflow/engine"):
    RUNTIME_ID = BUNDLE.name


def engine():
    return HERE if RUNTIME_ID else Path.cwd() / "workflow/engine"


def project(legacy):
    return Path.cwd() if RUNTIME_ID else legacy
