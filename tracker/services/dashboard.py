"""DashboardGenerator: aggregates stored reviews for charts and export."""
from collections import defaultdict
from datetime import timedelta

import pandas as pd
from django.utils import timezone

from .reputation import calculate_reputation

class DashboardGenerator:
    def __init__(self, product):
        self.product = product
        self.reviews = list(
            product.reviews.select_related("sentiment_result").order_by("-created_at")
        )
        self.df = pd.DataFrame([{
            "text": review.text,
            "polarity": float(review.sentiment_result.polarity_score),
            "label": review.label,
            "source": review.source,
            "created_at": review.created_at,
        } for review in self.reviews if hasattr(review, "sentiment_result")])

    def summary(self):
        labels = ["Positive", "Neutral", "Negative"]
        if self.df.empty:
            today = timezone.localdate()
            dates = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
            return {
                "labels": labels, "counts": [0, 0, 0], "total": 0, "avg": 0,
                "breakdown": [{"label": label, "count": 0} for label in labels],
                "positive_rate": 0, "bins": [0] * 5,
                "bin_labels": ["Very negative", "Negative", "Neutral", "Positive", "Very positive"],
                "timeline_labels": [day.strftime("%a") for day in dates],
                "timeline": {label.lower(): [0] * 7 for label in labels},
                "reputation_score": None,
            }

        counts = [int((self.df.label == l).sum()) for l in labels]
        bins = pd.cut(self.df.polarity, [-1.01, -0.6, -0.2, 0.2, 0.6, 1.01]).value_counts(sort=False)
        today = timezone.localdate()
        dates = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
        date_indexes = {day: index for index, day in enumerate(dates)}
        timeline = {label.lower(): [0] * 7 for label in labels}
        for review in self.df.itertuples():
            if pd.isna(review.created_at):
                continue
            review_date = timezone.localtime(review.created_at).date()
            if review_date in date_indexes and review.label in labels:
                timeline[review.label.lower()][date_indexes[review_date]] += 1

        return {"labels": labels, "counts": counts, "total": len(self.df),
                "breakdown": [{"label": label, "count": count} for label, count in zip(labels, counts)],
                "avg": round(float(self.df.polarity.mean()), 3),
                "positive_rate": round(counts[0] * 100 / len(self.df), 1),
                "bins": [int(b) for b in bins],
                "bin_labels": ["Very negative", "Negative", "Neutral", "Positive", "Very positive"],
                "timeline_labels": [day.strftime("%a") for day in dates],
                "timeline": timeline,
                "reputation_score": calculate_reputation(self.reviews)}
