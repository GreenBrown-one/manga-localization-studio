"""Versioned, validated project data shared by every workflow stage.

The JSON model intentionally stays provider-neutral. Adapter-specific output is
normalised before it reaches these classes, which keeps project files readable and
lets providers be replaced without a migration.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Annotated
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

APP_VERSION = "0.3.0"
PROJECT_SCHEMA_VERSION = "3.0"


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


class OCRStatus(StrEnum):
    """OCR-specific states required by the M2 trust boundary."""

    PENDING = "pending"
    OK = "ok"
    WARNING = "warning"
    REVIEW_REQUIRED = "review_required"
    FAILED = "failed"
    MANUAL_CONFIRMED = "manual_confirmed"


class TranslationStatus(StrEnum):
    PENDING = "pending"
    TRANSLATED = "translated"
    VALIDATED = "validated"
    WARNING = "warning"
    REVIEW_REQUIRED = "review_required"
    MANUAL_CONFIRMED = "manual_confirmed"
    FAILED = "failed"


class BubbleKind(StrEnum):
    SPEECH = "speech"
    NARRATION = "narration"
    SFX = "sfx"
    UNKNOWN = "unknown"


class FactStatus(StrEnum):
    CONFIRMED = "confirmed"
    INFERRED = "inferred"
    UNKNOWN = "unknown"


class TextOrientation(StrEnum):
    UNKNOWN = "unknown"
    HORIZONTAL = "horizontal"
    VERTICAL = "vertical"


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


class BoundingBox(StrictModel):
    """Inclusive-exclusive pixel bounds in an explicitly named coordinate space."""

    x1: Annotated[int, Field(ge=0)]
    y1: Annotated[int, Field(ge=0)]
    x2: Annotated[int, Field(gt=0)]
    y2: Annotated[int, Field(gt=0)]

    @model_validator(mode="after")
    def ordered_coordinates(self) -> BoundingBox:
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("bounding box must have positive width and height")
        return self

    @property
    def width(self) -> int:
        return self.x2 - self.x1

    @property
    def height(self) -> int:
        return self.y2 - self.y1

    @property
    def area(self) -> int:
        return self.width * self.height

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.x1, self.y1, self.x2, self.y2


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


class Panel(StrictModel):
    """A page panel; layout geometry is expressed in Clean coordinates."""

    id: str = Field(min_length=1, max_length=200)
    clean_bbox: BoundingBox
    source_bbox: BoundingBox | None = None
    confidence: Annotated[float, Field(ge=0, le=1)] = 0.0
    status: ProcessingStatus = ProcessingStatus.NEEDS_REVIEW


class Bubble(StrictModel):
    """A candidate text container in Clean coordinates."""

    id: str = Field(min_length=1, max_length=200)
    panel_id: str | None = None
    polygon: list[tuple[int, int]] = Field(min_length=3)
    safe_polygon: list[tuple[int, int]] = Field(default_factory=list)
    kind: BubbleKind = BubbleKind.UNKNOWN
    confidence: Annotated[float, Field(ge=0, le=1)] = 0.0
    status: ProcessingStatus = ProcessingStatus.NEEDS_REVIEW

    @field_validator("polygon", "safe_polygon")
    @classmethod
    def nonnegative_points(cls, value: list[tuple[int, int]]) -> list[tuple[int, int]]:
        if any(x < 0 or y < 0 for x, y in value):
            raise ValueError("polygon coordinates must be nonnegative")
        if value and len(value) < 3:
            raise ValueError("a nonempty polygon needs at least three points")
        return value


class TranslationRecord(StrictModel):
    text: str = ""
    status: TranslationStatus = TranslationStatus.PENDING
    adapter_id: str | None = None
    adapter_version: str | None = None
    model: str | None = None
    input_hash: str | None = None
    source_text_snapshot: str = ""
    warnings: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=utc_now)


class LayoutRecord(StrictModel):
    """Deterministic editable drawing parameters, always in Clean coordinates."""

    clean_bbox: BoundingBox
    lines: list[str] = Field(default_factory=list)
    orientation: TextOrientation = TextOrientation.HORIZONTAL
    font_path: str
    font_size: Annotated[int, Field(gt=0)]
    line_spacing: Annotated[float, Field(gt=0)] = 1.2
    rotation_degrees: float = 0.0
    fill: str = "#000000"
    stroke_fill: str = "#ffffff"
    stroke_width: Annotated[int, Field(ge=0)] = 0
    status: ProcessingStatus = ProcessingStatus.NEEDS_REVIEW
    warning: str | None = None


class CharacterMemory(StrictModel):
    id: str = Field(min_length=1, max_length=200)
    jp_name: str = ""
    zh_name: str = ""
    gender: str | None = None
    gender_status: FactStatus = FactStatus.UNKNOWN
    speech_style: str | None = None


class StoryMemory(StrictModel):
    chapter_summary: str = ""
    recent_dialogue: list[str] = Field(default_factory=list)
    important_events: list[str] = Field(default_factory=list)
    relationships: list[str] = Field(default_factory=list)


class TextRegion(StrictModel):
    """Durable detector/OCR output with a permanent region ID."""

    id: str = Field(min_length=1, max_length=200)
    source_bbox: BoundingBox
    clean_bbox: BoundingBox | None = None
    mask_path: str | None = None
    orientation: TextOrientation = TextOrientation.UNKNOWN
    orientation_confidence: Annotated[float, Field(ge=0, le=1)] = 0.0
    detection_confidence: Annotated[float, Field(ge=0, le=1)] = 0.0
    detection_status: ProcessingStatus = ProcessingStatus.PENDING
    detector_id: str | None = None
    detector_version: str | None = None
    detection_input_hash: str | None = None
    active: bool = True
    source_text: str = ""
    ocr_status: OCRStatus = OCRStatus.PENDING
    ocr_adapter_id: str | None = None
    ocr_adapter_version: str | None = None
    ocr_input_hash: str | None = None
    ocr_confidence: Annotated[float | None, Field(ge=0, le=1)] = None
    cross_check_adapter_id: str | None = None
    cross_check_text: str | None = None
    panel_id: str | None = None
    bubble_id: str | None = None
    reading_order_index: Annotated[int | None, Field(ge=0)] = None
    translation: TranslationRecord | None = None
    layout: LayoutRecord | None = None
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("mask_path")
    @classmethod
    def normalize_mask_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("mask path cannot be empty")
        return str(PurePosixPath(value.replace("\\", "/")))


class DetectionRunRecord(StrictModel):
    adapter_id: str
    adapter_version: str
    input_hash: str
    status: ProcessingStatus
    region_count: Annotated[int, Field(ge=0)] = 0
    warnings: list[str] = Field(default_factory=list)
    completed_at: datetime = Field(default_factory=utc_now)


class OCRRunRecord(StrictModel):
    adapter_id: str
    adapter_version: str
    cross_check_adapter_id: str | None = None
    status: ProcessingStatus
    attempted: Annotated[int, Field(ge=0)] = 0
    ok: Annotated[int, Field(ge=0)] = 0
    warnings: Annotated[int, Field(ge=0)] = 0
    review_required: Annotated[int, Field(ge=0)] = 0
    failed: Annotated[int, Field(ge=0)] = 0
    cached: Annotated[int, Field(ge=0)] = 0
    completed_at: datetime = Field(default_factory=utc_now)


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
    regions: list[TextRegion] = Field(default_factory=list)
    panels: list[Panel] = Field(default_factory=list)
    bubbles: list[Bubble] = Field(default_factory=list)
    reading_order: list[str] = Field(default_factory=list)
    structure_input_hash: str | None = None
    next_region_index: Annotated[int, Field(ge=1)] = 1
    detection_run: DetectionRunRecord | None = None
    ocr_run: OCRRunRecord | None = None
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
    def validate_page(self) -> Page:
        if self.clean_path is None:
            if self.pairing_method is not PairingMethod.UNPAIRED:
                raise ValueError("an unpaired page cannot have a pairing method")
            if self.registration is not None:
                raise ValueError("an unpaired page cannot have registration data")
        elif self.clean_size is None:
            raise ValueError("clean_size is required when clean_path is present")
        region_ids = [region.id for region in self.regions]
        if len(region_ids) != len(set(region_ids)):
            raise ValueError("region IDs must be unique within a page")
        panel_ids = [panel.id for panel in self.panels]
        bubble_ids = [bubble.id for bubble in self.bubbles]
        if len(panel_ids) != len(set(panel_ids)) or len(bubble_ids) != len(set(bubble_ids)):
            raise ValueError("panel and bubble IDs must be unique within a page")
        if len(self.reading_order) != len(set(self.reading_order)):
            raise ValueError("reading order cannot repeat a region")
        if any(region_id not in region_ids for region_id in self.reading_order):
            raise ValueError("reading order references an unknown region")
        if any(bubble.panel_id is not None and bubble.panel_id not in panel_ids for bubble in self.bubbles):
            raise ValueError("bubble references an unknown panel")
        for region in self.regions:
            if region.panel_id is not None and region.panel_id not in panel_ids:
                raise ValueError(f"region {region.id!r} references an unknown panel")
            if region.bubble_id is not None and region.bubble_id not in bubble_ids:
                raise ValueError(f"region {region.id!r} references an unknown bubble")
            source = region.source_bbox
            if region.detection_status is not ProcessingStatus.NEEDS_REVIEW and (
                source.x2 > self.source_size.width or source.y2 > self.source_size.height
            ):
                raise ValueError(f"region {region.id!r} exceeds the Source image bounds")
            # A pairing change deliberately retains the last Clean-space geometry
            # for inspection, even while the page temporarily has no Clean image.
            if (
                region.clean_bbox is not None
                and self.clean_size is not None
                and region.detection_status is not ProcessingStatus.NEEDS_REVIEW
            ):
                clean = region.clean_bbox
                if clean.x2 > self.clean_size.width or clean.y2 > self.clean_size.height:
                    raise ValueError(f"region {region.id!r} exceeds the Clean image bounds")
        return self

    def active_regions(self) -> list[TextRegion]:
        return [region for region in self.regions if region.active]

    def region_by_id(self, region_id: str) -> TextRegion:
        for region in self.regions:
            if region.id == region_id:
                return region
        raise KeyError(region_id)

    def allocate_region_id(self) -> str:
        while True:
            candidate = f"{self.id}_region_{self.next_region_index:04d}"
            self.next_region_index += 1
            if all(region.id != candidate for region in self.regions):
                return candidate


class ProjectSettings(StrictModel):
    phash_accept_threshold: Annotated[float, Field(ge=0, le=1)] = 0.84
    phash_review_threshold: Annotated[float, Field(ge=0, le=1)] = 0.68
    feature_accept_threshold: Annotated[float, Field(ge=0, le=1)] = 0.30
    registration_max_error: Annotated[float, Field(gt=0)] = 5.0
    recurse_folders: bool = True
    detector_adapter_id: str = "original_clean_diff"
    ocr_adapter_id: str = "manga_ocr"
    cross_check_ocr_adapter_id: str | None = None
    detection_diff_threshold: Annotated[int, Field(ge=1, le=255)] = 28
    detection_min_component_area: Annotated[int, Field(ge=1)] = 6
    detection_min_region_area: Annotated[int, Field(ge=1)] = 120
    detection_grouping_gap: Annotated[int, Field(ge=1, le=200)] = 18
    detection_padding: Annotated[int, Field(ge=0, le=200)] = 8
    detection_match_iou: Annotated[float, Field(ge=0, le=1)] = 0.35
    ocr_cross_check_threshold: Annotated[float, Field(ge=0, le=1)] = 0.82
    translator_adapter_id: str = "local_openai"
    translator_model: str = ""
    translator_base_url: str = "http://127.0.0.1:11434/v1"
    translation_context_window: Annotated[int, Field(ge=0, le=30)] = 8

    @model_validator(mode="after")
    def validate_settings(self) -> ProjectSettings:
        if self.phash_review_threshold > self.phash_accept_threshold:
            raise ValueError("review threshold cannot exceed accept threshold")
        if (
            self.cross_check_ocr_adapter_id is not None
            and self.cross_check_ocr_adapter_id == self.ocr_adapter_id
        ):
            raise ValueError("cross-check OCR adapter must differ from the primary adapter")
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
    glossary: dict[str, str] = Field(default_factory=dict)
    characters: list[CharacterMemory] = Field(default_factory=list)
    story: StoryMemory = Field(default_factory=StoryMemory)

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
        self.schema_version = PROJECT_SCHEMA_VERSION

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
