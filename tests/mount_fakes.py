"""Synthetic Linux mount IDs for temporary storage in application and browser tests."""

from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch


@contextmanager
def fake_mounts(rows):
    def lookup(path):
        if not path.exists():
            raise FileNotFoundError(path)
        for row in sorted(rows, key=lambda row: len(Path(row["path"]).parts), reverse=True):
            if path.is_relative_to(row["path"]):
                return row["id"]
        return None

    with (patch("mediaagent.paths.topology.local_mounts", return_value=rows),
          patch("mediaagent.paths.topology._mount_id", side_effect=lookup)):
        yield
