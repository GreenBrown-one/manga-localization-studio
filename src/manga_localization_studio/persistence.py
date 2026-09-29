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
        document.project.touch()
        payload = document.project.model_dump_json(indent=2) + "\n"
        # Exclusive creation closes the check-then-write race. A normal save is
        # intentionally reserved for a document that was already opened.
        try:
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        except FileExistsError as exc:
            raise ProjectValidationError(f"Project already exists: {target}") from exc
        except OSError as exc:
            raise ProjectValidationError(f"Cannot create project {target}: {exc}") from exc
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                output.write(payload)
                output.flush()
                os.fsync(output.fileno())
        except OSError as exc:
            raise ProjectValidationError(f"Cannot create project {target}: {exc}") from exc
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
        try:
            # In-place edits to nested lists and dictionaries bypass assignment validation.
            # Revalidate the whole document before replacing the last good on-disk copy.
            validated = Project.model_validate(self.project.model_dump(mode="python"))
        except ValidationError as exc:
            raise ProjectValidationError(f"Cannot save invalid project {self.path}: {exc}") from exc
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = validated.model_dump_json(indent=2)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            with temporary.open("w", encoding="utf-8") as output:
                output.write(payload + "\n")
                output.flush()
                os.fsync(output.fileno())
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
