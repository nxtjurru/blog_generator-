"""
src/constants.py — Shared constants used across the project.

WHY THIS EXISTS:
  Stop words were previously defined in 3 separate places with different
  lists. This module consolidates them into a single source of truth.
  Update once here, all consumers automatically use the updated lists.

CONSUMERS:
  - src/preprocessor.py (keyword extraction, title similarity)
  - add_images.py (search query building)
"""


# ──────────────────────────────────────────────────────────────────
# Common English stop words that carry no topic meaning.
# Used for keyword extraction, title similarity, and image query building.
# ──────────────────────────────────────────────────────────────────

STOP_WORDS = {
    # Articles, conjunctions, prepositions
    'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to',
    'for', 'of', 'with', 'by', 'from', 'is', 'it', 'its', 'as',
    'not', 'into', 'than', 'when', 'are', 'was', 'can', 'will',
    'has', 'have', 'been', 'being', 'more', 'also', 'just', 'about',
    'this', 'that', 'were', 'be', 'had', 'do', 'does', 'did',
    'would', 'could', 'should', 'may', 'might', 'shall', 'no', 'so',
    'if', 'too', 'very', 'other', 'some', 'such', 'only', 'own', 'same',
    'all', 'each', 'every', 'both', 'few', 'many', 'much', 'any',

    # Pronouns
    'you', 'your', 'we', 'our', 'they', 'their', 'he', 'she', 'his',
    'her', 'them', 'what', 'which', 'who', 'where',

    # Question / instructional words
    'how', 'what', 'why', 'who', 'which', 'where', 'does', 'do',

    # Common verbs (low topic signal)
    'there', 'here', 'then', 'now', 'up', 'out', 'new',
    'one', 'two', 'first', 'even', 'well', 'way', 'use', 'make',
    'like', 'get', 'know', 'take', 'come', 'think', 'see', 'look',
    'want', 'give', 'need', 'find', 'tell', 'say', 'go', 'into',
    'over', 'after', 'through', 'between', 'back', 'still', 'while',
}


# ──────────────────────────────────────────────────────────────────
# Noise words for image search queries.
# These are STOP_WORDS + additional blog/article filler words and
# abstract action words that don't produce useful stock photos.
# ──────────────────────────────────────────────────────────────────

IMAGE_NOISE_WORDS = STOP_WORDS | {
    # Generic blog/article filler (never map to a useful photo)
    'top', 'best', 'most', 'new', 'complete', 'ultimate', 'definitive',
    'guide', 'tips', 'tricks', 'ways', 'things', 'list', 'review',
    'comparison', 'compared', 'overview', 'everything', 'explained',
    'know', 'need', 'must', 'should', 'understanding', 'introduction',
    'discover', 'explore', 'learn', 'find', 'check', 'read',
    'today', "today's", 'here', "here's", 'full', 'detailed',
    'comprehensive', 'essential', 'important', 'key', 'major',
    'update', 'updated', 'latest', 'recent', 'upcoming', 'launched',
    'vs', 'versus',
    # Abstract/action words that don't photograph well
    'facelift', 'scores', 'scoring', 'rating', 'rated', 'buying',
    'launch', 'launched', 'revealed', 'unveiled', 'announced',
    'choose', 'choosing', 'master', 'avoid', 'boost', 'improve',
    'breakdown', 'status', 'online', 'process', 'application',
    'form', 'details', 'history', 'evolution', 'transition',
    'spinny', 'post', 'blog', 'unveils', 'reveals', 'announces',
    'considers', 'implements', 'achieves', 'india',
}


# ──────────────────────────────────────────────────────────────────
# Slug-specific noise words (common in URL slugs but useless for
# image search). Used by add_images.py slug keyword extraction.
# ──────────────────────────────────────────────────────────────────

SLUG_NOISE_WORDS = {
    # Articles, prepositions, conjunctions (common in slugs)
    'the', 'a', 'an', 'and', 'or', 'in', 'on', 'at', 'to', 'for',
    'of', 'with', 'by', 'from', 'is', 'it', 'as', 'its', 'all', 'your',
    # Blog/article filler
    'comparison', 'vs', 'guide', 'review', 'launch', 'launched',
    'buying', 'should', 'you', 'buy', 'everything', 'need', 'know',
    'best', 'top', 'how', 'what', 'why', 'complete', 'detailed',
    'explained', 'choose', 'india', 'world', 'status', 'online',
    'payment', 'post', 'spinny', 'new', 'old', 'scores', 'score',
    'rating', 'rated', 'star',
    # Visual content terms (don't produce useful stock photos)
    'image', 'images', 'gallery', 'interior', 'exterior', 'photos',
}
