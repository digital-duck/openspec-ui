"""Shared test scaffolding."""

from pathlib import Path

from openspec_ui.config import Settings


def settings_for(tmp_path: Path) -> Settings:
    return Settings(database_url=f"sqlite:///{tmp_path / 'db.sqlite'}", worktree_dir=tmp_path / "wts",
                    settings_file=tmp_path / "settings.yaml")
