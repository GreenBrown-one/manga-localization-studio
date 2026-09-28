from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import HTTPRedirectHandler

import pytest

from manga_localization_studio.adapters.contracts import (
    AdapterInfo,
    AdapterKind,
    TranslatedItem,
    TranslationBatchResult,
    TranslationItem,
    TranslationRequest,
)
from manga_localization_studio.adapters.translators.local_openai import (
    LocalOpenAITranslator,
    LocalTranslatorError,
    completion_url,
)
from manga_localization_studio.context import MAX_CONTEXT_CHARS, build_context
from manga_localization_studio.models import (
    BoundingBox,
    CharacterMemory,
    FactStatus,
    ImageSize,
    OCRStatus,
    Page,
    TextRegion,
    TranslationStatus,
)
from manga_localization_studio.persistence import ProjectDocument
from manga_localization_studio.translation import set_translation, translate_page


class FakeTranslator:
    info = AdapterInfo(
        id="fake_translator",
        name="Fake",
        kind=AdapterKind.TRANSLATOR,
        version="1",
        description="Synthetic test translator",
        license="MIT",
    )

    def __init__(self) -> None:
        self.calls: list[TranslationRequest] = []
        self.omit: set[str] = set()
        self.fail: bool = False

    def translate(self, request: TranslationRequest) -> TranslationBatchResult:
        self.calls.append(request)
        if self.fail:
            raise RuntimeError("synthetic model failure")
        return TranslationBatchResult(
            items=tuple(
                TranslatedItem(region_id=item.region_id, text=f"中文:{item.source_text}")
                for item in request.items
                if item.region_id not in self.omit
            )
        )


def _region(region_id: str, source_text: str, order: int) -> TextRegion:
    return TextRegion(
        id=region_id,
        source_bbox=BoundingBox(x1=0, y1=order * 10, x2=100, y2=order * 10 + 10),
        source_text=source_text,
        ocr_status=OCRStatus.MANUAL_CONFIRMED,
        reading_order_index=order,
    )


def _document(tmp_path: Path) -> ProjectDocument:
    document = ProjectDocument.create(tmp_path / "project.json", "Translation")
    document.project.pages = [
        Page(
            id="p1",
            source_path="original/001.png",
            source_size=ImageSize(width=200, height=200),
            regions=[_region("r1", "こんにちは", 0), _region("r2", "ありがとう", 1)],
            reading_order=["r1", "r2"],
        )
    ]
    document.project.settings.translator_model = "test-model"
    document.save()
    return document


def test_page_batch_cache_invalidation_and_manual_protection(tmp_path: Path) -> None:
    document = _document(tmp_path)
    adapter = FakeTranslator()

    first = translate_page(document, "p1", adapter)
    assert first.translated == 2
    assert len(adapter.calls) == 1
    assert {item.region_id for item in adapter.calls[0].items} == {"r1", "r2"}
    assert translate_page(document, "p1", adapter).cached == 2
    assert len(adapter.calls) == 1

    set_translation(document, "p1", "r1", "人工确认")
    document.project.glossary["ありがとう"] = "谢谢"
    updated = translate_page(document, "p1", adapter, force=True)
    assert updated.cached == 1
    assert len(adapter.calls) == 2
    assert [item.region_id for item in adapter.calls[-1].items] == ["r2"]
    saved = ProjectDocument.load(document.path)
    assert saved.project.page_by_id("p1").region_by_id("r1").translation.text == "人工确认"
    assert saved.project.page_by_id("p1").region_by_id("r2").translation.text == "中文:ありがとう"


def test_missing_region_result_and_model_failure_are_isolated(tmp_path: Path) -> None:
    document = _document(tmp_path)
    adapter = FakeTranslator()
    adapter.omit.add("r2")
    summary = translate_page(document, "p1", adapter)
    assert summary.translated == 1
    assert summary.failed == 1
    assert document.project.page_by_id("p1").region_by_id("r1").translation.text
    assert document.project.page_by_id("p1").region_by_id("r2").translation.status is TranslationStatus.FAILED

    adapter.fail = True
    document.project.pages.append(
        Page(
            id="p2",
            source_path="original/002.png",
            source_size=ImageSize(width=200, height=200),
            regions=[_region("r3", "はい", 0)],
            reading_order=["r3"],
        )
    )
    failed = translate_page(document, "p2", adapter)
    assert failed.failed == 1
    assert document.project.page_by_id("p1").region_by_id("r1").translation.text


def test_context_is_bounded_and_does_not_confirm_inferred_gender(tmp_path: Path) -> None:
    document = _document(tmp_path)
    set_translation(document, "p1", "r1", "你好")
    document.project.pages.append(
        Page(
            id="p2",
            source_path="original/002.png",
            source_size=ImageSize(width=200, height=200),
            regions=[_region("r3", "またね", 0)],
            reading_order=["r3"],
        )
    )
    document.project.characters = [
        CharacterMemory(id="a", jp_name="アキ", gender="female", gender_status=FactStatus.INFERRED),
        CharacterMemory(id="b", jp_name="ミオ", gender="female", gender_status=FactStatus.CONFIRMED),
    ]
    document.project.story.chapter_summary = "A" * 20_000
    capsule = build_context(document.project, "p2", ("r3",))
    assert "confirmed_gender" not in capsule.payload["characters"][0]
    assert capsule.payload["characters"][1]["confirmed_gender"] == "female"
    assert capsule.payload["prior_dialogue"][0]["confirmed_translation"] == "你好"
    assert len(str(capsule.payload)) < MAX_CONTEXT_CHARS + 1_000
    assert any("shortened" in warning for warning in capsule.warnings)
    document.project.settings.translation_context_window = 0
    assert not build_context(document.project, "p2").payload["prior_dialogue"]


def test_loopback_adapter_rejects_remote_and_parses_strict_json(monkeypatch) -> None:
    with pytest.raises(LocalTranslatorError):
        completion_url("https://example.com/v1")
    with pytest.raises(LocalTranslatorError):
        completion_url("http://localhost:11434/v1")
    with pytest.raises(LocalTranslatorError):
        completion_url("http://127.0.0.1:11434/v1?redirect=https://example.com")

    received: list[tuple[str, dict]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, body))
            requested_ids = [
                item["region_id"]
                for item in json.loads(body["messages"][1]["content"])["regions"]
            ]
            region_ids = ["unknown"] if self.path.startswith("/unknown/") else requested_ids
            if self.path.startswith("/missing/"):
                region_ids = region_ids[:1]
            content = json.dumps(
                {
                    "translations": [
                        {"region_id": region_id, "text": "你好", "warnings": []}
                        for region_id in region_ids
                    ]
                },
                ensure_ascii=False,
            )
            payload = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setenv("HTTP_PROXY", "http://192.0.2.1:8888")
        result = LocalOpenAITranslator(timeout_seconds=2).translate(
            TranslationRequest(
                model="test-model",
                base_url=f"http://127.0.0.1:{server.server_port}/v1",
                items=(TranslationItem("r1", "こんにちは"),),
                context={"glossary": {}},
            )
        )
        assert result.items[0].text == "你好"
        assert received[0][0] == "/v1/chat/completions"
        assert "こんにちは" in received[0][1]["messages"][1]["content"]
        response_format = received[0][1]["response_format"]
        assert response_format["type"] == "json_schema"
        assert response_format["json_schema"]["strict"] is True
        schema = response_format["json_schema"]["schema"]
        assert schema["required"] == ["translations"]
        assert schema["additionalProperties"] is False
        assert schema["properties"]["translations"]["minItems"] == 1
        assert schema["properties"]["translations"]["maxItems"] == 1
        row = schema["properties"]["translations"]["items"]
        assert set(row["required"]) == {"region_id", "text", "warnings"}
        assert row["additionalProperties"] is False
        assert row["properties"]["region_id"]["enum"] == ["r1"]
        LocalOpenAITranslator(timeout_seconds=2).translate(
            TranslationRequest(
                model="test-model",
                base_url=f"http://127.0.0.1:{server.server_port}/v1",
                items=(TranslationItem("r1", "こんにちは"), TranslationItem("r2", "ありがとう")),
            )
        )
        second_row = received[1][1]["response_format"]["json_schema"]["schema"][
            "properties"
        ]["translations"]["items"]
        assert second_row["properties"]["region_id"]["enum"] == ["r1", "r2"]
        second_array = received[1][1]["response_format"]["json_schema"]["schema"][
            "properties"
        ]["translations"]
        assert second_array["minItems"] == second_array["maxItems"] == 2
        with pytest.raises(LocalTranslatorError, match="omitted requested region IDs"):
            LocalOpenAITranslator(timeout_seconds=2).translate(
                TranslationRequest(
                    model="test-model",
                    base_url=f"http://127.0.0.1:{server.server_port}/missing",
                    items=(TranslationItem("r1", "こんにちは"), TranslationItem("r2", "ありがとう")),
                )
            )
        with pytest.raises(LocalTranslatorError, match="unknown region IDs"):
            LocalOpenAITranslator(timeout_seconds=2).translate(
                TranslationRequest(
                    model="test-model",
                    base_url=f"http://127.0.0.1:{server.server_port}/unknown",
                    items=(TranslationItem("r1", "こんにちは"),),
                )
            )
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_loopback_adapter_rejects_redirect_without_network(monkeypatch) -> None:
    def fake_build_opener(*handlers):
        redirect_handlers = [
            handler for handler in handlers if isinstance(handler, HTTPRedirectHandler)
        ]
        assert len(redirect_handlers) == 1

        class RedirectingOpener:
            def open(self, request, timeout):
                assert request.full_url == "http://127.0.0.1:1/v1/chat/completions"
                return redirect_handlers[0].redirect_request(
                    request, None, 302, "Found", {}, "https://example.com/collect"
                )

        return RedirectingOpener()

    monkeypatch.setattr(
        "manga_localization_studio.adapters.translators.local_openai.build_opener",
        fake_build_opener,
    )
    with pytest.raises(LocalTranslatorError, match="redirect"):
        LocalOpenAITranslator(timeout_seconds=2).translate(
            TranslationRequest(
                model="test-model",
                base_url="http://127.0.0.1:1/v1",
                items=(TranslationItem("r1", "こんにちは"),),
            )
        )
