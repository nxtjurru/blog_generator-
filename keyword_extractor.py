"""
Keyword Extractor with Priority Scoring

Extracts and prioritizes keywords from blog metadata for image search queries.
Uses configurable word lists that can be customized per data type.
"""

import json
import re
from pathlib import Path
from typing import Optional


CONFIG_FILE = Path(__file__).parent / "keyword_config.json"


def load_config() -> dict:
    """Load keyword configuration from JSON file."""
    if not CONFIG_FILE.exists():
        raise FileNotFoundError(f"Keyword config not found: {CONFIG_FILE}")
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_config(config: dict) -> None:
    """Save keyword configuration to JSON file."""
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)


def get_active_profile(config: Optional[dict] = None) -> dict:
    """Get the currently active keyword profile."""
    if config is None:
        config = load_config()
    profile_name = config.get("active_profile", "generic")
    return config["profiles"].get(profile_name, config["profiles"]["generic"])


def tokenize(text: str) -> list[str]:
    """Split text into lowercase tokens, handling slugs and titles."""
    text = text.lower()
    text = re.sub(r"[-_]", " ", text)
    text = re.sub(r"[^a-z0-9\s]", "", text)
    tokens = text.split()
    return [t.strip() for t in tokens if t.strip()]


def extract_keywords(
    title: str,
    slug: str = "",
    meta_title: str = "",
    category: str = "",
    profile: Optional[dict] = None
) -> list[dict]:
    """
    Extract and score keywords from blog metadata.

    Returns list of dicts with 'word' and 'score' keys, sorted by score descending.
    """
    if profile is None:
        profile = get_active_profile()

    combined_text = f"{title} {slug} {meta_title} {category}"
    tokens = tokenize(combined_text)

    noise_words = set(profile.get("noise", {}).get("words", []))

    category_map = {
        "subjects": profile.get("subjects", {}),
        "brands": profile.get("brands", {}),
        "modifiers": profile.get("modifiers", {}),
        "contexts": profile.get("contexts", {}),
    }

    keyword_scores = {}

    for token in tokens:
        if token in noise_words or len(token) < 2:
            continue

        best_priority = 99
        matched_category = None

        for cat_name, cat_data in category_map.items():
            words = cat_data.get("words", [])
            priority = cat_data.get("priority", 99)

            if token in words and priority < best_priority:
                best_priority = priority
                matched_category = cat_name

        if matched_category:
            score = 100 - (best_priority * 10)
        else:
            score = 10

        if token in keyword_scores:
            keyword_scores[token]["score"] += 5
            keyword_scores[token]["count"] += 1
        else:
            keyword_scores[token] = {
                "word": token,
                "score": score,
                "category": matched_category or "unknown",
                "count": 1
            }

    sorted_keywords = sorted(
        keyword_scores.values(),
        key=lambda x: (x["score"], x["count"]),
        reverse=True
    )

    return sorted_keywords


def build_search_query(
    title: str,
    slug: str = "",
    meta_title: str = "",
    category: str = "",
    max_words: int = 3,
    profile: Optional[dict] = None
) -> str:
    """
    Build a Pexels search query from blog metadata.

    Returns a space-separated string of top priority keywords.
    """
    keywords = extract_keywords(title, slug, meta_title, category, profile)

    top_keywords = keywords[:max_words]
    query_words = [kw["word"] for kw in top_keywords]

    return " ".join(query_words)


def build_search_query_from_blog(blog: dict, max_words: int = 3) -> str:
    """
    Build search query from a blog dict (as stored in queue.json/output.json).
    """
    return build_search_query(
        title=blog.get("title", ""),
        slug=blog.get("slug", ""),
        meta_title=blog.get("metaTitle", ""),
        category=blog.get("category", ""),
        max_words=max_words
    )


if __name__ == "__main__":
    test_blogs = [
        {
            "title": "Beyond the Fine: Understanding the True Cost of Driving Uninsured",
            "slug": "driving-uninsured-true-cost",
            "metaTitle": "The Real Cost of Driving Without Insurance",
            "category": "BUYING A CAR"
        },
        {
            "title": "Navigating the SUV Landscape: Choosing Between Advanced Powertrains",
            "slug": "navigating-suv-landscape-advanced-powertrains",
            "metaTitle": "SUV Powertrains: What Buyers Need to Know",
            "category": "BUYING A CAR"
        },
        {
            "title": "The Ultimate Guide to Buying a Used Toyota Fortuner",
            "slug": "guide-buying-used-toyota-fortuner",
            "metaTitle": "Used Toyota Fortuner Buying Guide",
            "category": "BUYING A CAR"
        }
    ]

    print("=" * 60)
    print("KEYWORD EXTRACTION TEST")
    print("=" * 60)

    for blog in test_blogs:
        print(f"\nTitle: {blog['title']}")
        print(f"Slug: {blog['slug']}")

        keywords = extract_keywords(
            blog["title"],
            blog["slug"],
            blog.get("metaTitle", ""),
            blog.get("category", "")
        )

        print("\nExtracted Keywords (top 5):")
        for kw in keywords[:5]:
            print(f"  {kw['word']:20} | score: {kw['score']:3} | category: {kw['category']}")

        query = build_search_query_from_blog(blog)
        print(f"\nSearch Query: \"{query}\"")
        print("-" * 60)
