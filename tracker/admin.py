from django.contrib import admin
from django.db.models import Count
from .models import (
    DataSource, GeneratedReport, Product, Review, ReviewAlertPreference,
    SentimentResult, SupportRequest,
)

class ReviewInline(admin.TabularInline):
    model = Review
    extra = 0
    fields = ("text", "label", "source", "created_at")
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "user", "created_at", "review_count")
    list_filter = ("created_at", "user")
    search_fields = ("name", "category", "user__username", "user__email")
    readonly_fields = ("created_at",)
    inlines = (ReviewInline,)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_review_count=Count("reviews"))

    @admin.display(description="Reviews")
    def review_count(self, obj):
        return obj._review_count

@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("product", "label", "polarity_score", "confidence_pct", "source", "created_at")
    list_filter = ("label", "source", "created_at", "product")
    search_fields = ("text", "cleaned_text", "product__name", "product__user__username")
    readonly_fields = (
        "product", "data_source", "external_id", "text", "cleaned_text",
        "label", "source", "created_at",
    )
    date_hierarchy = "created_at"
    list_select_related = ("product", "product__user")

    def has_add_permission(self, request):
        return False

    @admin.display(description="Polarity")
    def polarity_score(self, obj):
        return obj.sentiment_result.polarity_score

    @admin.display(description="Confidence")
    def confidence_pct(self, obj):
        return f"{obj.sentiment_result.confidence_pct}%"

@admin.register(DataSource)
class DataSourceAdmin(admin.ModelAdmin):
    list_display = (
        "source_name", "source_type", "is_active", "last_status",
        "last_run_at", "last_review_count",
    )
    list_filter = ("source_type", "is_active", "last_status")
    search_fields = ("source_name", "base_url", "last_error")
    list_editable = ("is_active",)
    readonly_fields = ("last_run_at", "last_status", "last_review_count", "last_error")

@admin.register(SentimentResult)
class SentimentResultAdmin(admin.ModelAdmin):
    list_display = ("review", "polarity_score", "confidence_pct", "model_version", "created_at")
    list_filter = ("model_version", "created_at")
    search_fields = ("review__text", "review__product__name")
    readonly_fields = ("review", "polarity_score", "confidence_pct", "model_version", "created_at")

@admin.register(GeneratedReport)
class GeneratedReportAdmin(admin.ModelAdmin):
    list_display = (
        "product", "user", "total_reviews", "final_score",
        "is_flagged", "created_at",
    )
    list_filter = ("is_flagged", "created_at")
    search_fields = ("product__name", "user__username", "flag_reason")
    list_editable = ("is_flagged",)
    readonly_fields = (
        "user", "product", "start_date", "end_date", "total_reviews",
        "positive_count", "neutral_count", "negative_count", "final_score",
        "flag_reason", "created_at",
    )

@admin.register(ReviewAlertPreference)
class ReviewAlertPreferenceAdmin(admin.ModelAdmin):
    list_display = ("user", "negative_threshold", "updated_at")
    search_fields = ("user__username", "user__email")
    readonly_fields = ("updated_at",)

@admin.register(SupportRequest)
class SupportRequestAdmin(admin.ModelAdmin):
    list_display = ("subject", "category", "user", "status", "created_at")
    list_filter = ("category", "status", "created_at")
    search_fields = ("subject", "message", "user__username", "user__email")
    readonly_fields = ("user", "created_at", "updated_at")
    list_editable = ("status",)
    date_hierarchy = "created_at"
    list_select_related = ("user",)
