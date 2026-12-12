import unittest
from unittest.mock import patch

from backend import rag


class FakeCollection:
    def __init__(self, count=3, metadata=None):
        self._count = count
        self.metadata = metadata or {}
        self.query_args = None

    def count(self):
        return self._count

    def query(self, **kwargs):
        self.query_args = kwargs
        return {
            "documents": [["x" * 1200, "second passage"]],
            "metadatas": [[{"source": "manual.pdf", "page": 2}, {"source": "note.md"}]],
            "distances": [[0.2, 0.3]],
        }


class RAGRetrievalTests(unittest.TestCase):
    @patch("backend.rag._documents")
    @patch("backend.rag._collection")
    @patch("backend.rag._source_signature", return_value="unchanged")
    def test_startup_index_skips_rebuild_when_documents_match(self, signature, collection, documents):
        current = FakeCollection(metadata={"source_signature": "unchanged"})
        collection.return_value = current
        result = rag.ensure_indexed()
        self.assertEqual(result["status"], "current")
        documents.assert_not_called()

    @patch("backend.rag.embed_query", return_value=[0.1, 0.2])
    @patch("backend.rag._collection")
    @patch("backend.rag.ensure_indexed")
    def test_search_caps_results_and_passage_size(self, ensure_indexed, collection, embed_query):
        current = FakeCollection()
        collection.return_value = current
        results = rag.search("consulta contextual", limit=100)
        self.assertEqual(current.query_args["n_results"], 2)
        self.assertEqual(len(results), 2)
        self.assertEqual(len(results[0]["text"]), rag.MAX_CHUNK_CHARS)

    @patch("backend.rag._documents", return_value=[])
    @patch("backend.rag._source_signature", return_value=None)
    def test_startup_index_handles_empty_knowledge_folder(self, signature, documents):
        result = rag.ensure_indexed()
        self.assertEqual(result, {"status": "empty", "documents": 0, "chunks": 0})


if __name__ == "__main__":
    unittest.main()
