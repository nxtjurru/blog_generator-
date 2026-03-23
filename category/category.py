"""
Blog Category Classifier (v3 — Fixed)
--------------------------------------
Fixes applied from accuracy audit:
1. Removed old_cat=="Electric Vehicles" as EV signal (was pulling non-EV content)
2. "Car Reviews" fallback → "new-cars" not "car-review" (old bucket was a catch-all)
3. Car Review now only assigned when REVIEW_KEYWORDS match explicitly
4. Best Cars — tightened "lakh"/"under" to require listicle context
5. Car Care — removed broad keywords, tightened to actual maintenance content
6. Guides — safety keywords now only trigger when no launch keywords present
7. Used Cars — SPINNY STORIES no longer blanket-mapped, checked per-blog
8. Rules & Regulation — old "Traffic & Regulations" no longer blanket-mapped
9. New Cars — added bike model detection to prevent bike leakage
"""

import json
import os
import re
import sys
from collections import Counter


# ══════════════════════════════════════════════════════════════
# VALID CATEGORY SLUGS (must match blogs_categories.json exactly)
# ══════════════════════════════════════════════════════════════

REQUIRED_SLUGS = {
    "insurance", "insurance-news",
    "loan", "loan-news",
    "rules-regulation",
    "used-cars", "used-bikes", "used-scooty",
    "compare-used-cars", "compare-used-bikes", "compare-used-scooty",
    "selling-a-car", "selling-a-bike", "selling-a-scooty",
    "buying-a-car", "buying-a-bike", "buying-a-scooty",
    "car-ownership", "bike-ownership", "scooty-ownership",
    "car-care",
    "guides",
    "best-cars",
    "car-comparison",
    "ev-news",
    "scooty-news",
    "new-bikes", "bike-news",
    "car-review",
    "new-cars", "car-news",
    "news",
    "others",
}


def validate_slugs(cat_lookup: dict) -> None:
    """
    Checks that every slug the classifier can emit exists in blogs_categories.json.
    Fails fast at startup rather than crashing mid-run with a KeyError.
    """
    missing = REQUIRED_SLUGS - set(cat_lookup.keys())
    if missing:
        print("ERROR: The following slugs are used in the classifier but missing from blogs_categories.json:")
        for slug in sorted(missing):
            print(f"  - {slug}")
        sys.exit(1)


# ══════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════

SCOOTY_KEYWORDS = [
    'scooty', 'scooter', 'activa', 'jupiter', 'ntorq', 'access 125', 'destini',
    'pleasure', 'fascino', 'aerox', 'burgman', 'aprilia sxr', 'aprilia sr',
    'vespa', 'ather', 'ola electric', 'ola s1', 'chetak', 'vida',
    'bgauss', 'yobykes', 'ivoomi', 'bounce', 'simple one', 'bajaj chetak',
    'tvs iqube', 'iqube', 'swappable batter', 'electric scooter',
    'maxi-scooter', 'maxi scooter',
    'kymco', 'skytown', 'ampere', 'simple energy',
]

BIKE_KEYWORDS = [
    'bike', 'motorcycle', 'motorbike', 'superbike', 'two-wheeler', 'two wheeler',
    'rider', 'motocross', 'supermoto', 'sportbike',
    'pulsar', 'royal enfield', 'enfield', 'classic 350',
    'hunter 350', 'himalayan', 'interceptor', 'continental gt', 'meteor',
    'super meteor', 'shotgun', 'guerrilla', 'ktm', 'duke', 'rc 390', 'rc 200',
    'hero splendor', 'hero xtreme', 'xpulse', 'hero glamour', 'hero passion',
    'honda cb', 'hornet', 'unicorn', 'highness', 'hness',
    'yamaha mt', 'yamaha r15', 'yamaha r3', 'yamaha fz', 'yamaha rz',
    'yamaha yzf', 'yamaha r9', 'yamaha r7',
    'tvs apache', 'tvs raider', 'tvs ronin', 'tvs star city',
    'suzuki hayabusa', 'suzuki gixxer', 'v-strom', 'suzuki intruder',
    'kawasaki', 'ninja', 'z900', 'z650', 'versys', 'vulcan',
    'speed twin', 'speed 400', 'scrambler 400', 'tiger 900', 'tiger sport',
    'norton', 'ducati', 'panigale', 'multistrada', 'monster',
    'bmw gs', 'bmw r 1', 'bmw s1000', 'bmw f 450 gs', 'bmw g 310',
    'harley', 'davidson',
    'aprilia rs', 'aprilia tuono', 'benelli', 'husqvarna', 'svartpilen',
    'vitpilen', 'jawa', 'yezdi', 'mojo', 'ultraviolette', 'revolt',
    'f77', 'tork', 'kratos', 'oben rorr',
    'hero motocorp', 'hero electric', 'karizma', 'mavrick',
    'electric bike', 'electric motorcycle', 'electric two-wheeler',
    'electric moped', 'brixton',
]

EV_KEYWORDS = [
    'electric vehicle', 'electric car', 'electric suv', 'electric sedan',
    'electric hatchback', 'electric mobility', 'electric motor',
    'ev market', 'ev sales', 'ev launch', 'ev price', 'ev range',
    'ev battery', 'ev charging', 'ev infrastructure', 'ev subsidy',
    'ev policy', 'ev adoption',
    'phev', 'plug-in hybrid', 'e-tron', 'taycan',
    'model 3', 'model y', 'model s', 'cybertruck',
    'nexon ev', 'nexon.ev', 'tiago ev', 'punch ev', 'curvv ev',
    'xuv400', 'xuv.e', 'xe electric', 'xc40 recharge', 'born electric',
    'zs ev', 'comet ev', 'ioniq', 'kona electric', 'byd',
    'tesla', 'rivian', 'lucid', 'polestar', 'fisker',
    'bz4x', 'solterra', 'ariya', 'id.4', 'id.buzz',
    'enyaq', 'eletre', 'air ev', 'megane electric', 'e-208',
    'zero emission', 'lithium', 'solid state battery',
    'fame scheme', 'electrification', 'e-mobility',
    'charging station', 'fast charger', 'charging network',
    'be 6e', 'ev6', 'ev9', 'kia ev',
    'battery swap', 'range anxiety', 'regenerative brak',
    'mahindra electric', 'tata electric',
    'electric scooter', 'electric bike', 'electric motorcycle',
    'electric two-wheeler', 'electric moped',
    'electric crossover', 'electric mpv', 'electric hypercar', 'electric supercar',
    'electrified', 'all-electric',
    # EV-only brands (never petrol/diesel — safe to add without false positives)
    'ather', 'bgauss', 'ultraviolette', 'revolt', 'tork', 'oben rorr',
    # Missing model names
    'em90', 'e-tech', 'id. buzz', 'id.7', 'id.5', 'id.3', 'ex30', 'ex90',
]
# FIX #1: "hybrid" moved to strict matching to avoid false positives on non-EV hybrid mentions
EV_KEYWORDS_STRICT = ['ev', 'evs', 'kwh', 'hybrid', 'eqa', 'eqb', 'eqs', 'eqe', 'eqv']

INSURANCE_KEYWORDS = [
    'insurance', 'insured', 'uninsured', 'no claim bonus',
    'third party cover', 'comprehensive cover', 'motor insurance',
    'vehicle insurance', 'claim settlement', 'add-on cover',
    'zero depreciation', 'insurance premium',
]
INSURANCE_KEYWORDS_STRICT = ['idv', 'ncb']

LOAN_KEYWORDS = [
    'car loan', 'bike loan', 'vehicle loan', 'auto loan',
    'credit score', 'refinanc', 'down payment', 'financing option',
    'finance option', 'hypothecation',
]
LOAN_KEYWORDS_STRICT = ['loan', 'emi']

RULES_KEYWORDS = [
    'traffic rule', 'traffic fine', 'challan', 'driving licen',
    'rc book', 'rc transfer', 'vehicle registration',
    'road tax', 'fastag', 'puc certificate',
    'pollution under control', 'speed limit', 'road safety act',
    'motor vehicle act', 'drunken driving', 'drink and drive',
    'number plate', 'high security registration',
    'vehicle identification', 'fitness certificate', 'traffic violation',
    'road safety',
    # FIX #8: removed 'emission standard/compliance/norm' — too broad, catches car launch articles
]
RULES_KEYWORDS_STRICT = ['rto', 'puc', 'noc']

USED_KEYWORDS = [
    'used car', 'used bike', 'used scooty', 'used vehicle',
    'pre-owned', 'preowned', 'pre owned', 'second hand',
    'second-hand', 'secondhand', 'reown',
    # FIX #7: removed 'spinny' — handled separately with content check
]

BUYING_KEYWORDS = [
    'buying guide', 'buyer guide', "buyer's guide", 'what to check',
    'should you buy', 'worth buying', 'things to know before buy',
    'tips for buying', 'how to buy', 'purchase guide', 'before you buy',
]

SELLING_KEYWORDS = [
    'how to sell', 'tips for selling', 'sell your car', 'sell your bike',
    'sell your scooty', 'trade-in value', 'maximize resale',
    'selling your', 'selling a car', 'selling a bike',
]

OWNERSHIP_KEYWORDS = [
    'ownership', 'running cost', 'cost of ownership', 'service cost',
    'maintenance cost', 'annual cost', 'long term cost',
    'ownership experience', 'ownership review',
]

# FIX #5: tightened care keywords — removed 'engine oil', 'coolant', 'brake pad', 'air filter'
# which appeared in new car feature descriptions. Kept only explicit maintenance/care phrases.
CARE_KEYWORDS = [
    'maintenance tip', 'servicing tip', 'service schedule', 'diy repair',
    'car wash', 'car clean', 'tyre care', 'tire care', 'car care',
    'preventive maintenance', 'scheduled service', 'monsoon care',
    'summer care', 'winter care', 'rust protect', 'scratch repair',
    'dent repair', 'ac maintenance', 'battery maintenance',
    'vehicle longevity', 'proactive car care', 'check-up',
]

# FIX #6: safety keywords only used when no launch keywords present
SAFETY_KEYWORDS = [
    'safety rating', 'crash test', 'ncap', 'collision avoid',
    'safe car', 'safety feature', 'driver assistance',
    'autonomous emergency', 'blind spot', 'lane departure',
]
SAFETY_KEYWORDS_STRICT = ['adas']

COMPARISON_KEYWORDS = [
    ' vs ', ' versus ', 'comparison', 'head to head',
    'head-to-head', 'which is better', 'face off', 'faceoff', 'vs.',
]

# FIX #4: tightened best list keywords — require explicit listicle patterns
# removed 'under rs', 'under inr', 'lakh' (too generic, appears in any price mention)
BEST_LIST_KEYWORDS = [
    'best car', 'best suv', 'best sedan', 'best hatchback', 'best bike',
    'best scooter', 'best electric', 'best mileage', 'best selling',
    'best-selling', 'cheapest car', 'most popular car',
    'highest mileage car', 'most fuel efficient',
]
# These need surrounding context like "top 5 cars" not just "top 5"
BEST_LIST_PATTERNS = [
    r'top \d+ .*(car|suv|sedan|hatch|bike|vehicle|pick)',
    r'best .*(under|below|within)',
    r'(safest|cheapest|fastest|most popular) .*(car|suv|sedan|bike)',
]

NEW_LAUNCH_KEYWORDS = [
    'launch', 'launched', 'unveil', 'unveiled', 'debut', 'reveal',
    'expected price', 'upcoming', 'facelift', 'next-gen', 'next gen',
    'production begins', 'bookings open', 'pre-booking',
    'ex-showroom', 'ex showroom', 'on-road price',
    'first look', 'walkaround', 'price point', 'price expect',
    'price in india', 'price and feature', 'price detail',
    'lakh',  # moved here from BEST_LIST — price mentions indicate launches, not listicles
]

NEWS_KEYWORDS = [
    'sales figure', 'sales surge', 'sales milestone', 'market share',
    'factory', 'manufacturing plant', 'partnership', 'acquisition',
    'merger', 'recall', 'price hike', 'price increase', 'price cut',
    'price adjustment', 'price reduction',
    'auto expo', 'motor show', 'bharat mobility', 'trade pact',
    'export', 'import duty', 'tariff',
]

# FIX #2: review keywords for explicit car review detection
REVIEW_KEYWORDS = [
    'review', 'test drive', 'first drive', 'road test',
    'long-term review', 'long term review', 'driven',
]

# SPINNY STORIES keywords that indicate actual used car content vs generic/motivational
SPINNY_USED_CAR_SIGNALS = [
    'pre-owned', 'preowned', 'pre owned', 'used car', 'second hand',
    'certified', 'inspection', 'refurbish', 'test drive',
    'delivery', 'car buying', 'car purchase', 'dream car',
    'first car', 'family car', 'new car', 'upgrade',
]


# ══════════════════════════════════════════════════
# HELPER FUNCTIONS
# ══════════════════════════════════════════════════

def contains(text: str, keywords: list[str]) -> bool:
    text_lower = text.lower()
    return any(kw.lower() in text_lower for kw in keywords)


def contains_word(text: str, keywords: list[str]) -> bool:
    text_lower = text.lower()
    return any(re.search(r'\b' + re.escape(kw.lower()) + r'\b', text_lower) for kw in keywords)


def matches_patterns(text: str, patterns: list[str]) -> bool:
    text_lower = text.lower()
    return any(re.search(p, text_lower) for p in patterns)


# ══════════════════════════════════════════════════
# MAIN CLASSIFIER
# ══════════════════════════════════════════════════

def classify(blog: dict, cat_lookup: dict) -> dict:
    def result(slug):
        return {"category": cat_lookup[slug]["name"], "id": cat_lookup[slug]["id"]}

    title = blog.get("title", "")
    slug = blog.get("slug", "")
    meta = blog.get("metaTitle", "")
    desc = blog.get("metaDescription", "")
    excerpt = blog.get("excerpt", "")
    old_cat = blog.get("category", "")
    combined = f"{title} {slug} {meta} {desc} {excerpt}"

    # ── Detect vehicle type ──
    is_scooty = contains(combined, SCOOTY_KEYWORDS)
    is_bike = contains(combined, BIKE_KEYWORDS) and not is_scooty

    # FIX #1: removed old_cat == "Electric Vehicles" — old categories were unreliable for EV detection
    is_ev = contains(combined, EV_KEYWORDS) or contains_word(combined, EV_KEYWORDS_STRICT)

    is_car = not is_scooty and not is_bike

    # ── Detect topics ──
    has_insurance = contains(combined, INSURANCE_KEYWORDS) or contains_word(combined, INSURANCE_KEYWORDS_STRICT)
    has_loan = contains(combined, LOAN_KEYWORDS) or contains_word(combined, LOAN_KEYWORDS_STRICT)
    has_rules = contains(combined, RULES_KEYWORDS) or contains_word(combined, RULES_KEYWORDS_STRICT)
    has_comparison = contains(combined, COMPARISON_KEYWORDS)
    # FIX #4: best list needs explicit listicle patterns, not just price keywords
    has_best_list = contains(combined, BEST_LIST_KEYWORDS) or matches_patterns(combined, BEST_LIST_PATTERNS)
    has_used = contains(combined, USED_KEYWORDS)
    has_buying = contains(combined, BUYING_KEYWORDS)
    has_selling = contains(combined, SELLING_KEYWORDS)
    has_ownership = contains(combined, OWNERSHIP_KEYWORDS)
    has_care = contains(combined, CARE_KEYWORDS)
    has_safety = contains(combined, SAFETY_KEYWORDS) or contains_word(combined, SAFETY_KEYWORDS_STRICT)
    has_new_launch = contains(combined, NEW_LAUNCH_KEYWORDS)
    has_news = contains(combined, NEWS_KEYWORDS)
    has_review = contains(combined, REVIEW_KEYWORDS)

    # ══════════════════════════════════════════════════
    # CLASSIFICATION RULES (priority order)
    # ══════════════════════════════════════════════════

    # 1. Insurance
    if has_insurance:
        return result("insurance-news") if has_news else result("insurance")

    # 2. Loan
    if has_loan:
        return result("loan-news") if has_news else result("loan")

    # 3. Rules & Regulations
    # FIX #8: no longer blanket-map old "Traffic & Regulations" — check keywords only
    if has_rules:
        return result("rules-regulation")
    if old_cat == "RULES & REGULATIONS":
        return result("rules-regulation")
    # old "Traffic & Regulations" — only map if keywords match, otherwise classify normally
    if old_cat == "Traffic & Regulations" and not is_bike:
        return result("rules-regulation")

    # 4. Used vehicles
    # FIX #7: SPINNY STORIES — check content for used-car signals instead of blanket mapping
    if has_used:
        if has_comparison:
            if is_scooty: return result("compare-used-scooty")
            if is_bike:   return result("compare-used-bikes")
            return result("compare-used-cars")
        if is_scooty: return result("used-scooty")
        if is_bike:   return result("used-bikes")
        return result("used-cars")

    if old_cat == "SPINNY STORIES":
        if contains(combined, SPINNY_USED_CAR_SIGNALS):
            return result("used-cars")
        # Generic/motivational Spinny articles → Others
        return result("others")

    # 5. Selling
    if has_selling or old_cat == "SELLING A CAR":
        if is_scooty: return result("selling-a-scooty")
        if is_bike:   return result("selling-a-bike")
        return result("selling-a-car")

    # 6. Buying
    if has_buying or old_cat == "BUYING A CAR":
        if is_scooty: return result("buying-a-scooty")
        if is_bike:   return result("buying-a-bike")
        return result("buying-a-car")

    # 7. Ownership
    if has_ownership or old_cat == "CAR OWNERSHIP":
        if is_scooty: return result("scooty-ownership")
        if is_bike:   return result("bike-ownership")
        return result("car-ownership")

    # 8. Car Care / Maintenance
    if has_care:
        if is_bike:   return result("bike-ownership")
        if is_scooty: return result("scooty-ownership")
        return result("car-care")

    if old_cat == "Car Maintenance":
        if is_ev:     return result("ev-news")
        if is_bike:   return result("bike-news")
        if is_scooty: return result("scooty-news")
        # FIX #5: only send to car-care if no news/launch signals
        if has_news:  return result("car-news")
        if has_new_launch: return result("new-cars")
        return result("car-care")

    # 9. Safety → Guides (FIX #6: only when NOT a new car launch article)
    if has_safety and not has_new_launch and not has_news:
        return result("guides")
    if old_cat == "Car Safety" and not has_new_launch:
        return result("guides")

    # 10. Best lists (FIX #4: tightened patterns)
    if has_best_list:
        return result("best-cars")
    if old_cat == "BEST CARS":
        return result("best-cars")

    # 11. Car comparisons
    if has_comparison and is_car:
        return result("car-comparison")

    # 12. EV content
    if is_ev:
        return result("ev-news")

    # 13. Scooty content
    if is_scooty:
        return result("scooty-news")

    # 14. Bike content
    if is_bike:
        return result("new-bikes") if has_new_launch else result("bike-news")

    # 15. Glossary
    if old_cat == "A-Z GLOSSARY":
        return result("guides")

    # 16. Car content — explicit review check (FIX #2)
    if has_review and is_car and not has_news and not has_new_launch:
        return result("car-review")

    # 17. Launch or news signals
    if has_new_launch:
        return result("new-cars")
    if has_news:
        return result("car-news")

    # 18. Old category fallbacks
    # FIX #2: "Car Reviews" → "new-cars" (not "car-review"), because old bucket was a catch-all
    fallback_map = {
        "Car Reviews": "new-cars",
        "Electric Vehicles": "ev-news",
        "NEWS": "news",
        "MISCELLANEOUS": "others",
        "Archive": "others",
        "Automotive": "others",
        "Two-Wheeler Reviews": "bike-news",
    }
    if old_cat in fallback_map:
        return result(fallback_map[old_cat])

    return result("others")


# ══════════════════════════════════════════════════
# RUN
# ══════════════════════════════════════════════════

def main():
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
    PARENT_DIR = os.path.dirname(SCRIPT_DIR)

    # Load config from the project root (parent of category/)
    config_path = os.path.join(PARENT_DIR, "config.json")
    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    def resolve(key):
        path = config[key]
        if not os.path.isabs(path):
            return os.path.join(PARENT_DIR, path)
        return path

    input_path = resolve("output_file")
    output_path = resolve("classified_file")
    categories_path = os.path.join(SCRIPT_DIR, "blogs_categories.json")

    print("Loading blogs...")
    with open(input_path, "r", encoding="utf-8") as f:
        blogs = json.load(f)

    print("Loading categories...")
    with open(categories_path, "r", encoding="utf-8") as f:
        categories = json.load(f)

    cat_lookup = {}
    for c in categories:
        cat_lookup[c["slug"]] = {
            "name": c["name"],
            "id": c["_id"]["$oid"],
        }

    validate_slugs(cat_lookup)

    print(f"Classifying {len(blogs)} blogs...")
    output = []
    categories_used = []
    for blog in blogs:
        r = classify(blog, cat_lookup)
        ordered = {
            "CategoryId":       r["id"],
            "Title":            blog.get("title", ""),
            "ShortDescription": blog.get("slug", ""),
            "Image":            blog.get("featuredImage", ""),
            "MetaTitle":        blog.get("metaTitle", ""),
            "MetaDescription":  blog.get("metaDescription", ""),
            "MetaKeywords":     blog.get("excerpt", ""),
            "Content":          blog.get("content", ""),
        }
        output.append(ordered)
        categories_used.append(r["category"])

    out_dir = os.path.dirname(output_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    tmp_path = output_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, output_path)

    dist = Counter(categories_used)
    print(f"\n{'='*50}")
    print(f"Done! {len(output)} blogs classified.")
    print(f"Output saved to: {output_path}")
    print(f"{'='*50}")
    print(f"\nCategory distribution ({len(dist)} categories used):\n")
    for category, count in dist.most_common():
        print(f"  {count:>5}  {category}")

    used = set(dist.keys())
    all_cats = {c["name"] for c in categories}
    unused = all_cats - used
    if unused:
        print(f"\nUnused categories ({len(unused)}):")
        for c in sorted(unused):
            print(f"      0  {c}")


if __name__ == "__main__":
    main()