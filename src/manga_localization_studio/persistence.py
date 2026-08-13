"""Atomic project.json persistence and portable path handling."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from .errors import ProjectValidationError
from .migrations import migrate_project_data
from .models import Project


@dataclass(slots=True)
class ProjectDocument:
    project: Project
    path: Path
    migrated_from: str | None = None

    @property
    def root(self) -> Path:
        return self.path.parent

    @classmethod
    def create(cls, path: Path | str, name: str) -> ProjectDocument:
        target = Path(path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        document = cls(project=Project(name=name), path=target)
        document.save()
        return document

    @classmethod
    def load(cls, path: Path | str) -> ProjectDocument:
        target = Path(path).expanduser().resolve()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            migrated, migrated_from = migrate_project_data(raw)
            project = Project.model_validate(migrated)
        except (OSError, json.JSONDecodeError, ValidationError, ValueError) as exc:
            raise ProjectValidationError(f"Cannot open project {target}: {exc}") from exc
        return cls(project=project, path=target, migrated_from=migrated_from)

    def save(self) -> None:
        self.project.touch()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = self.project.model_dump_json(indent=2)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            temporary.write_text(payload + "\n", encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            raise ProjectValidationError(f"Cannot save project {self.path}: {exc}") from exc

    def resolve_path(self, stored_path: str | None) -> Path | None:
        if stored_path is None:
            return None
        candidate = Path(stored_path)
        if candidate.is_absolute():
            return candidate
        return (self.root / candidate).resolve()

    def store_path(self, path: Path | str) -> str:
        target = Path(path).expanduser().resolve()
        try:
            return target.relative_to(self.root).as_posix()
        except ValueError:
            return target.as_posix()


def write_schema(path: Path | str) -> None:
    from .models import project_json_schema

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(project_json_schema(), indent=2) + "\n", encoding="utf-8")
