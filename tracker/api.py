from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import Product, Review
from .services.reputation import calculate_reputation


def _visible_products(user):
    return Product.objects.all() if user.is_staff else Product.objects.filter(user=user)


@api_view(["GET"])
def api_products(request):
    products = _visible_products(request.user).prefetch_related(
        "reviews__sentiment_result",
        "reviews__data_source",
    )
    payload = []
    for product in products:
        reviews = list(product.reviews.all())
        analyzed = [review for review in reviews if hasattr(review, "sentiment_result")]
        payload.append({
            "id": product.pk,
            "name": product.name,
            "category": product.category,
            "source_url": product.url,
            "review_count": len(analyzed),
            "reputation_score": calculate_reputation(analyzed),
            "sentiment": {
                label.lower(): sum(review.label == label for review in analyzed)
                for label in ("Positive", "Neutral", "Negative")
            },
        })
    return Response(payload)


@api_view(["GET"])
def api_product_reviews(request, pk):
    product = get_object_or_404(_visible_products(request.user), pk=pk)
    reviews = Review.objects.filter(product=product).select_related(
        "sentiment_result", "data_source",
    ).order_by("-created_at")
    return Response({
        "product": {"id": product.pk, "name": product.name},
        "reviews": [{
            "id": review.pk,
            "text": review.text,
            "cleaned_text": review.cleaned_text,
            "sentiment": review.label,
            "polarity_score": float(review.sentiment_result.polarity_score),
            "confidence_pct": float(review.sentiment_result.confidence_pct),
            "source": review.data_source.source_name if review.data_source_id else review.source,
            "scraped_at": review.created_at.isoformat(),
        } for review in reviews if hasattr(review, "sentiment_result")],
    })
