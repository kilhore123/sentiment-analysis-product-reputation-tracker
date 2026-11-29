"""Reputation index based on review polarity, volume, and recency."""
from datetime import date

from django.utils import timezone

REPUTATION_HALF_LIFE_DAYS = 90
LOW_REPUTATION_THRESHOLD = 35
NEGATIVE_SPIKE_THRESHOLD = 50
MIN_ANOMALY_REVIEW_COUNT = 5


def calculate_reputation(reviews, as_of: date | None = None):
    as_of = as_of or timezone.localdate()
    weighted_polarity = 0.0
    total_weight = 0.0
    review_count = 0

    for review in reviews:
        try:
            polarity = float(review.sentiment_result.polarity_score)
        except AttributeError:
            continue
        created_at = review.created_at
        review_date = timezone.localtime(created_at).date() if timezone.is_aware(created_at) else created_at.date()
        age_days = max((as_of - review_date).days, 0)
        weight = 0.5 ** (age_days / REPUTATION_HALF_LIFE_DAYS)
        weighted_polarity += polarity * weight
        total_weight += weight
        review_count += 1

    if not review_count or not total_weight:
        return None
    return round(max(0.0, min(100.0, 50 + 50 * weighted_polarity / total_weight)), 2)


def anomaly_reason(total, negative, score):
    if total < MIN_ANOMALY_REVIEW_COUNT:
        return ""
    negative_share = negative * 100 / total
    reasons = []
    if score is not None and score < LOW_REPUTATION_THRESHOLD:
        reasons.append(f"Reputation score below {LOW_REPUTATION_THRESHOLD}")
    if negative_share >= NEGATIVE_SPIKE_THRESHOLD:
        reasons.append(f"Negative reviews at {negative_share:.0f}%")
    return "; ".join(reasons)
