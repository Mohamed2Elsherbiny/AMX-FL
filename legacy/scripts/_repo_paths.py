"""
Shared path resolution for the reproducibility scripts.

Scripts live in <repo>/code/scripts/. This module locates the repository root by
walking upward until it finds the marker directories (data/ and paper/), so the
scripts work regardless of the current working directory.
"""
from pathlib import Path


def find_repo_root(start: Path) -> Path:
    p = start.resolve()
    for cand in [p] + list(p.parents):
        if (cand / "data").is_dir() and (cand / "paper").is_dir():
            return cand
    # Fallback: two levels up from code/scripts/
    return start.resolve().parent.parent.parent


REPO_ROOT = find_repo_root(Path(__file__))
DATA_DIR = REPO_ROOT / "data"
RESULTS_DIR = REPO_ROOT / "data" / "results"
ARTIFACTS_DIR = REPO_ROOT / "artifacts"
CODE_DIR = REPO_ROOT / "code"
VR_CHATROOM_DIR = REPO_ROOT / "code" / "vr_chatroom"
SCRIPTS_DIR = REPO_ROOT / "code" / "scripts"
