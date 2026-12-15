"""Local tests for diagnostic output, without a running Agent or credentials."""
import unittest

from knowledge_live import diagnostic


class DiagnosticTest(unittest.TestCase):
    def test_missing_collection_takes_priority_over_docs_embed(self):
        message = diagnostic({"detail": "Qdrant chưa có collection `docs` (chạy DAG tài liệu: docs_embed)"})
        self.assertIn("day28_documents", message)
        self.assertNotIn("vLLM", message)

    def test_known_causes(self):
        for cause, hint in [
            ("không gọi được LiteLLM embed: ReadTimeout", "TEI"),
            ("LiteLLM embed trả HTTP 429", "vLLM"),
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
