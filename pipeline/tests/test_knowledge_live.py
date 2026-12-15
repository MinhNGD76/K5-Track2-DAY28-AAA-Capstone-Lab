"""Local tests for diagnostic output, without a running Agent or credentials."""
import unittest

from knowledge_live import diagnostic


class DiagnosticTest(unittest.TestCase):
    def test_embed_bad_request_suggests_length_without_assuming_cause(self):
        detail = "Error executing tool search_documents: LiteLLM embed trả HTTP 400"
        message = diagnostic({"detail": detail + "\nprivate query text"})
        self.assertIn("HTTP 400", message)
        self.assertIn("query length", message)
        self.assertIn("128 tokens", message)
        self.assertNotIn("readiness", message)
        self.assertNotIn("private", message)

    def test_other_errors_do_not_blame_query_length(self):
        for cause in ("Qdrant trả HTTP 400", "LiteLLM embed trả HTTP 429", "LiteLLM embed trả HTTP 503"):
            with self.subTest(cause=cause):
                self.assertNotIn("query length", diagnostic({"detail": cause}))

    def test_missing_collection_takes_priority_over_docs_embed(self):
        message = diagnostic({"detail": "Qdrant chưa có collection `docs` (chạy DAG tài liệu: docs_embed)"})
        self.assertIn("day28_documents", message)
        self.assertNotIn("vLLM", message)

    def test_known_causes(self):
        for cause, hint in [
            ("không gọi được LiteLLM embed: ReadTimeout", "TEI"),
            ("LiteLLM embed trả HTTP 401", "access"),
            ("LiteLLM embed trả HTTP 403", "access"),
            ("LiteLLM embed trả HTTP 413", "query length"),
            ("LiteLLM embed trả HTTP 429", "rate limit"),
            ("LiteLLM embed trả HTTP 503", "readiness"),
            ("vector embed có 768 chiều, cần 384", "vLLM"),
            ("Qdrant trả HTTP 403", "access"),
            ("không gọi được Qdrant: ConnectError", "connectivity"),
        ]:
            with self.subTest(cause=cause):
                message = diagnostic({"detail": f"Error executing tool: {cause}\nprivate upstream text"})
                self.assertIn(cause, message)
                self.assertIn(hint, message)
                self.assertNotIn("private", message)

    def test_unknown_response_does_not_echo_body(self):
        for body in (None, "private", {"detail": "private"}, {"detail": ["private"]}):
            self.assertNotIn("private", diagnostic(body))
