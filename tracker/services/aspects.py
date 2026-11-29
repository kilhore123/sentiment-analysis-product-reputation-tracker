"""Keyword-based aspect summaries built from each review's existing sentiment score."""
import re
from collections import defaultdict

ASPECT_KEYWORDS = {
    "Quality & reliability": ("quality", "build", "broken", "defect", "durable", "reliable", "material", "performance"),
    "Price & value": ("price", "cost", "value", "expensive", "cheap", "worth", "overpriced"),
    "Delivery & packaging": ("delivery", "shipping", "arrived", "package", "packaging", "courier", "late"),
    "Battery & charging": ("battery", "charge", "charging", "power", "backup"),
    "Design & comfort": ("design", "look", "comfortable", "comfort", "fit", "appearance", "lightweight"),
    "Customer support": ("support", "service", "refund", "return", "warranty", "replacement", "help"),
}
ASPECT_PATTERNS = {
    aspect: re.compile(r"\b(?:" + "|".join(re.escape(word) for word in keywords) + r")\b", re.IGNORECASE)
    for aspect, keywords in ASPECT_KEYWORDS.items()
}

def summarize_aspects(reviews):
    results = defaultdict(lambda: {"mentions": 0, "positive": 0, "neutral": 0, "negative": 0, "polarity_total": 0.0, "examples": []})
    review_count = 0
    classified_reviews = set()

    for review in reviews:
        review_count += 1
        matching_aspects = [
            aspect for aspect, pattern in ASPECT_PATTERNS.items()
            if pattern.search(review.text)
        ]
        if matching_aspects:
            classified_reviews.add(review.pk)
        for aspect in matching_aspects:
            row = results[aspect]
            row["mentions"] += 1
            row[review.label.lower()] += 1
            row["polarity_total"] += float(review.sentiment_result.polarity_score)
            if review.label == "Negative" and len(row["examples"]) < 2:
                row["examples"].append(review.text)

    aspects = [
        {
            "name": name,
            "mentions": row["mentions"],
            "positive": row["positive"],
            "neutral": row["neutral"],
            "negative": row["negative"],
            "average_polarity": round(row["polarity_total"] / row["mentions"], 3),
            "negative_examples": row["examples"],
        }
        for name, row in results.items()
    ]
    aspects.sort(key=lambda aspect: (-aspect["mentions"], aspect["name"]))
    return {
        "review_count": review_count,
        "classified_count": len(classified_reviews),
        "unclassified_count": review_count - len(classified_reviews),
        "aspects": aspects,
    }
