"""Persist normalized review text and its separate sentiment-analysis result."""
from django.utils import timezone

from tracker.models import DataSource, Review, SentimentResult
from .sentiment import MODEL_VERSION, NLPProcessor


def get_data_source(source_name, source_type, base_url=""):
    source, _ = DataSource.objects.get_or_create(
        source_name=source_name,
        source_type=source_type,
        base_url=base_url,
    )
    return source


def save_analyzed_review(product, text, source, data_source, external_id=None, processor=None):
    processor = processor or NLPProcessor()
    lookup = {}
    if data_source and external_id:
        lookup = {"data_source": data_source, "external_id": external_id}

    if lookup:
        review, created = Review.objects.get_or_create(
            **lookup,
            defaults={
                "product": product,
                "text": text,
                "source": source,
            },
        )
    else:
        review = Review.objects.create(
            product=product,
            data_source=data_source,
            external_id=external_id,
            text=text,
            source=source,
        )
        created = True

    if created or not hasattr(review, "sentiment_result"):
        cleaned, polarity, label, confidence = processor.analyze(text)
        review.cleaned_text = cleaned
        review.label = label
        review.save(update_fields=["cleaned_text", "label"])
        SentimentResult.objects.update_or_create(
            review=review,
            defaults={
                "polarity_score": polarity,
                "confidence_pct": confidence,
                "model_version": MODEL_VERSION,
            },
        )
    return review, created


def record_source_run(source, status, review_count=0, error=""):
    source.last_run_at = timezone.now()
    source.last_status = status
    source.last_review_count = review_count
    source.last_error = error[:5000]
    source.save(update_fields=[
        "last_run_at", "last_status", "last_review_count", "last_error",
    ])
