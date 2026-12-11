"""Knowledge store: FTS, dedup, delete, and no invented similarity."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent.knowledge import KnowledgeStore, content_hash


class KnowledgeStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "knowledge.sqlite"
        self.store = KnowledgeStore(self.path, embeddings_reachable=False)

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_new_store_is_empty(self) -> None:
        self.assertEqual(self.store.list(), [])

    def test_duplicate_hash_updates_instead_of_inserting(self) -> None:
        first = self.store.add(
            category="Technology and AI",
            title="Transformers",
            body="Attention is the mechanism.",
            source_url="https://example.com/transformers",
            source_title="Paper",
            confidence="retrieved",
        )
        second = self.store.add(
            category="Technology and AI",
            title="Transformers revised",
            body="Attention   is the mechanism.",
            source_url="https://example.com/transformers",
            source_title="Paper",
        )
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["version"], 2)
        self.assertEqual(second["content_hash"], content_hash("Attention is the mechanism."))
        self.assertEqual(len(self.store.list()), 1)
        other = self.store.add(
            category="Software Development",
            title="Tests",
            body="Unit tests cover the store.",
        )
        self.assertNotEqual(other["id"], first["id"])
        self.assertEqual(len(self.store.list()), 2)

    def test_search_is_keyword_fts_without_similarity(self) -> None:
        self.store.add(
            category="Cybersecurity",
            title="Token hygiene",
            body="Attention to credential storage stays local.",
        )
        with patch("agent.knowledge.urllib.request.urlopen") as urlopen:
            found = self.store.search("attention")
        urlopen.assert_not_called()
        self.assertEqual(found["mode"], "keyword")
        self.assertEqual(len(found["items"]), 1)
        self.assertNotIn("similarity", found["items"][0])
        self.assertEqual(found["items"][0]["title"], "Token hygiene")
        loaded = self.store.get(found["items"][0]["id"])
        self.assertIsNotNone(loaded)
        assert loaded is not None
        self.assertEqual(loaded["category"], "Cybersecurity")

    def test_delete_removes_the_row(self) -> None:
        row = self.store.add(
            category="Important Discoveries",
            title="Note",
            body="A saved discovery about local models.",
        )
        self.assertTrue(self.store.delete(row["id"]))
        self.assertIsNone(self.store.get(row["id"]))
        self.assertEqual(self.store.search("discovery")["items"], [])
        self.assertFalse(self.store.delete(row["id"]))

    def test_unknown_category_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            self.store.add(category="Gossip", title="No", body="Not a category.")


if __name__ == "__main__":
    unittest.main()
