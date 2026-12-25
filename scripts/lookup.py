#!/usr/bin/env python3
"""Look up current LLM model IDs from OpenRouter's free API.

Usage:
    python3 lookup.py <query>          # Search for models matching query
    python3 lookup.py --list <provider> # List all models from a provider

Examples:
    python3 lookup.py "gemini flash"
    python3 lookup.py "claude sonnet"
    python3 lookup.py "gpt-4o"
    python3 lookup.py --list google
    python3 lookup.py --list anthropic
"""

import json
import os
import re
import sys
import time
import urllib.request

CACHE_PATH = os.path.join(os.environ.get("TMPDIR", "/tmp"), "model-lookup-cache.json")
CACHE_TTL = 3600  # 1 hour
API_URL = "https://openrouter.ai/api/v1/models"

# Providers where we strip the prefix to get the native ID
# Anthropic needs extra handling: dots → dashes in version numbers
PROVIDER_PREFIXES = {
    "google": "google/",
    "openai": "openai/",
    "anthropic": "anthropic/",
    "deepseek": "deepseek/",
    "meta-llama": "meta-llama/",
    "mistralai": "mistralai/",
    "cohere": "cohere/",
    "qwen": "qwen/",
    "x-ai": "x-ai/",
}


def read_cache():
    """Return the cached model list, or None if it is missing or unreadable."""
    try:
        with open(CACHE_PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def fetch_models():
    """Fetch model list from OpenRouter, with 1-hour cache."""
    cached = read_cache()
    if cached and time.time() - os.path.getmtime(CACHE_PATH) < CACHE_TTL:
        return cached

    req = urllib.request.Request(API_URL, headers={"User-Agent": "model-lookup/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            models = json.loads(resp.read().decode())["data"]
    except (OSError, ValueError, KeyError) as e:
        if cached:
            print(f"Warning: could not reach OpenRouter ({e}); using an older cached list.", file=sys.stderr)
            return cached
        print(f"Could not fetch the model list from OpenRouter: {e}", file=sys.stderr)
        sys.exit(2)

    try:
        with open(CACHE_PATH, "w") as f:
            json.dump(models, f)
    except OSError:
        pass  # the cache is only an optimisation

    return models


def to_native_id(openrouter_id):
    """Convert OpenRouter ID to native provider API format.

    google/gemini-2.5-flash → gemini-2.5-flash
    openai/gpt-4o → gpt-4o
    anthropic/claude-sonnet-4.6 → claude-sonnet-4-6
    """
    provider, _, model_part = openrouter_id.partition("/")
    # Suffixes like :free, :batch and :thinking are OpenRouter-only variants
    model_part = model_part.split(":")[0]

    if provider == "anthropic":
        # Anthropic native API uses dashes not dots in version numbers
        # claude-sonnet-4.6 → claude-sonnet-4-6
        # claude-3.5-sonnet → claude-3-5-sonnet
        model_part = re.sub(r"(\d+)\.(\d+)", r"\1-\2", model_part)

    return model_part


def normalize(text):
    """Lowercase and treat dots, spaces, slashes and colons as dashes, so that
    claude-sonnet-4-6, claude-sonnet-4.6 and "Claude Sonnet 4.6" all compare equal."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def matches(query_terms, model):
    """True when every query term starts a word in the model's ID or name."""
    haystack = f"-{normalize(model['id'])}-{normalize(model.get('name') or '')}"
    return all(f"-{term}" in haystack for term in query_terms)


def sort_key(query_terms, model):
    """Exact ID first, then newest; a base model beats its :free/:batch variants."""
    query = "-".join(query_terms)
    exact = query in (normalize(model["id"]), normalize(to_native_id(model["id"])))
    return (not exact, -(model.get("created") or 0), ":" in model["id"])


def format_model(model):
    """Format a model for display."""
    oid = model["id"]
    native = to_native_id(oid)
    name = model.get("name", "")
    ctx = model.get("context_length", "?")
    pricing = model.get("pricing", {})
    prompt_price = pricing.get("prompt", "?")
    completion_price = pricing.get("completion", "?")

    lines = []
    lines.append(f"  Name:       {name}")
    lines.append(f"  Native ID:  {native}")
    lines.append(f"  OpenRouter: {oid}")
    lines.append(f"  Context:    {ctx:,}" if isinstance(ctx, int) else f"  Context:    {ctx}")
    lines.append(f"  Pricing:    ${prompt_price}/token in, ${completion_price}/token out")

    # Capabilities
    arch = model.get("architecture", {})
    input_mods = arch.get("input_modalities", [])
    if input_mods:
        lines.append(f"  Inputs:     {', '.join(input_mods)}")

    # Supported features
    params = model.get("supported_parameters", [])
    features = []
    if "tools" in params:
        features.append("tool_use")
    if "response_format" in params or "structured_outputs" in params:
        features.append("structured_output")
    if "include_reasoning" in params or "reasoning" in params:
        features.append("reasoning")
    if features:
        lines.append(f"  Features:   {', '.join(features)}")

    return "\n".join(lines)


def drop_variants(models):
    """Keep the first entry per base ID, so :free/:batch copies don't repeat a model."""
    first = {}
    for m in models:
        first.setdefault(m["id"].split(":")[0], m)
    return list(first.values())


def search(query_terms, models):
    """Return the top models matching all query terms, one per native ID."""
    # Accept both `lookup.py gemini flash` and `lookup.py "gemini flash"`
    terms = [t for t in (normalize(w) for q in query_terms for w in q.split()) if t]
    if not terms:
        return []

    # IDs starting with "~" are OpenRouter's own moving aliases, not provider IDs
    found = [m for m in models if not m["id"].startswith("~") and matches(terms, m)]
    found.sort(key=lambda m: sort_key(terms, m))

    return drop_variants(found)[:8]


def list_provider(provider, models):
    """List all models from a specific provider."""
    prefix = PROVIDER_PREFIXES.get(provider, f"{provider}/")
    return drop_variants(m for m in models if m["id"].startswith(prefix))


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 lookup.py <query>")
        print("       python3 lookup.py --list <provider>")
        sys.exit(1)

    models = fetch_models()

    if sys.argv[1] == "--list":
        provider = sys.argv[2] if len(sys.argv) > 2 else "google"
        results = list_provider(provider, models)
        if not results:
            print(f"No models found for provider: {provider}")
            sys.exit(1)
        print(f"Models from {provider} ({len(results)} total):\n")
        for m in results:
            native = to_native_id(m["id"])
            print(f"  {native}  ({m.get('name', '')})")
        return

    query_terms = sys.argv[1:]
    results = search(query_terms, models)

    if not results:
        print(f"No models found matching: {' '.join(query_terms)}")
        sys.exit(1)

    print(f"Top matches for '{' '.join(query_terms)}':\n")
    for i, m in enumerate(results):
        print(f"[{i+1}] {format_model(m)}")
        print()


if __name__ == "__main__":
    main()
