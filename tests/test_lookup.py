"""Run with: python3 -m unittest discover tests"""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import lookup

MODELS = [
    {"id": "openai/gpt-4o", "name": "OpenAI: GPT-4o", "created": 100},
    {"id": "openai/gpt-4o-mini", "name": "OpenAI: GPT-4o-mini", "created": 200},
    {"id": "anthropic/claude-sonnet-4.6", "name": "Anthropic: Claude Sonnet 4.6", "created": 300},
    {"id": "anthropic/claude-sonnet-4.6:batch", "name": "Anthropic: Claude Sonnet 4.6 (batch)", "created": 300},
    {"id": "~google/gemini-flash-latest", "name": "Google Gemini Flash Latest", "created": 900},
    {"id": "google/gemini-2.5-flash", "name": "Google: Gemini 2.5 Flash", "created": 400},
    {"id": "acme/newest", "name": "Acme: Newest", "created": 1000},
]


def ids(*query):
    return [m["id"] for m in lookup.search(query, MODELS)]


class SearchTest(unittest.TestCase):
    def test_unknown_model_returns_nothing(self):
        self.assertEqual(ids("claude-sonnet-3-9"), [])

    def test_every_term_must_match(self):
        self.assertEqual(ids("gemini", "sonnet"), [])

    def test_quoted_and_unquoted_queries_agree(self):
        self.assertEqual(ids("gemini flash"), ["google/gemini-2.5-flash"])
        self.assertEqual(ids("gemini", "flash"), ids("gemini flash"))

    def test_native_id_finds_its_model_without_variants(self):
        self.assertEqual(ids("claude-sonnet-4-6"), ["anthropic/claude-sonnet-4.6"])

    def test_exact_id_beats_newer_partial_match(self):
        self.assertEqual(ids("gpt-4o"), ["openai/gpt-4o", "openai/gpt-4o-mini"])

    def test_variant_can_be_asked_for(self):
        self.assertEqual(ids("sonnet", "batch"), ["anthropic/claude-sonnet-4.6:batch"])

    def test_list_shows_each_model_once(self):
        listed = [m["id"] for m in lookup.list_provider("anthropic", MODELS)]
        self.assertEqual(listed, ["anthropic/claude-sonnet-4.6"])


class NativeIdTest(unittest.TestCase):
    def test_strips_openrouter_only_suffixes(self):
        self.assertEqual(lookup.to_native_id("google/gemini-2.5-flash:batch"), "gemini-2.5-flash")
        self.assertEqual(lookup.to_native_id("anthropic/claude-sonnet-4.6:thinking"), "claude-sonnet-4-6")


class FetchTest(unittest.TestCase):
    def fetch_offline(self, cache_text=None):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "cache.json")
            if cache_text is not None:
                with open(path, "w") as f:
                    f.write(cache_text)
                os.utime(path, (0, 0))
            with mock.patch.object(lookup, "CACHE_PATH", path), \
                 mock.patch("urllib.request.urlopen", side_effect=OSError("offline")), \
                 contextlib.redirect_stderr(io.StringIO()):
                return lookup.fetch_models()

    def test_offline_uses_expired_cache(self):
        self.assertEqual(self.fetch_offline('[{"id": "a/b"}]'), [{"id": "a/b"}])

    def test_offline_without_usable_cache_exits_cleanly(self):
        for cache_text in (None, "{broken"):
            with self.assertRaises(SystemExit) as cm:
                self.fetch_offline(cache_text)
            self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
