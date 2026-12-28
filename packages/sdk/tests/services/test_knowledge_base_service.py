"""Unit tests for KnowledgeBaseService (list, plain text/document/data lookup CRUD, probe)."""

from __future__ import annotations

import pytest
from _shared.mock_clients import mock_executor

from pipefy_sdk.graphql_executor import GraphQLResult
from pipefy_sdk.queries.knowledge_base_queries import (
    CREATE_AI_KNOWLEDGE_BASE_DOCUMENT_MUTATION,
    GET_DATA_LOOKUP_SOURCE_FIELDS_QUERY,
)
from pipefy_sdk.services import knowledge_base_service as kb_module
from pipefy_sdk.services.knowledge_base_service import (
    MAX_KB_DESCRIPTION_LENGTH,
    MAX_KB_NAME_LENGTH,
    MAX_PLAIN_TEXT_CONTENT_LENGTH,
    KnowledgeBaseService,
)
from pipefy_sdk.services.types import KnowledgeBaseDocumentUploadError

DOCUMENT_FULL = {
    "id": "kb-2",
    "name": "Handbook",
    "description": "Company handbook",
    "content": "https://app.pipefy.com/storage/v1/signed/orgs/o/uploads/u/h.pdf?sig=x",
    "updatedAt": "2026-07-16T00:00:00Z",
}

_UPLOAD_URL = "https://pipefy-prd.s3.amazonaws.com/orgs/o/uploads/u/h.pdf?X-Amz=1"
_DOWNLOAD_URL = (
    "https://app.pipefy.com/storage/v1/signed/orgs/o/uploads/u/h.pdf?signature=x"
)
_PDF_BYTES = b"%PDF-1.4 fake pdf body"


class _FakeUploader:
    """S3Uploader test double: records the PUT and returns a canned result."""

    def __init__(self, result: dict | None = None, error: Exception | None = None):
        self.result = result if result is not None else {"status_code": 200}
        self.error = error
        self.calls: list[dict] = []

    async def put(self, *, url: str, bytes_: bytes, content_type: str | None) -> dict:
        self.calls.append({"url": url, "bytes_": bytes_, "content_type": content_type})
        if self.error is not None:
            raise self.error
        return self.result


def _write_pdf(tmp_path, name: str = "handbook.pdf", data: bytes = _PDF_BYTES):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _create_flow_executor():
    """Executor whose three ``execute_query`` calls drive a full create flow."""
    return mock_executor(
        side_effect=[
            {"pipe": {"organization": {"id": "300123456", "uuid": "org-uuid"}}},
            {"createPresignedUrl": {"url": _UPLOAD_URL, "downloadUrl": _DOWNLOAD_URL}},
            {"createAiKnowledgeBaseDocument": {"knowledgeBaseDocument": DOCUMENT_FULL}},
        ]
    )


def _create_document_calls(executor):
    """The document-create mutation calls: the consumer of a successful PUT."""
    return [
        call
        for call in executor.execute_query.await_args_list
        if call.args[0] is CREATE_AI_KNOWLEDGE_BASE_DOCUMENT_MUTATION
    ]


PLAIN_TEXT_NODE = {
    "id": "kb-1",
    "type": "knowledge_base_plain_texts",
    "name": "Onboarding",
    "description": "How to onboard",
    "updatedAt": "2026-07-17T00:00:00Z",
}

DOCUMENT_NODE = {
    "id": "kb-2",
    "type": "knowledge_base_documents",
    "name": "Handbook",
    "description": "PDF",
    "updatedAt": "2026-07-16T00:00:00Z",
}

PLAIN_TEXT_FULL = {
    "id": "kb-1",
    "name": "Onboarding",
    "description": "How to onboard",
    "content": "Step 1...",
    "updatedAt": "2026-07-17T00:00:00Z",
}


class TestGetAiKnowledgeBases:
    @pytest.mark.anyio
    async def test_returns_items(self):
        executor = mock_executor({"aiKnowledgeBases": [PLAIN_TEXT_NODE, DOCUMENT_NODE]})
        service = KnowledgeBaseService(executor=executor)

        items = await service.get_ai_knowledge_bases("pipe-uuid-1")

        assert items == [PLAIN_TEXT_NODE, DOCUMENT_NODE]
        _, variables = executor.execute_query.await_args.args
        assert variables == {"pipeUuid": "pipe-uuid-1"}

    @pytest.mark.anyio
    async def test_null_list_yields_empty(self):
        executor = mock_executor({"aiKnowledgeBases": None})
        service = KnowledgeBaseService(executor=executor)

        assert await service.get_ai_knowledge_bases("pipe-uuid-1") == []

    @pytest.mark.anyio
    async def test_blank_pipe_uuid_rejected_before_wire(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="pipe_uuid"):
            await service.get_ai_knowledge_bases("   ")
        executor.execute_query.assert_not_awaited()


class TestGetAiKnowledgeBasePlainText:
    @pytest.mark.anyio
    async def test_returns_plain_text(self):
        executor = mock_executor({"aiKnowledgeBasePlainText": PLAIN_TEXT_FULL})
        service = KnowledgeBaseService(executor=executor)

        result = await service.get_ai_knowledge_base_plain_text("kb-1", "pipe-uuid-1")

        assert result == PLAIN_TEXT_FULL
        _, variables = executor.execute_query.await_args.args
        assert variables == {"id": "kb-1", "pipeUuid": "pipe-uuid-1"}

    @pytest.mark.anyio
    async def test_null_yields_empty_dict(self):
        executor = mock_executor({"aiKnowledgeBasePlainText": None})
        service = KnowledgeBaseService(executor=executor)

        assert await service.get_ai_knowledge_base_plain_text("kb-x", "p") == {}


class TestCreatePlainText:
    @pytest.mark.anyio
    async def test_wraps_input_and_returns_payload(self):
        executor = mock_executor(
            {
                "createAiKnowledgeBasePlainText": {
                    "knowledgeBasePlainText": PLAIN_TEXT_FULL
                }
            }
        )
        service = KnowledgeBaseService(executor=executor)

        result = await service.create_ai_knowledge_base_plain_text(
            "pipe-uuid-1",
            name="Onboarding",
            content="Step 1...",
            description="How to onboard",
        )

        assert result == PLAIN_TEXT_FULL
        _, variables = executor.execute_query.await_args.args
        assert variables == {
            "input": {
                "pipeUuid": "pipe-uuid-1",
                "name": "Onboarding",
                "content": "Step 1...",
                "description": "How to onboard",
            }
        }

    @pytest.mark.anyio
    @pytest.mark.parametrize("field", ["name", "content", "description"])
    async def test_blank_required_field_rejected_before_wire(self, field):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)
        kwargs = {
            "name": "n",
            "content": "c",
            "description": "d",
            field: "   ",
        }

        with pytest.raises(ValueError, match=field):
            await service.create_ai_knowledge_base_plain_text("p", **kwargs)
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_content_over_limit_rejected(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="3500"):
            await service.create_ai_knowledge_base_plain_text(
                "p",
                name="n",
                content="x" * (MAX_PLAIN_TEXT_CONTENT_LENGTH + 1),
                description="d",
            )
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_description_over_limit_rejected(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="300"):
            await service.create_ai_knowledge_base_plain_text(
                "p",
                name="n",
                content="c",
                description="y" * (MAX_KB_DESCRIPTION_LENGTH + 1),
            )
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_name_over_limit_rejected(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="80"):
            await service.create_ai_knowledge_base_plain_text(
                "p",
                name="n" * (MAX_KB_NAME_LENGTH + 1),
                content="c",
                description="d",
            )
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_content_at_limit_accepted(self):
        executor = mock_executor(
            {
                "createAiKnowledgeBasePlainText": {
                    "knowledgeBasePlainText": PLAIN_TEXT_FULL
                }
            }
        )
        service = KnowledgeBaseService(executor=executor)

        await service.create_ai_knowledge_base_plain_text(
            "p",
            name="n",
            content="x" * MAX_PLAIN_TEXT_CONTENT_LENGTH,
            description="d",
        )
        executor.execute_query.assert_awaited_once()

    @pytest.mark.anyio
    async def test_null_payload_without_errors_is_a_failure(self):
        executor = mock_executor(
            {"createAiKnowledgeBasePlainText": {"knowledgeBasePlainText": None}}
        )
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="no plain text payload"):
            await service.create_ai_knowledge_base_plain_text(
                "p", name="n", content="c", description="d"
            )


class TestUpdatePlainText:
    @pytest.mark.anyio
    async def test_only_sends_provided_fields(self):
        executor = mock_executor(
            {
                "updateAiKnowledgeBasePlainText": {
                    "knowledgeBasePlainText": PLAIN_TEXT_FULL
                }
            }
        )
        service = KnowledgeBaseService(executor=executor)

        await service.update_ai_knowledge_base_plain_text(
            "kb-1", "pipe-uuid-1", content="New content"
        )

        _, variables = executor.execute_query.await_args.args
        assert variables == {
            "input": {
                "pipeUuid": "pipe-uuid-1",
                "plainTextId": "kb-1",
                "content": "New content",
            }
        }

    @pytest.mark.anyio
    async def test_no_fields_rejected_before_wire(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="at least one"):
            await service.update_ai_knowledge_base_plain_text("kb-1", "pipe-uuid-1")
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_provided_field_validated(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="3500"):
            await service.update_ai_knowledge_base_plain_text(
                "kb-1", "p", content="x" * (MAX_PLAIN_TEXT_CONTENT_LENGTH + 1)
            )
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_name_over_limit_rejected(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="80"):
            await service.update_ai_knowledge_base_plain_text(
                "kb-1", "p", name="n" * (MAX_KB_NAME_LENGTH + 1)
            )
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_null_payload_without_errors_is_a_failure(self):
        executor = mock_executor(
            {"updateAiKnowledgeBasePlainText": {"knowledgeBasePlainText": None}}
        )
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="no plain text payload"):
            await service.update_ai_knowledge_base_plain_text("kb-1", "p", content="c")


class TestDeletePlainText:
    @pytest.mark.anyio
    async def test_success(self):
        executor = mock_executor(
            {"deleteAiKnowledgeBasePlainText": {"success": True, "errors": []}}
        )
        service = KnowledgeBaseService(executor=executor)

        result = await service.delete_ai_knowledge_base_plain_text("kb-1", "p")

        assert result == {"success": True, "errors": []}
        _, variables = executor.execute_query.await_args.args
        assert variables == {"input": {"pipeUuid": "p", "plainTextId": "kb-1"}}

    @pytest.mark.anyio
    async def test_failure_surfaces_errors(self):
        executor = mock_executor(
            {"deleteAiKnowledgeBasePlainText": {"success": False, "errors": ["nope"]}}
        )
        service = KnowledgeBaseService(executor=executor)

        result = await service.delete_ai_knowledge_base_plain_text("kb-1", "p")

        assert result == {"success": False, "errors": ["nope"]}


class TestValidateKnowledgeBaseAccess:
    @pytest.mark.anyio
    async def test_green_probe_reports_count_and_read_only_note(self):
        executor = mock_executor(
            execute_result=GraphQLResult(
                data={"aiKnowledgeBases": [PLAIN_TEXT_NODE, DOCUMENT_NODE]}, errors=[]
            )
        )
        service = KnowledgeBaseService(executor=executor)

        probe = await service.validate_knowledge_base_access("pipe-uuid-1")

        assert probe["ok"] is True
        assert probe["knowledge_base_count"] == 2
        assert "read access only" in probe["note"].lower()
        assert "manage_ai_agents" in probe["note"]

    @pytest.mark.anyio
    async def test_empty_list_is_still_ok(self):
        executor = mock_executor(
            execute_result=GraphQLResult(data={"aiKnowledgeBases": []}, errors=[])
        )
        service = KnowledgeBaseService(executor=executor)

        probe = await service.validate_knowledge_base_access("pipe-uuid-1")

        assert probe["ok"] is True
        assert probe["knowledge_base_count"] == 0

    @pytest.mark.anyio
    async def test_permission_denied_maps_to_structured_problem(self):
        executor = mock_executor(
            execute_result=GraphQLResult(
                data={"aiKnowledgeBases": None},
                errors=[
                    {
                        "message": "Permission denied",
                        "extensions": {
                            "code": "PERMISSION_DENIED",
                            "correlation_id": "corr-9",
                        },
                    }
                ],
            )
        )
        service = KnowledgeBaseService(executor=executor)

        probe = await service.validate_knowledge_base_access("pipe-uuid-1")

        assert probe["ok"] is False
        assert probe["problem"]["kind"] == "permission_denied"
        assert probe["problem"]["correlation_id"] == "corr-9"

    @pytest.mark.anyio
    async def test_not_found_maps_to_structured_problem(self):
        executor = mock_executor(
            execute_result=GraphQLResult(
                data={"aiKnowledgeBases": None},
                errors=[
                    {
                        "message": "Couldn't find Pipe with uuid bogus",
                        "extensions": {"code": "RESOURCE_NOT_FOUND"},
                    }
                ],
            )
        )
        service = KnowledgeBaseService(executor=executor)

        probe = await service.validate_knowledge_base_access("bogus")

        assert probe["ok"] is False
        assert probe["problem"]["kind"] == "not_found"

    @pytest.mark.anyio
    async def test_partial_errors_alongside_data_stay_visible(self):
        executor = mock_executor(
            execute_result=GraphQLResult(
                data={"aiKnowledgeBases": [PLAIN_TEXT_NODE]},
                errors=[
                    {
                        "message": "Permission denied",
                        "extensions": {"code": "PERMISSION_DENIED"},
                    }
                ],
            )
        )
        service = KnowledgeBaseService(executor=executor)

        probe = await service.validate_knowledge_base_access("pipe-uuid-1")

        assert probe["ok"] is True
        assert probe["problem"]["kind"] == "permission_denied"
        assert "also carried GraphQL errors" in probe["note"]

    @pytest.mark.anyio
    async def test_null_data_without_errors_reports_runtime_problem(self):
        executor = mock_executor(
            execute_result=GraphQLResult(data={"aiKnowledgeBases": None}, errors=[])
        )
        service = KnowledgeBaseService(executor=executor)

        probe = await service.validate_knowledge_base_access("pipe-uuid-1")

        assert probe["ok"] is False
        assert probe["problem"]["kind"] == "runtime"


class TestGetDocument:
    @pytest.mark.anyio
    async def test_returns_document(self):
        executor = mock_executor({"aiKnowledgeBaseDocument": DOCUMENT_FULL})
        service = KnowledgeBaseService(executor=executor)

        result = await service.get_ai_knowledge_base_document("kb-2", "pipe-uuid-1")

        assert result == DOCUMENT_FULL
        _, variables = executor.execute_query.await_args.args
        assert variables == {"id": "kb-2", "pipeUuid": "pipe-uuid-1"}

    @pytest.mark.anyio
    async def test_null_yields_empty_dict(self):
        executor = mock_executor({"aiKnowledgeBaseDocument": None})
        service = KnowledgeBaseService(executor=executor)

        assert await service.get_ai_knowledge_base_document("kb-x", "p") == {}


class TestCreateDocument:
    @pytest.mark.anyio
    async def test_full_pipeline_sends_expected_wire_calls(self, tmp_path):
        executor = _create_flow_executor()
        uploader = _FakeUploader()
        service = KnowledgeBaseService(executor=executor, s3_uploader=uploader)
        pdf = _write_pdf(tmp_path)

        result = await service.create_ai_knowledge_base_document(
            "pipe-uuid-1",
            name="Handbook",
            description="Company handbook",
            file_path=pdf,
        )

        assert result == DOCUMENT_FULL
        calls = executor.execute_query.await_args_list
        # 1) resolve org from pipe uuid
        assert calls[0].args[1] == {"id": "pipe-uuid-1"}
        # 2) presign with the resolved org id, file name, pdf type, and byte length
        assert calls[1].args[1] == {
            "organizationId": "300123456",
            "fileName": "handbook.pdf",
            "contentType": "application/pdf",
            "contentLength": len(_PDF_BYTES),
        }
        # 3) create mutation stores the persistent download URL as documentUrl
        assert calls[2].args[1] == {
            "input": {
                "pipeUuid": "pipe-uuid-1",
                "name": "Handbook",
                "description": "Company handbook",
                "documentUrl": _DOWNLOAD_URL,
            }
        }
        # the bytes were PUT to the single-use upload URL, not the download URL
        assert uploader.calls == [
            {
                "url": _UPLOAD_URL,
                "bytes_": _PDF_BYTES,
                "content_type": "application/pdf",
            }
        ]

    @pytest.mark.anyio
    async def test_non_pdf_rejected_at_file_read_before_any_io(self, tmp_path):
        executor = _create_flow_executor()
        uploader = _FakeUploader()
        service = KnowledgeBaseService(executor=executor, s3_uploader=uploader)
        txt = _write_pdf(tmp_path, name="notes.txt")

        with pytest.raises(KnowledgeBaseDocumentUploadError) as exc_info:
            await service.create_ai_knowledge_base_document(
                "p", name="n", description="d", file_path=txt
            )

        assert exc_info.value.step == "file_read"
        assert ".pdf" in str(exc_info.value)
        executor.execute_query.assert_not_awaited()
        assert uploader.calls == []

    @pytest.mark.anyio
    async def test_uppercase_pdf_extension_accepted(self, tmp_path):
        executor = _create_flow_executor()
        service = KnowledgeBaseService(executor=executor, s3_uploader=_FakeUploader())
        pdf = _write_pdf(tmp_path, name="Handbook.PDF")

        result = await service.create_ai_knowledge_base_document(
            "p", name="n", description="d", file_path=pdf
        )

        assert result == DOCUMENT_FULL

    @pytest.mark.anyio
    async def test_size_cap_rejected_at_file_read(self, tmp_path, monkeypatch):
        monkeypatch.setattr(kb_module, "MAX_DOCUMENT_SIZE_BYTES", 8)
        executor = _create_flow_executor()
        uploader = _FakeUploader()
        service = KnowledgeBaseService(executor=executor, s3_uploader=uploader)
        pdf = _write_pdf(tmp_path, data=b"%PDF-1.4 this is well over eight bytes")

        with pytest.raises(KnowledgeBaseDocumentUploadError) as exc_info:
            await service.create_ai_knowledge_base_document(
                "p", name="n", description="d", file_path=pdf
            )

        assert exc_info.value.step == "file_read"
        executor.execute_query.assert_not_awaited()
        assert uploader.calls == []

    @pytest.mark.anyio
    @pytest.mark.parametrize("field", ["name", "description"])
    async def test_blank_required_field_rejected_before_io(self, tmp_path, field):
        executor = _create_flow_executor()
        uploader = _FakeUploader()
        service = KnowledgeBaseService(executor=executor, s3_uploader=uploader)
        pdf = _write_pdf(tmp_path)
        kwargs = {"name": "n", "description": "d", field: "   "}

        with pytest.raises(ValueError, match=field):
            await service.create_ai_knowledge_base_document(
                "p", file_path=pdf, **kwargs
            )
        executor.execute_query.assert_not_awaited()
        assert uploader.calls == []

    @pytest.mark.anyio
    async def test_description_over_limit_rejected(self, tmp_path):
        executor = _create_flow_executor()
        service = KnowledgeBaseService(executor=executor, s3_uploader=_FakeUploader())
        pdf = _write_pdf(tmp_path)

        with pytest.raises(ValueError, match="300"):
            await service.create_ai_knowledge_base_document(
                "p",
                name="n",
                description="y" * (MAX_KB_DESCRIPTION_LENGTH + 1),
                file_path=pdf,
            )
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_name_over_limit_rejected(self, tmp_path):
        executor = _create_flow_executor()
        uploader = _FakeUploader()
        service = KnowledgeBaseService(executor=executor, s3_uploader=uploader)
        pdf = _write_pdf(tmp_path)

        with pytest.raises(ValueError, match="80"):
            await service.create_ai_knowledge_base_document(
                "p",
                name="n" * (MAX_KB_NAME_LENGTH + 1),
                description="d",
                file_path=pdf,
            )
        executor.execute_query.assert_not_awaited()
        assert uploader.calls == []

    @pytest.mark.anyio
    async def test_org_resolution_failure_tagged_presigned_url(self, tmp_path):
        executor = mock_executor(side_effect=[{"pipe": None}])
        uploader = _FakeUploader()
        service = KnowledgeBaseService(executor=executor, s3_uploader=uploader)
        pdf = _write_pdf(tmp_path)

        with pytest.raises(KnowledgeBaseDocumentUploadError) as exc_info:
            await service.create_ai_knowledge_base_document(
                "p", name="n", description="d", file_path=pdf
            )

        assert exc_info.value.step == "presigned_url"
        assert uploader.calls == []

    @pytest.mark.anyio
    async def test_missing_upload_url_tagged_presigned_url(self, tmp_path):
        executor = mock_executor(
            side_effect=[
                {"pipe": {"organization": {"id": "300123456"}}},
                {"createPresignedUrl": {"url": None, "downloadUrl": _DOWNLOAD_URL}},
            ]
        )
        uploader = _FakeUploader()
        service = KnowledgeBaseService(executor=executor, s3_uploader=uploader)
        pdf = _write_pdf(tmp_path)

        with pytest.raises(KnowledgeBaseDocumentUploadError) as exc_info:
            await service.create_ai_knowledge_base_document(
                "p", name="n", description="d", file_path=pdf
            )

        assert exc_info.value.step == "presigned_url"
        assert uploader.calls == []

    @pytest.mark.anyio
    async def test_s3_failure_tagged_and_carries_snippet(self, tmp_path):
        executor = mock_executor(
            side_effect=[
                {"pipe": {"organization": {"id": "300123456"}}},
                {
                    "createPresignedUrl": {
                        "url": _UPLOAD_URL,
                        "downloadUrl": _DOWNLOAD_URL,
                    }
                },
            ]
        )
        uploader = _FakeUploader(
            result={"status_code": 403, "body_snippet": "AccessDenied"}
        )
        service = KnowledgeBaseService(executor=executor, s3_uploader=uploader)
        pdf = _write_pdf(tmp_path)

        with pytest.raises(KnowledgeBaseDocumentUploadError) as exc_info:
            await service.create_ai_knowledge_base_document(
                "p", name="n", description="d", file_path=pdf
            )

        assert exc_info.value.step == "s3_upload"
        assert exc_info.value.status_code == 403
        assert exc_info.value.body_snippet == "AccessDenied"
        assert _create_document_calls(executor) == []

    @pytest.mark.anyio
    async def test_s3_put_exception_tagged_s3_upload(self, tmp_path):
        """A raising PUT (transport error, allowlist rejection) carries the step tag."""
        executor = mock_executor(
            side_effect=[
                {"pipe": {"organization": {"id": "300123456"}}},
                {
                    "createPresignedUrl": {
                        "url": _UPLOAD_URL,
                        "downloadUrl": _DOWNLOAD_URL,
                    }
                },
            ]
        )
        uploader = _FakeUploader(error=ConnectionError("connection reset by peer"))
        service = KnowledgeBaseService(executor=executor, s3_uploader=uploader)
        pdf = _write_pdf(tmp_path)

        with pytest.raises(KnowledgeBaseDocumentUploadError) as exc_info:
            await service.create_ai_knowledge_base_document(
                "p", name="n", description="d", file_path=pdf
            )

        assert exc_info.value.step == "s3_upload"
        assert "connection reset by peer" in str(exc_info.value)
        # the create mutation (third call) never ran
        assert executor.execute_query.await_count == 2

    @pytest.mark.anyio
    @pytest.mark.parametrize("status", [301, 302, 303, 307, 308, 404, 500])
    async def test_non_2xx_put_never_reaches_the_create_mutation(
        self, tmp_path, status
    ):
        """A redirect never stored the PDF, so it must fail like a 4xx/5xx does.

        Registering the document would point the knowledge base at an object
        that was never written.
        """
        executor = mock_executor(
            side_effect=[
                {"pipe": {"organization": {"id": "300123456"}}},
                {
                    "createPresignedUrl": {
                        "url": _UPLOAD_URL,
                        "downloadUrl": _DOWNLOAD_URL,
                    }
                },
            ]
        )
        uploader = _FakeUploader(result={"status_code": status})
        service = KnowledgeBaseService(executor=executor, s3_uploader=uploader)
        pdf = _write_pdf(tmp_path)

        with pytest.raises(KnowledgeBaseDocumentUploadError) as exc_info:
            await service.create_ai_knowledge_base_document(
                "p", name="n", description="d", file_path=pdf
            )

        assert exc_info.value.step == "s3_upload"
        assert exc_info.value.status_code == status
        assert exc_info.value.body_snippet is None
        assert _create_document_calls(executor) == []

    @pytest.mark.anyio
    @pytest.mark.parametrize("status", [200, 201, 204])
    async def test_2xx_put_proceeds_to_the_create_mutation(self, tmp_path, status):
        """Every 2xx means the bytes landed, so the document is registered."""
        executor = _create_flow_executor()
        service = KnowledgeBaseService(
            executor=executor, s3_uploader=_FakeUploader(result={"status_code": status})
        )
        pdf = _write_pdf(tmp_path)

        result = await service.create_ai_knowledge_base_document(
            "p", name="n", description="d", file_path=pdf
        )

        assert result == DOCUMENT_FULL
        assert len(_create_document_calls(executor)) == 1

    @pytest.mark.anyio
    async def test_create_mutation_failure_tagged_kb_create(self, tmp_path):
        executor = mock_executor(
            side_effect=[
                {"pipe": {"organization": {"id": "300123456"}}},
                {
                    "createPresignedUrl": {
                        "url": _UPLOAD_URL,
                        "downloadUrl": _DOWNLOAD_URL,
                    }
                },
                RuntimeError("mutation boom"),
            ]
        )
        service = KnowledgeBaseService(executor=executor, s3_uploader=_FakeUploader())
        pdf = _write_pdf(tmp_path)

        with pytest.raises(KnowledgeBaseDocumentUploadError) as exc_info:
            await service.create_ai_knowledge_base_document(
                "p", name="n", description="d", file_path=pdf
            )

        assert exc_info.value.step == "kb_create"


class TestUpdateDocument:
    @pytest.mark.anyio
    async def test_only_sends_provided_fields(self):
        executor = mock_executor(
            {"updateAiKnowledgeBaseDocument": {"knowledgeBaseDocument": DOCUMENT_FULL}}
        )
        service = KnowledgeBaseService(executor=executor)

        await service.update_ai_knowledge_base_document(
            "kb-2", "pipe-uuid-1", name="New name"
        )

        _, variables = executor.execute_query.await_args.args
        assert variables == {
            "input": {
                "pipeUuid": "pipe-uuid-1",
                "documentId": "kb-2",
                "name": "New name",
            }
        }

    @pytest.mark.anyio
    async def test_no_fields_rejected_before_wire(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="at least one"):
            await service.update_ai_knowledge_base_document("kb-2", "pipe-uuid-1")
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_description_over_limit_rejected(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="300"):
            await service.update_ai_knowledge_base_document(
                "kb-2", "p", description="y" * (MAX_KB_DESCRIPTION_LENGTH + 1)
            )
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_name_over_limit_rejected(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="80"):
            await service.update_ai_knowledge_base_document(
                "kb-2", "p", name="n" * (MAX_KB_NAME_LENGTH + 1)
            )
        executor.execute_query.assert_not_awaited()


class TestDeleteDocument:
    @pytest.mark.anyio
    async def test_success(self):
        executor = mock_executor(
            {"deleteAiKnowledgeBaseDocument": {"success": True, "errors": []}}
        )
        service = KnowledgeBaseService(executor=executor)

        result = await service.delete_ai_knowledge_base_document("kb-2", "p")

        assert result == {"success": True, "errors": []}
        _, variables = executor.execute_query.await_args.args
        assert variables == {"input": {"pipeUuid": "p", "documentId": "kb-2"}}

    @pytest.mark.anyio
    async def test_failure_surfaces_errors(self):
        executor = mock_executor(
            {"deleteAiKnowledgeBaseDocument": {"success": False, "errors": ["nope"]}}
        )
        service = KnowledgeBaseService(executor=executor)

        result = await service.delete_ai_knowledge_base_document("kb-2", "p")

        assert result == {"success": False, "errors": ["nope"]}


DATA_LOOKUP_FULL = {
    "id": "kb-3",
    "name": "Order lookup",
    "description": "Find orders by customer email",
    "sourceRepoId": "301234567",
    "searchQuery": None,
    "outputFields": ["title", "status"],
    "updatedAt": "2026-07-18T00:00:00Z",
}

STATIC_CONDITION = {"field": "title", "operator": "ilike", "value": "urgent"}
AI_CONDITION = {
    "field": "customer_email",
    "operator": "eq",
    "usingFillWithAi": True,
    "inputName": "Customer email",
    "inputType": "text",
    "inputDescription": "The customer's email address",
}


CUSTOMER_EMAIL_UUID = "550e8400-e29b-41d4-a716-446655440201"
TAGS_UUID = "550e8400-e29b-41d4-a716-446655440202"
SOURCE_FIELDS = {
    "pipes": [
        {
            "id": "301234567",
            "start_form_fields": [
                {"id": "customer_email", "uuid": CUSTOMER_EMAIL_UUID, "type": "email"}
            ],
            "phases": [
                {
                    "fields": [
                        {"id": "status", "uuid": "phase-field-uuid", "type": "select"},
                        {"id": "tags", "uuid": TAGS_UUID, "type": "label_select"},
                    ]
                }
            ],
        }
    ]
}


class TestGetDataLookup:
    @pytest.mark.anyio
    async def test_returns_data_lookup(self):
        executor = mock_executor({"aiKnowledgeBaseDataLookup": DATA_LOOKUP_FULL})
        service = KnowledgeBaseService(executor=executor)

        result = await service.get_ai_knowledge_base_data_lookup("kb-3", "pipe-uuid-1")

        assert result == DATA_LOOKUP_FULL
        _, variables = executor.execute_query.await_args.args
        assert variables == {"id": "kb-3", "pipeUuid": "pipe-uuid-1"}

    @pytest.mark.anyio
    async def test_null_yields_empty_dict(self):
        executor = mock_executor({"aiKnowledgeBaseDataLookup": None})
        service = KnowledgeBaseService(executor=executor)

        assert await service.get_ai_knowledge_base_data_lookup("kb-x", "p") == {}

    @pytest.mark.anyio
    async def test_blank_ids_rejected_before_wire(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="data_lookup_id"):
            await service.get_ai_knowledge_base_data_lookup("  ", "p")
        executor.execute_query.assert_not_awaited()


_CREATE_RESPONSE = {
    "createAiKnowledgeBaseDataLookup": {"knowledgeBaseDataLookup": DATA_LOOKUP_FULL}
}


def _data_lookup_create_executor():
    """Executor whose create mutation succeeds with ``DATA_LOOKUP_FULL``."""
    return mock_executor(_CREATE_RESPONSE)


def _source_read_then_create_executor():
    """Executor that answers the source fields read, then the create mutation."""
    return mock_executor(side_effect=[SOURCE_FIELDS, _CREATE_RESPONSE])


class TestCreateDataLookup:
    def _service(self, executor):
        return KnowledgeBaseService(executor=executor)

    async def _create(self, service, **overrides):
        kwargs = {
            "name": "Order lookup",
            "description": "Find orders",
            "source_repo_id": "301234567",
            "output_fields": ["title"],
            "conditions": [dict(STATIC_CONDITION)],
        }
        kwargs.update(overrides)
        return await service.create_ai_knowledge_base_data_lookup("p", **kwargs)

    @pytest.mark.anyio
    async def test_create_sends_serialized_definition(self):
        executor = _source_read_then_create_executor()
        service = self._service(executor)

        result = await self._create(
            service, conditions=[dict(STATIC_CONDITION), dict(AI_CONDITION)]
        )

        assert result == DATA_LOOKUP_FULL
        _, variables = executor.execute_query.await_args.args
        assert variables == {
            "input": {
                "pipeUuid": "p",
                "name": "Order lookup",
                "description": "Find orders",
                "sourceRepoId": "301234567",
                "outputFields": ["title"],
                "conditions": [
                    {
                        "field": "title",
                        "operator": "ilike",
                        "value": "urgent",
                        "usingFillWithAi": False,
                        "attribute": "TITLE",
                    },
                    {
                        "field": "customer_email",
                        "operator": "eq",
                        "usingFillWithAi": True,
                        "inputName": "Customer email",
                        "inputType": "text",
                        "inputDescription": "The customer's email address",
                        "fieldUuid": CUSTOMER_EMAIL_UUID,
                    },
                ],
                "searchQuery": "records",
            }
        }

    @pytest.mark.anyio
    async def test_custom_field_reads_source_fields_once(self):
        executor = _source_read_then_create_executor()
        service = self._service(executor)

        await self._create(
            service,
            conditions=[dict(AI_CONDITION), {**STATIC_CONDITION, "field": "status"}],
        )

        read_query, read_variables = executor.execute_query.await_args_list[0].args
        assert read_query is GET_DATA_LOOKUP_SOURCE_FIELDS_QUERY
        assert read_variables == {"ids": ["301234567"]}
        assert executor.execute_query.await_count == 2
        _, variables = executor.execute_query.await_args.args
        uuids = [c["fieldUuid"] for c in variables["input"]["conditions"]]
        assert uuids == [CUSTOMER_EMAIL_UUID, "phase-field-uuid"]

    @pytest.mark.anyio
    async def test_fixed_slugs_read_source_and_get_attributes(self):
        executor = _source_read_then_create_executor()
        service = self._service(executor)

        await self._create(
            service,
            conditions=[
                dict(STATIC_CONDITION),
                {"field": "created_by", "operator": "eq", "value": "42"},
            ],
        )

        assert executor.execute_query.await_count == 2
        _, variables = executor.execute_query.await_args.args
        conditions = variables["input"]["conditions"]
        assert conditions[0]["attribute"] == "TITLE"
        assert conditions[1]["attribute"] == "CREATOR"

    @pytest.mark.anyio
    async def test_given_attributes_skip_source_read(self):
        executor = _data_lookup_create_executor()
        service = self._service(executor)

        await self._create(
            service,
            conditions=[
                {**STATIC_CONDITION, "attribute": "TITLE"},
                {
                    "field": "labels",
                    "operator": "contains",
                    "value": "x",
                    "attribute": "LABELS",
                },
            ],
        )

        assert executor.execute_query.await_count == 1
        _, variables = executor.execute_query.await_args.args
        assert variables["input"]["conditions"][1]["attribute"] == "LABELS"

    @pytest.mark.anyio
    async def test_given_field_uuid_reads_source_once_for_its_type(self):
        executor = _source_read_then_create_executor()
        service = self._service(executor)

        await self._create(
            service,
            conditions=[
                {**AI_CONDITION, "fieldUuid": CUSTOMER_EMAIL_UUID},
                {
                    "field": "tags",
                    "operator": "contains",
                    "value": "x",
                    "fieldUuid": TAGS_UUID,
                },
            ],
        )

        assert executor.execute_query.await_count == 2
        read_query, _ = executor.execute_query.await_args_list[0].args
        assert read_query is GET_DATA_LOOKUP_SOURCE_FIELDS_QUERY
        _, variables = executor.execute_query.await_args.args
        uuids = [c["fieldUuid"] for c in variables["input"]["conditions"]]
        assert uuids == [CUSTOMER_EMAIL_UUID, TAGS_UUID]

    @pytest.mark.anyio
    async def test_contains_on_list_field_sent(self):
        executor = _source_read_then_create_executor()
        service = self._service(executor)

        await self._create(
            service,
            conditions=[
                {"field": "tags", "operator": "contains", "value": "x"},
                {"field": "assignees", "operator": "contains", "value": "y"},
            ],
        )

        _, variables = executor.execute_query.await_args.args
        conditions = variables["input"]["conditions"]
        assert [c["operator"] for c in conditions] == ["contains", "contains"]
        assert conditions[0]["fieldUuid"] == TAGS_UUID
        assert conditions[1]["attribute"] == "ASSIGNEES"

    @pytest.mark.anyio
    async def test_contains_on_text_field_rejected_before_write(self):
        executor = _source_read_then_create_executor()
        service = self._service(executor)

        with pytest.raises(ValueError) as exc:
            await self._create(
                service,
                conditions=[
                    {**STATIC_CONDITION, "operator": "contains"},
                    {"field": "tags", "operator": "eq", "value": "x"},
                ],
            )
        message = str(exc.value)
        assert "conditions[0].operator 'contains' on field 'title'" in message
        assert "Use ilike" in message
        assert "conditions[1].operator 'eq' on field 'tags'" in message
        assert executor.execute_query.await_count == 1

    @pytest.mark.anyio
    async def test_unknown_operator_rejected_before_wire(self):
        executor = mock_executor({})
        service = self._service(executor)

        with pytest.raises(ValueError) as exc:
            await self._create(
                service,
                conditions=[
                    {**STATIC_CONDITION, "operator": "equals"},
                    dict(STATIC_CONDITION),
                    {**AI_CONDITION, "operator": "neq"},
                ],
            )
        message = str(exc.value)
        assert "conditions[0]: operator 'equals' is not valid" in message
        assert "'eq', 'not_eq', 'contains' or 'ilike'" in message
        assert "conditions[1]" not in message
        assert "conditions[2]: operator 'neq' is not valid" in message
        assert message.isascii()
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_custom_field_with_fixed_slug_rejected_before_write(self):
        source = {"pipes": [{"start_form_fields": [{"id": "labels", "uuid": "u-1"}]}]}
        executor = mock_executor(side_effect=[source, _CREATE_RESPONSE])
        service = self._service(executor)

        with pytest.raises(ValueError, match="both the fixed field LABELS"):
            await self._create(
                service, conditions=[{**STATIC_CONDITION, "field": "labels"}]
            )
        assert executor.execute_query.await_count == 1

    @pytest.mark.anyio
    async def test_unknown_custom_slug_rejected_before_write(self):
        executor = mock_executor(side_effect=[SOURCE_FIELDS, _CREATE_RESPONSE])
        service = self._service(executor)

        with pytest.raises(ValueError, match=r"conditions\[0\]\.field 'priority'"):
            await self._create(
                service, conditions=[{**STATIC_CONDITION, "field": "priority"}]
            )
        assert executor.execute_query.await_count == 1

    @pytest.mark.anyio
    async def test_unreadable_source_rejected_before_write(self):
        executor = mock_executor(side_effect=[{"pipes": []}, _CREATE_RESPONSE])
        service = self._service(executor)

        with pytest.raises(ValueError, match="source_repo_id '301234567': no pipe"):
            await self._create(service, conditions=[dict(AI_CONDITION)])
        assert executor.execute_query.await_count == 1

    @pytest.mark.anyio
    async def test_snake_case_condition_keys_accepted(self):
        executor = _source_read_then_create_executor()
        service = self._service(executor)

        await self._create(
            service,
            conditions=[
                {
                    "field": "customer_email",
                    "operator": "eq",
                    "using_fill_with_ai": True,
                    "input_name": "Customer email",
                    "input_type": "text",
                    "input_description": "The customer's email address",
                }
            ],
        )

        _, variables = executor.execute_query.await_args.args
        assert variables["input"]["conditions"][0]["inputName"] == "Customer email"

    @pytest.mark.anyio
    async def test_typed_condition_instances_accepted(self):
        from pipefy_sdk import DataLookupCondition

        executor = _source_read_then_create_executor()
        service = self._service(executor)

        await self._create(
            service,
            conditions=[DataLookupCondition.model_validate(STATIC_CONDITION)],
        )

        _, variables = executor.execute_query.await_args.args
        assert variables["input"]["conditions"][0]["value"] == "urgent"

    @pytest.mark.anyio
    async def test_operator_enum_from_package_root_sent_as_string(self):
        from pipefy_sdk import DataLookupCondition, DataLookupOperator

        executor = _source_read_then_create_executor()
        service = self._service(executor)
        condition = DataLookupCondition(
            field="status", operator=DataLookupOperator.NOT_EQ, value="done"
        )

        await self._create(service, conditions=[condition])

        _, variables = executor.execute_query.await_args.args
        assert variables["input"]["conditions"][0]["operator"] == "not_eq"

    @pytest.mark.anyio
    async def test_uuid_source_repo_id_rejected_before_wire(self):
        executor = mock_executor({})
        service = self._service(executor)

        with pytest.raises(ValueError, match="numeric pipe ID or the numeric table"):
            await self._create(
                service, source_repo_id="550e8400-e29b-41d4-a716-446655440101"
            )
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_empty_output_fields_rejected(self):
        service = self._service(mock_executor({}))

        with pytest.raises(ValueError, match="output_fields"):
            await self._create(service, output_fields=[])

    @pytest.mark.anyio
    async def test_too_many_output_fields_rejected(self):
        service = self._service(mock_executor({}))

        with pytest.raises(ValueError, match="at most 30"):
            await self._create(service, output_fields=[f"f{i}" for i in range(31)])

    @pytest.mark.anyio
    async def test_blank_output_field_entry_rejected(self):
        service = self._service(mock_executor({}))

        with pytest.raises(ValueError, match=r"output_fields\[1\]"):
            await self._create(service, output_fields=["title", "  "])

    @pytest.mark.anyio
    async def test_empty_conditions_rejected(self):
        service = self._service(mock_executor({}))

        with pytest.raises(ValueError, match="conditions"):
            await self._create(service, conditions=[])

    @pytest.mark.anyio
    async def test_static_condition_without_value_rejected(self):
        service = self._service(mock_executor({}))

        with pytest.raises(ValueError, match=r"conditions\[0\].*static condition"):
            await self._create(
                service, conditions=[{"field": "title", "operator": "eq"}]
            )

    @pytest.mark.anyio
    async def test_ai_condition_missing_trio_rejected(self):
        service = self._service(mock_executor({}))

        with pytest.raises(ValueError, match="inputType, inputDescription"):
            await self._create(
                service,
                conditions=[
                    {
                        "field": "f",
                        "operator": "eq",
                        "usingFillWithAi": True,
                        "inputName": "n",
                    }
                ],
            )

    @pytest.mark.anyio
    async def test_ai_condition_with_value_rejected(self):
        service = self._service(mock_executor({}))

        with pytest.raises(ValueError, match="must not set 'value'"):
            await self._create(
                service, conditions=[{**AI_CONDITION, "value": "static"}]
            )

    @pytest.mark.anyio
    async def test_static_condition_with_input_fields_rejected(self):
        service = self._service(mock_executor({}))

        with pytest.raises(ValueError, match="only apply to AI-filled"):
            await self._create(
                service,
                conditions=[{**STATIC_CONDITION, "inputName": "n"}],
            )

    @pytest.mark.anyio
    async def test_unknown_condition_key_rejected(self):
        service = self._service(mock_executor({}))

        with pytest.raises(ValueError, match="extraKey"):
            await self._create(
                service, conditions=[{**STATIC_CONDITION, "extraKey": 1}]
            )

    @pytest.mark.anyio
    async def test_over_limit_description_rejected(self):
        service = self._service(mock_executor({}))

        with pytest.raises(ValueError, match="description must be at most 300"):
            await self._create(
                service, description="y" * (MAX_KB_DESCRIPTION_LENGTH + 1)
            )

    @pytest.mark.anyio
    async def test_description_at_ui_limit_sent(self):
        executor = _source_read_then_create_executor()
        service = self._service(executor)

        description = "y" * MAX_KB_DESCRIPTION_LENGTH
        await self._create(service, description=description)

        _, variables = executor.execute_query.await_args.args
        assert variables["input"]["description"] == description

    @pytest.mark.anyio
    async def test_over_limit_name_rejected(self):
        executor = mock_executor({})
        service = self._service(executor)

        with pytest.raises(ValueError, match="name must be at most 80"):
            await self._create(service, name="n" * (MAX_KB_NAME_LENGTH + 1))
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_null_mutation_payload_raises(self):
        executor = mock_executor(
            side_effect=[
                SOURCE_FIELDS,
                {"createAiKnowledgeBaseDataLookup": {"knowledgeBaseDataLookup": None}},
            ]
        )
        service = self._service(executor)

        with pytest.raises(ValueError, match="may not have persisted"):
            await self._create(service)


class TestUpdateDataLookup:
    def _executor(self):
        return mock_executor(
            side_effect=[
                SOURCE_FIELDS,
                {
                    "updateAiKnowledgeBaseDataLookup": {
                        "knowledgeBaseDataLookup": DATA_LOOKUP_FULL
                    }
                },
            ]
        )

    @pytest.mark.anyio
    async def test_full_definition_sent_without_optional_fields(self):
        executor = self._executor()
        service = KnowledgeBaseService(executor=executor)

        result = await service.update_ai_knowledge_base_data_lookup(
            "kb-3",
            "p",
            source_repo_id="301234567",
            output_fields=["title"],
            conditions=[dict(STATIC_CONDITION)],
        )

        assert result == DATA_LOOKUP_FULL
        _, variables = executor.execute_query.await_args.args
        assert variables == {
            "input": {
                "pipeUuid": "p",
                "dataLookupId": "kb-3",
                "sourceRepoId": "301234567",
                "outputFields": ["title"],
                "conditions": [
                    {
                        "field": "title",
                        "operator": "ilike",
                        "value": "urgent",
                        "usingFillWithAi": False,
                        "attribute": "TITLE",
                    }
                ],
                "searchQuery": "records",
            }
        }

    @pytest.mark.anyio
    async def test_custom_field_condition_gets_uuid_on_update(self):
        executor = self._executor()
        service = KnowledgeBaseService(executor=executor)

        await service.update_ai_knowledge_base_data_lookup(
            "kb-3",
            "p",
            source_repo_id="301234567",
            output_fields=["title"],
            conditions=[dict(AI_CONDITION)],
        )

        _, variables = executor.execute_query.await_args.args
        assert variables["input"]["conditions"][0]["fieldUuid"] == CUSTOMER_EMAIL_UUID
        assert variables["input"]["searchQuery"] == "records"

    @pytest.mark.anyio
    async def test_optional_fields_sent_when_given(self):
        executor = self._executor()
        service = KnowledgeBaseService(executor=executor)

        await service.update_ai_knowledge_base_data_lookup(
            "kb-3",
            "p",
            source_repo_id="301234567",
            output_fields=["title"],
            conditions=[dict(STATIC_CONDITION)],
            name="Renamed",
            description="New description",
        )

        _, variables = executor.execute_query.await_args.args
        assert variables["input"]["name"] == "Renamed"
        assert variables["input"]["description"] == "New description"

    @pytest.mark.anyio
    async def test_definition_rules_apply_on_update(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="conditions"):
            await service.update_ai_knowledge_base_data_lookup(
                "kb-3",
                "p",
                source_repo_id="301234567",
                output_fields=["title"],
                conditions=[],
            )
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_over_limit_description_rejected_before_source_read(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="description"):
            await service.update_ai_knowledge_base_data_lookup(
                "kb-3",
                "p",
                source_repo_id="301234567",
                output_fields=["title"],
                conditions=[dict(STATIC_CONDITION)],
                description="y" * (MAX_KB_DESCRIPTION_LENGTH + 1),
            )
        executor.execute_query.assert_not_awaited()

    @pytest.mark.anyio
    async def test_over_limit_name_rejected(self):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="name must be at most 80"):
            await service.update_ai_knowledge_base_data_lookup(
                "kb-3",
                "p",
                source_repo_id="301234567",
                output_fields=["title"],
                conditions=[dict(STATIC_CONDITION)],
                name="n" * (MAX_KB_NAME_LENGTH + 1),
            )
        executor.execute_query.assert_not_awaited()


class TestDeleteDataLookup:
    @pytest.mark.anyio
    async def test_success(self):
        executor = mock_executor(
            {"deleteAiKnowledgeBaseDataLookup": {"success": True, "errors": []}}
        )
        service = KnowledgeBaseService(executor=executor)

        result = await service.delete_ai_knowledge_base_data_lookup("kb-3", "p")

        assert result == {"success": True, "errors": []}
        _, variables = executor.execute_query.await_args.args
        assert variables == {"input": {"pipeUuid": "p", "dataLookupId": "kb-3"}}

    @pytest.mark.anyio
    async def test_failure_surfaces_errors(self):
        executor = mock_executor(
            {"deleteAiKnowledgeBaseDataLookup": {"success": False, "errors": ["nope"]}}
        )
        service = KnowledgeBaseService(executor=executor)

        result = await service.delete_ai_knowledge_base_data_lookup("kb-3", "p")

        assert result == {"success": False, "errors": ["nope"]}


class TestDataLookupConditionEdgeCases:
    @pytest.mark.anyio
    async def test_given_targets_sent_as_given(self):
        source = {
            "pipes": [
                {
                    "start_form_fields": [
                        {"id": "labels", "uuid": "f-uuid-1", "type": "short_text"}
                    ]
                }
            ]
        }
        executor = mock_executor(side_effect=[source, _CREATE_RESPONSE])
        service = KnowledgeBaseService(executor=executor)

        await service.create_ai_knowledge_base_data_lookup(
            "p",
            name="n",
            description="d",
            source_repo_id="301234567",
            output_fields=["title"],
            conditions=[
                {
                    "field": "labels",
                    "attribute": "LABELS",
                    "operator": "contains",
                    "value": "x",
                },
                {
                    "field": "labels",
                    "fieldUuid": "f-uuid-1",
                    "operator": "eq",
                    "value": "y",
                },
            ],
        )

        _, variables = executor.execute_query.await_args.args
        conditions = variables["input"]["conditions"]
        assert conditions[0]["attribute"] == "LABELS"
        assert conditions[1]["fieldUuid"] == "f-uuid-1"
        assert "attribute" not in conditions[1]

    @pytest.mark.anyio
    async def test_both_targets_rejected(self):
        service = KnowledgeBaseService(executor=mock_executor({}))

        with pytest.raises(ValueError, match="not both"):
            await service.create_ai_knowledge_base_data_lookup(
                "p",
                name="n",
                description="d",
                source_repo_id="301234567",
                output_fields=["title"],
                conditions=[
                    {
                        "field": "title",
                        "attribute": "TITLE",
                        "fieldUuid": "f-uuid-1",
                        "operator": "eq",
                        "value": "x",
                    }
                ],
            )

    @pytest.mark.anyio
    async def test_unknown_attribute_rejected(self):
        service = KnowledgeBaseService(executor=mock_executor({}))

        with pytest.raises(ValueError, match=r"conditions\[0\]: attribute"):
            await service.create_ai_knowledge_base_data_lookup(
                "p",
                name="n",
                description="d",
                source_repo_id="301234567",
                output_fields=["title"],
                conditions=[
                    {
                        "field": "label",
                        "attribute": "label",
                        "operator": "eq",
                        "value": "x",
                    }
                ],
            )

    @pytest.mark.anyio
    async def test_non_string_condition_field_is_clean_value_error(self):
        service = KnowledgeBaseService(executor=mock_executor({}))

        with pytest.raises(ValueError, match=r"conditions\[0\]"):
            await service.create_ai_knowledge_base_data_lookup(
                "p",
                name="n",
                description="d",
                source_repo_id="301234567",
                output_fields=["title"],
                conditions=[{"field": 123, "operator": "eq", "value": "x"}],
            )

    @pytest.mark.anyio
    async def test_non_decimal_unicode_digit_repo_id_rejected(self):
        service = KnowledgeBaseService(executor=mock_executor({}))

        with pytest.raises(ValueError, match="numeric pipe ID or the numeric table"):
            await service.create_ai_knowledge_base_data_lookup(
                "p",
                name="n",
                description="d",
                source_repo_id="123²",
                output_fields=["title"],
                conditions=[dict(STATIC_CONDITION)],
            )


_NUMERIC_PIPE_ID = "306000001"

_CALLS_WITH_A_PIPE_UUID = {
    "get_ai_knowledge_bases": lambda s, pipe: s.get_ai_knowledge_bases(pipe),
    "validate_knowledge_base_access": lambda s, pipe: (
        s.validate_knowledge_base_access(pipe)
    ),
    "get_plain_text": lambda s, pipe: s.get_ai_knowledge_base_plain_text("kb-1", pipe),
    "create_plain_text": lambda s, pipe: s.create_ai_knowledge_base_plain_text(
        pipe, name="FAQ", content="Q and A", description="d"
    ),
    "update_plain_text": lambda s, pipe: s.update_ai_knowledge_base_plain_text(
        "kb-1", pipe, name="FAQ"
    ),
    "delete_plain_text": lambda s, pipe: s.delete_ai_knowledge_base_plain_text(
        "kb-1", pipe
    ),
    "get_document": lambda s, pipe: s.get_ai_knowledge_base_document("kb-2", pipe),
    "create_document": lambda s, pipe: s.create_ai_knowledge_base_document(
        pipe, name="Handbook", description="d", file_path="/no/such/handbook.pdf"
    ),
    "update_document": lambda s, pipe: s.update_ai_knowledge_base_document(
        "kb-2", pipe, name="Handbook"
    ),
    "delete_document": lambda s, pipe: s.delete_ai_knowledge_base_document(
        "kb-2", pipe
    ),
    "get_data_lookup": lambda s, pipe: s.get_ai_knowledge_base_data_lookup(
        "kb-3", pipe
    ),
    "create_data_lookup": lambda s, pipe: s.create_ai_knowledge_base_data_lookup(
        pipe,
        name="Open orders",
        description="d",
        source_repo_id="123",
        output_fields=["title"],
        conditions=[dict(STATIC_CONDITION)],
    ),
    "update_data_lookup": lambda s, pipe: s.update_ai_knowledge_base_data_lookup(
        "kb-3",
        pipe,
        source_repo_id="123",
        output_fields=["title"],
        conditions=[dict(STATIC_CONDITION)],
    ),
    "delete_data_lookup": lambda s, pipe: s.delete_ai_knowledge_base_data_lookup(
        "kb-3", pipe
    ),
}


class TestNumericPipeIdAsPipeUuid:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "call", _CALLS_WITH_A_PIPE_UUID.values(), ids=list(_CALLS_WITH_A_PIPE_UUID)
    )
    async def test_numeric_pipe_id_rejected_before_wire(self, call):
        executor = mock_executor({})
        service = KnowledgeBaseService(executor=executor)

        with pytest.raises(ValueError, match="expected the pipe uuid"):
            await call(service, _NUMERIC_PIPE_ID)
        executor.execute_query.assert_not_awaited()
        executor.execute.assert_not_awaited()
