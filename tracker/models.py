from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

class Product(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="products")
    name = models.CharField(max_length=200, db_column="product_name")
    category = models.CharField(max_length=100, default="Uncategorized")
    url = models.URLField(max_length=500, blank=True, db_column="source_url")
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at"]
        db_table = "products"
    def __str__(self):
        return self.name

class DataSource(models.Model):
    TYPES = [
        ("demo", "Synthetic demo feed"),
        ("scraped", "Public review page"),
        ("csv", "CSV import"),
        ("pasted", "Pasted reviews"),
    ]
    STATUSES = [
        ("never", "Not run"),
        ("success", "Succeeded"),
        ("error", "Failed"),
    ]
    source_name = models.CharField(max_length=100)
    source_type = models.CharField(max_length=20, choices=TYPES, default="demo")
    base_url = models.URLField(max_length=500, blank=True)
    is_active = models.BooleanField(default=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=20, choices=STATUSES, default="never")
    last_error = models.TextField(blank=True)
    last_review_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["source_name", "pk"]
        db_table = "data_sources"

    def __str__(self):
        return self.source_name

class Review(models.Model):
    LABELS = [("Positive", "Positive"), ("Negative", "Negative"), ("Neutral", "Neutral")]
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="reviews")
    data_source = models.ForeignKey(
        DataSource, on_delete=models.SET_NULL, null=True, blank=True, related_name="reviews",
    )
    external_id = models.CharField(max_length=150, null=True, blank=True)
    text = models.TextField(db_column="raw_text")
    cleaned_text = models.TextField(blank=True)
    label = models.CharField(max_length=10, choices=LABELS, db_column="sentiment_label")
    source = models.CharField(max_length=20, default="scraped")  # scraped / pasted
    created_at = models.DateTimeField(auto_now_add=True, db_column="scraped_at")

    class Meta:
        db_table = "reviews"
        constraints = [
            models.UniqueConstraint(
                fields=("data_source", "external_id"),
                name="unique_source_external_review",
            ),
        ]

    def __str__(self):
        return f"{self.label}: {self.text[:60]}"

class SentimentResult(models.Model):
    review = models.OneToOneField(Review, on_delete=models.CASCADE, related_name="sentiment_result")
    polarity_score = models.DecimalField(max_digits=4, decimal_places=3)
    confidence_pct = models.DecimalField(max_digits=5, decimal_places=2)
    model_version = models.CharField(max_length=60, default="tfidf-logistic-demo-v1")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.review.label} ({self.polarity_score})"

    class Meta:
        db_table = "sentiment_results"

class GeneratedReport(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="generated_reports")
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, null=True, blank=True, related_name="generated_reports",
    )
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    total_reviews = models.PositiveIntegerField(default=0)
    positive_count = models.PositiveIntegerField(default=0)
    neutral_count = models.PositiveIntegerField(default=0)
    negative_count = models.PositiveIntegerField(default=0)
    final_score = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    is_flagged = models.BooleanField(default=False)
    flag_reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        db_table = "generated_reports"

    def __str__(self):
        product_name = self.product.name if self.product_id else "All products"
        return f"{product_name} report ({self.created_at:%Y-%m-%d})"

class ReviewAlertPreference(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="review_alert_preference")
    negative_threshold = models.PositiveSmallIntegerField(
        default=30, validators=[MinValueValidator(1), MaxValueValidator(100)],
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user} alert threshold: {self.negative_threshold}%"

class SupportRequest(models.Model):
    CATEGORIES = [
        ("help", "Using the project"),
        ("bug", "Report a problem"),
        ("complaint", "Complaint"),
        ("other", "Other"),
    ]
    STATUSES = [
        ("open", "Open"),
        ("in_progress", "In progress"),
        ("resolved", "Resolved"),
    ]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="support_requests")
    category = models.CharField(max_length=20, choices=CATEGORIES, default="help")
    subject = models.CharField(max_length=150)
    message = models.TextField(max_length=5000)
    status = models.CharField(max_length=20, choices=STATUSES, default="open")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_category_display()}: {self.subject}"
