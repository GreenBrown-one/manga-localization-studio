"""Versioned, validated project data model for milestones M0 and M1."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Annotated
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

APP_VERSION = "0.1.0"
PROJECT_SCHEMA_VERSION = "1.0"


def utc_now() -> datetime:
    return datetime.now(UTC)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class ProcessingStatus(StrEnum):
    PENDING = "pending"
    SUCCESS = "success"
    WARNING = "warning"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"
    MANUAL_CONFIRMED = "manual_confirmed"


class PairingMethod(StrEnum):
    UNPAIRED = "unpaired"
    FILENAME = "filename"
    PHASH = "phash"
    FEATURE = "feature"
    MANUAL = "manual"


class RegistrationMethod(StrEnum):
    SIFT = "sift"
    ORB = "orb"


class TransformKind(StrEnum):
    AFFINE = "affine"
    HOMOGRAPHY = "homography"


class ImageSize(StrictModel):
    width: Annotated[int, Field(gt=0)]
    height: Annotated[int, Field(gt=0)]


class RegistrationRecord(StrictModel):
    method: RegistrationMethod
    transform_kind: TransformKind
    matrix: list[list[float]]
    source_size: ImageSize
    clean_size: ImageSize
    match_count: Annotated[int, Field(ge=0)] = 0
    inlier_count: Annotated[int, Field(ge=0)] = 0
    median_reprojection_error: Annotated[float | None, Field(ge=0)] = None
    status: ProcessingStatus = ProcessingStatus.PENDING
    warning: str | None = None
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("matrix")
    @classmethod
    def validate_matrix(cls, value: list[list[float]]) -> list[list[float]]:
        if len(value) != 3 or any(len(row) != 3 for row in value):
            raise ValueError("registration matrix must be 3x3")
        return value

    @model_validator(mode="after")
    def validate_counts(self) -> RegistrationRecord:
        if self.inlier_count > self.match_count:
            raise ValueError("inlier_count cannot exceed match_count")
        return self


class Page(StrictModel):
    id: str
    source_path: str
    source_size: ImageSize
    clean_path: str | None = None
    clean_size: ImageSize | None = None
    pairing_method: PairingMethod = PairingMethod.UNPAIRED
    pairing_confidence: Annotated[float, Field(ge=0, le=1)] = 0.0
    pairing_status: ProcessingStatus = ProcessingStatus.PENDING
    registration: RegistrationRecord | None = None
    warnings: list[str] = Field(default_factory=list)

    @field_validator("source_path", "clean_path")
    @classmethod
    def normalize_paths(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("image path cannot be empty")
        return str(PurePosixPath(value.replace("\\", "/")))

    @model_validator(mode="after")
    def validate_pair(self) -> Page:
        if self.clean_path is None:
            if self.pairing_method is not PairingMethod.UNPAIRED:
                raise ValueError("an unpaired page cannot have a pairing method")
            if self.registration is not None:
                raise ValueError("an unpaired page cannot have registration data")
        elif self.clean_size is None:
            raise ValueError("clean_size is required when clean_path is present")
        return self


class ProjectSettings(StrictModel):
    phash_accept_threshold: Annotated[float, Field(ge=0, le=1)] = 0.84
    phash_review_threshold: Annotated[float, Field(ge=0, le=1)] = 0.68
    feature_accept_threshold: Annotated[float, Field(ge=0, le=1)] = 0.30
    registration_max_error: Annotated[float, Field(gt=0)] = 5.0
    recurse_folders: bool = True

    @model_validator(mode="after")
    def validate_thresholds(self) -> ProjectSettings:
        if self.phash_review_threshold > self.phash_accept_threshold:
            raise ValueError("review threshold cannot exceed accept threshold")
        return self


class Project(StrictModel):
    schema_version: str = PROJECT_SCHEMA_VERSION
    app_version: str = APP_VERSION
    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str = Field(min_length=1, max_length=200)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    original_dir: str | None = None
    clean_dir: str | None = None
    pages: list[Page] = Field(default_factory=list)
    settings: ProjectSettings = Field(default_factory=ProjectSettings)

    @field_validator("schema_version")
    @classmethod
    def supported_schema(cls, value: str) -> str:
        if value != PROJECT_SCHEMA_VERSION:
            raise ValueError(
                f"unsupported schema version {value!r}; expected {PROJECT_SCHEMA_VERSION!r}"
            )
        return value

    @field_validator("original_dir", "clean_dir")
    @classmethod
    def normalize_dirs(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return str(PurePosixPath(value.replace("\\", "/")))

    @model_validator(mode="after")
    def unique_page_ids(self) -> Project:
        ids = [page.id for page in self.pages]
        if len(ids) != len(set(ids)):
            raise ValueError("page IDs must be unique")
        return self

    def touch(self) -> None:
        self.updated_at = utc_now()
        self.app_version = APP_VERSION

    def page_by_id(self, page_id: str) -> Page:
        for page in self.pages:
            if page.id == page_id:
                return page
        raise KeyError(page_id)

    def clone(self) -> Project:
        return self.model_copy(deep=True)


def make_page_id(project_id: str, source_key: str) -> str:
    """Create a deterministic ID only when a page is first imported."""

    namespace = UUID(project_id)
    token = uuid5(namespace, source_key.casefold()).hex[:12]
    return f"page_{token}"


def project_json_schema() -> dict:
    return Project.model_json_schema()
