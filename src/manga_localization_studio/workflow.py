"""M0/M1 project operations shared by CLI and desktop UI."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .errors import RegistrationError
from .models import ProcessingStatus
from .pairing import PairingSummary, auto_pair, import_original_folder, set_clean_folder
from .persistence import ProjectDocument
from .registration import register_files


@dataclass(frozen=True, slots=True)
class RegistrationSummary:
    attempted: int
    succeeded: int
    needs_review: int
    failed: int


class ProjectWorkflow:
    def __init__(self, document: ProjectDocument):
        self.document = document

    def load_original(self, folder: Path | str) -> int:
        count = import_original_folder(self.document, folder)
        self.document.save()
        return count

    def load_clean(self, folder: Path | str) -> int:
        count = set_clean_folder(self.document, folder)
        self.document.save()
        return count

    def pair(self) -> PairingSummary:
        summary = auto_pair(self.document)
        self.document.save()
        return summary

    def register_page(self, page_id: str) -> ProcessingStatus:
        page = self.document.project.page_by_id(page_id)
        source_path = self.document.resolve_path(page.source_path)
        clean_path = self.document.resolve_path(page.clean_path)
        if source_path is None or clean_path is None:
            raise RegistrationError(f"Page {page_id} is not paired")
        try:
            record = register_files(
                source_path,
                clean_path,
                max_error=self.document.project.settings.registration_max_error,
            )
            page.registration = record
            page.warnings = [item for item in page.warnings if not item.startswith("Registration:")]
            if record.warning:
                page.warnings.append(f"Registration: {record.warning}")
        except RegistrationError as exc:
            page.registration = None
            page.warnings = [item for item in page.warnings if not item.startswith("Registration:")]
            page.warnings.append(f"Registration: {exc}")
            self.document.save()
            raise
        self.document.save()
        return record.status

    def register_all(
        self,
        progress: Callable[[int, int, str], bool] | None = None,
    ) -> RegistrationSummary:
        pages = [page for page in self.document.project.pages if page.clean_path is not None]
        succeeded = 0
        needs_review = 0
        failed = 0
        for index, page in enumerate(pages, start=1):
            if progress is not None and not progress(index, len(pages), page.id):
                break
            try:
                status = self.register_page(page.id)
                if status is ProcessingStatus.SUCCESS:
                    succeeded += 1
                else:
                    needs_review += 1
            except RegistrationError:
                failed += 1
        return RegistrationSummary(
            attempted=succeeded + needs_review + failed,
            succeeded=succeeded,
            needs_review=needs_review,
            failed=failed,
        )
