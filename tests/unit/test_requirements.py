"""scripts/yt-dlp-updater gives requirements.txt to pip as constraints, which each need a name."""
import os

from packaging.requirements import Requirement

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_every_requirement_has_a_name():
    with open(os.path.join(ROOT, "requirements.txt")) as f:
        lines = [line.strip() for line in f if line.strip() and not line.startswith("#")]
    names = [Requirement(line).name for line in lines]
    assert "talking-pages" in names
