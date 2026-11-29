import csv
import hashlib
import io
from urllib.parse import urlparse
from requests.exceptions import RequestException
from django.contrib import messages
from django.core.management import call_command
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth import login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.core.paginator import Paginator
from django.db.models import Avg, Count, Prefetch, Q
from django.utils.text import slugify
from django.views.decorators.http import require_POST
from .forms import (
    AccountProfileForm, RegisterForm, ReportFilterForm, ReviewAlertPreferenceForm,
    ReviewCsvImportForm, SearchForm, SupportRequestForm,
)
from .models import (
    DataSource, GeneratedReport, Product, Review, ReviewAlertPreference,
    SentimentResult, SupportRequest,
)
from .services.aspects import summarize_aspects
from .services.dashboard import DashboardGenerator
from .services.ingestion import get_data_source, record_source_run, save_analyzed_review
from .services.reputation import anomaly_reason, calculate_reputation
from .services.scraper import ScrapingEngine
from .services.sentiment import retrain_model, training_metrics

MIN_ALERT_REVIEWS = 5

def _products_for(user):  # Admin (staff) sees everything; users see their own (ORM = SQL-injection safe)
    return Product.objects.all() if user.is_staff else Product.objects.filter(user=user)

def _products_with_review_metrics(user):
    return _products_for(user).annotate(
        review_count=Count("reviews", filter=Q(reviews__sentiment_result__isnull=False)),
        positive_count=Count(
            "reviews",
            filter=Q(reviews__label="Positive", reviews__sentiment_result__isnull=False),
        ),
        average_polarity=Avg("reviews__sentiment_result__polarity_score"),
    ).prefetch_related(Prefetch(
        "reviews",
        queryset=Review.objects.select_related("sentiment_result"),
    ))

def _read_reviews_csv(uploaded_file):
    try:
        content = uploaded_file.read().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError("The CSV must be saved as UTF-8.") from exc

    reader = csv.DictReader(io.StringIO(content))
    if not reader.fieldnames:
        raise ValidationError("The CSV is empty or has no header row.")
    headers = {header.strip().lower(): header for header in reader.fieldnames if header}
    text_column = headers.get("review") or headers.get("text")
    if not text_column:
        raise ValidationError("Add a column named 'review' or 'text' to the CSV.")

    texts = []
    try:
        for row in reader:
            text = (row.get(text_column) or "").strip()
            if text:
                texts.append(text)
                if len(texts) > 500:
                    raise ValidationError("A single import can contain at most 500 non-empty reviews.")
    except csv.Error as exc:
        raise ValidationError("The CSV could not be read. Check its quoting and delimiters.") from exc
    if not texts:
        raise ValidationError("The CSV does not contain any non-empty reviews.")
    return texts

def _report_reviews_for(user, cleaned_data):
    reviews = Review.objects.filter(product__in=_products_for(user)).select_related("product")
    product = cleaned_data.get("product")
    if product:
        reviews = reviews.filter(product=product)
    if cleaned_data.get("start_date"):
        reviews = reviews.filter(created_at__date__gte=cleaned_data["start_date"])
    if cleaned_data.get("end_date"):
        reviews = reviews.filter(created_at__date__lte=cleaned_data["end_date"])
    return reviews.select_related("sentiment_result", "data_source").order_by("-created_at")

def _sentiment_summary(reviews):
    results = SentimentResult.objects.filter(review__in=reviews)
    return results.aggregate(
        total=Count("review_id"),
        average=Avg("polarity_score"),
        positive=Count("pk", filter=Q(review__label="Positive")),
        neutral=Count("pk", filter=Q(review__label="Neutral")),
        negative=Count("pk", filter=Q(review__label="Negative")),
    )

def register(request):
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.save())
        return redirect("search")
    return render(request, "registration/register.html", {"form": form})

@login_required
def search(request):
    form = SearchForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        texts, source = [], "scraped"
        data_source = None
        if d["pasted"]:
            texts, source = [l.strip() for l in d["pasted"].splitlines() if l.strip()], "pasted"
            data_source = get_data_source("Pasted review submission", "pasted")
        else:
            host = urlparse(d["url"]).netloc or "User-provided review page"
            data_source = get_data_source(host[:100], "scraped", d["url"])
            try:
                texts = ScrapingEngine().scrape(d["url"], d["max_reviews"])
            except RequestException as exc:
                record_source_run(data_source, "error", error=str(exc))
                messages.error(request, f"Could not scrape that URL: {exc}")
        if texts:
            product = Product.objects.create(
                user=request.user,
                name=d["name"],
                category=d.get("category") or "Uncategorized",
                url=d["url"],
            )
            for index, text in enumerate(texts[: d["max_reviews"]]):
                external_id = hashlib.sha256(
                    f"{product.pk}:{index}:{text}".encode("utf-8"),
                ).hexdigest()
                save_analyzed_review(
                    product, text, source, data_source, external_id=external_id,
                )
            record_source_run(data_source, "success", len(texts[: d["max_reviews"]]))
            return redirect("dashboard", pk=product.pk)
        if data_source and data_source.last_status != "error":
            record_source_run(data_source, "success")
        if not messages.get_messages(request):
            messages.warning(request, "No reviews found. Update SELECTORS in scraper.py or paste reviews instead.")
    product_queryset = _products_for(request.user)
    products = product_queryset.annotate(
        review_count=Count("reviews", filter=Q(reviews__sentiment_result__isnull=False)),
        positive_count=Count("reviews", filter=Q(
            reviews__label="Positive", reviews__sentiment_result__isnull=False,
        )),
    ).prefetch_related(Prefetch(
        "reviews",
        queryset=Review.objects.select_related("sentiment_result"),
    ))[:8]
    for product in products:
        product.reputation_score = calculate_reputation(product.reviews.all())
    reviews_queryset = Review.objects.filter(product__in=product_queryset).select_related("sentiment_result")
    review_summary = _sentiment_summary(reviews_queryset)
    return render(request, "tracker/search.html", {
        "form": form,
        "products": products,
        "overview": {
            "product_count": product_queryset.count(),
            "total_reviews": review_summary["total"] or 0,
            "average": round(float(review_summary["average"] or 0), 3),
            "positive_count": review_summary["positive"] or 0,
            "negative_count": review_summary["negative"] or 0,
            "reputation_score": calculate_reputation(reviews_queryset),
        },
    })

@login_required
def products(request):
    product_queryset = _products_with_review_metrics(request.user)
    query = request.GET.get("q", "").strip()
    if query:
        product_queryset = product_queryset.filter(name__icontains=query)
    product_queryset = product_queryset.order_by("-created_at", "-pk")
    page_obj = Paginator(product_queryset, 12).get_page(request.GET.get("page"))
    for product in page_obj:
        product.reputation_score = calculate_reputation(product.reviews.all())
    query_params = request.GET.copy()
    query_params.pop("page", None)
    return render(request, "tracker/products.html", {
        "page_obj": page_obj,
        "query": query,
        "pagination_query": query_params.urlencode(),
        "product_total": page_obj.paginator.count,
    })

@login_required
def product_search(request):
    query = request.GET.get("q", "").strip()
    product_queryset = _products_with_review_metrics(request.user)
    if query:
        product_queryset = product_queryset.filter(
            Q(name__icontains=query) | Q(category__icontains=query),
        )
    product_queryset = product_queryset.order_by("-created_at", "-pk")
    page_obj = Paginator(product_queryset, 12).get_page(request.GET.get("page"))
    for product in page_obj:
        product.reputation_score = calculate_reputation(product.reviews.all())
    query_params = request.GET.copy()
    query_params.pop("page", None)
    return render(request, "tracker/product_search.html", {
        "page_obj": page_obj,
        "query": query,
        "pagination_query": query_params.urlencode(),
        "product_total": page_obj.paginator.count,
    })

@login_required
def reviews(request):
    product_queryset = _products_for(request.user)
    review_queryset = Review.objects.filter(product__in=product_queryset).select_related(
        "product", "sentiment_result", "data_source",
    )
    query = request.GET.get("q", "").strip()
    sentiment = request.GET.get("sentiment", "")
    product_id = request.GET.get("product", "")

    if query:
        review_queryset = review_queryset.filter(text__icontains=query)
    if sentiment in {"Positive", "Neutral", "Negative"}:
        review_queryset = review_queryset.filter(label=sentiment)
    else:
        sentiment = ""
    if product_id.isdigit() and product_queryset.filter(pk=product_id).exists():
        review_queryset = review_queryset.filter(product_id=product_id)
    else:
        product_id = ""

    review_queryset = review_queryset.order_by("-created_at")
    page_obj = Paginator(review_queryset, 20).get_page(request.GET.get("page"))
    query_params = request.GET.copy()
    query_params.pop("page", None)
    return render(request, "tracker/reviews.html", {
        "page_obj": page_obj,
        "query": query,
        "sentiment": sentiment,
        "selected_product": product_id,
        "products": product_queryset.order_by("name"),
        "pagination_query": query_params.urlencode(),
        "review_total": page_obj.paginator.count,
    })

@login_required
def compare(request):
    product_queryset = _products_for(request.user).annotate(
        review_count=Count("reviews", filter=Q(reviews__sentiment_result__isnull=False)),
        positive_count=Count("reviews", filter=Q(
            reviews__label="Positive", reviews__sentiment_result__isnull=False,
        )),
        neutral_count=Count("reviews", filter=Q(
            reviews__label="Neutral", reviews__sentiment_result__isnull=False,
        )),
        negative_count=Count("reviews", filter=Q(
            reviews__label="Negative", reviews__sentiment_result__isnull=False,
        )),
        average_polarity=Avg("reviews__sentiment_result__polarity_score"),
    ).prefetch_related(Prefetch(
        "reviews",
        queryset=Review.objects.select_related("sentiment_result"),
    )).order_by("-created_at", "-pk")
    all_products = list(product_queryset)
    for product in all_products:
        product.reputation_score = calculate_reputation(product.reviews.all())
    request_ids = request.GET.getlist("products")
    requested_ids = list(dict.fromkeys(request_ids))[:4]
    allowed_ids = {str(product.pk) for product in all_products}
    selected_ids = [product_id for product_id in requested_ids if product_id in allowed_ids]
    selected_products = [
        product for product in all_products if str(product.pk) in selected_ids
    ]
    product_options = [
        {"product": product, "selected": str(product.pk) in selected_ids}
        for product in all_products
    ]
    chart_data = [{
        "name": product.name,
        "positive": product.positive_count,
        "neutral": product.neutral_count,
        "negative": product.negative_count,
        "average": round(product.average_polarity or 0, 3),
    } for product in selected_products]
    return render(request, "tracker/compare.html", {
        "product_options": product_options,
        "selected_products": selected_products,
        "chart_data": chart_data,
        "too_many_selected": len(request_ids) > 4,
    })

@login_required
def topics(request, pk):
    product = get_object_or_404(_products_for(request.user), pk=pk)
    insights = summarize_aspects(
        product.reviews.select_related("sentiment_result").order_by("-created_at"),
    )
    return render(request, "tracker/topics.html", {"product": product, "insights": insights})

@login_required
def sources(request):
    form = ReviewCsvImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            review_texts = _read_reviews_csv(form.cleaned_data["file"])
        except ValidationError as exc:
            form.add_error("file", exc)
        else:
            product = Product.objects.create(
                user=request.user,
                name=form.cleaned_data["name"],
                category=form.cleaned_data["category"] or "Uncategorized",
                url=form.cleaned_data["url"],
            )
            data_source = get_data_source("CSV imports", "csv")
            for index, text in enumerate(review_texts):
                external_id = hashlib.sha256(
                    f"{product.pk}:{index}:{text}".encode("utf-8"),
                ).hexdigest()
                save_analyzed_review(
                    product, text, "csv", data_source, external_id=external_id,
                )
            record_source_run(data_source, "success", len(review_texts))
            messages.success(request, f"Imported and analyzed {len(review_texts)} reviews for {product.name}.")
            return redirect("sources")

    products = _products_for(request.user).annotate(
        total_reviews=Count("reviews"),
        csv_reviews=Count("reviews", filter=Q(reviews__source="csv")),
        pasted_reviews=Count("reviews", filter=Q(reviews__source="pasted")),
        scraped_reviews=Count("reviews", filter=Q(reviews__source="scraped")),
    ).order_by("-created_at", "-pk")[:12]
    source_queryset = DataSource.objects.all()
    if not request.user.is_superuser:
        source_queryset = source_queryset.filter(
            reviews__product__user=request.user,
        ).distinct()
    return render(request, "tracker/sources.html", {
        "form": form,
        "products": products,
        "data_sources": source_queryset.order_by("-last_run_at", "source_name")[:12],
    })

@login_required
def reports(request):
    products = _products_for(request.user)
    form = ReportFilterForm(request.GET or None, products=products)
    reviews = Review.objects.none()
    report_filters = {"product": None, "start_date": None, "end_date": None}
    report_ready = not form.is_bound
    if form.is_bound and form.is_valid():
        report_ready = True
        report_filters = form.cleaned_data
        reviews = _report_reviews_for(request.user, report_filters)
    elif not form.is_bound:
        reviews = Review.objects.filter(product__in=products).select_related(
            "product", "sentiment_result",
        ).order_by("-created_at")

    summary = _sentiment_summary(reviews)
    summary["average"] = summary["average"] or 0
    summary["reputation_score"] = calculate_reputation(reviews)
    summary["flag_reason"] = anomaly_reason(
        summary["total"] or 0,
        summary["negative"] or 0,
        summary["reputation_score"],
    )
    return render(request, "tracker/reports.html", {
        "form": form,
        "summary": summary,
        "report_ready": report_ready,
        "report_filters": report_filters,
        "recent_reviews": reviews[:10] if summary["total"] else [],
        "saved_reports": GeneratedReport.objects.filter(user=request.user).select_related(
            "product",
        )[:10],
    })

@login_required
@require_POST
def save_report(request):
    products = _products_for(request.user)
    form = ReportFilterForm(request.POST, products=products)
    if not form.is_valid():
        messages.error(request, "Could not save report: " + "; ".join(
            error for errors in form.errors.values() for error in errors
        ))
        return redirect("reports")

    filters = form.cleaned_data
    reviews = _report_reviews_for(request.user, filters)
    summary = _sentiment_summary(reviews)
    score = calculate_reputation(reviews)
    reason = anomaly_reason(summary["total"] or 0, summary["negative"] or 0, score)
    GeneratedReport.objects.create(
        user=request.user,
        product=filters.get("product"),
        start_date=filters.get("start_date"),
        end_date=filters.get("end_date"),
        total_reviews=summary["total"] or 0,
        positive_count=summary["positive"] or 0,
        neutral_count=summary["neutral"] or 0,
        negative_count=summary["negative"] or 0,
        final_score=score,
        is_flagged=bool(reason),
        flag_reason=reason,
    )
    messages.success(request, "Report snapshot saved to your report history.")
    query = request.POST.copy()
    query.pop("csrfmiddlewaretoken", None)
    return redirect(f"{reverse('reports')}?{query.urlencode()}" if query else "reports")

@login_required
def export_report_csv(request):
    products = _products_for(request.user)
    form = ReportFilterForm(request.GET, products=products)
    if not form.is_valid():
        return HttpResponseBadRequest("Invalid report filters.")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    product = form.cleaned_data.get("product")
    filename = f"sentiment-tracker-{slugify(product.name) if product else 'all-products'}-report.csv"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow([
        "product", "review", "polarity", "confidence_pct", "sentiment", "source", "created_at",
    ])
    for review in _report_reviews_for(request.user, form.cleaned_data):
        writer.writerow([
            review.product.name, review.text, review.sentiment_result.polarity_score,
            review.sentiment_result.confidence_pct,
            review.label, review.source, review.created_at.isoformat(),
        ])
    return response

@login_required
def alerts(request):
    preference, _ = ReviewAlertPreference.objects.get_or_create(user=request.user)
    form = ReviewAlertPreferenceForm(request.POST or None, instance=preference)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your negative-sentiment alert threshold has been updated.")
        return redirect("alerts")

    products = _products_for(request.user).annotate(
        review_count=Count("reviews", filter=Q(reviews__sentiment_result__isnull=False)),
        negative_count=Count("reviews", filter=Q(
            reviews__label="Negative", reviews__sentiment_result__isnull=False,
        )),
    ).prefetch_related(Prefetch(
        "reviews",
        queryset=Review.objects.select_related("sentiment_result"),
    )).order_by("-created_at", "-pk")
    active_alerts = []
    reputation_alerts = []
    for product in products:
        product.reputation_score = calculate_reputation(product.reviews.all())
        if product.review_count >= MIN_ALERT_REVIEWS:
            product.negative_share = round(product.negative_count * 100 / product.review_count, 1)
            if product.negative_share >= preference.negative_threshold:
                active_alerts.append(product)
            if product.reputation_score is not None and product.reputation_score < 35:
                reputation_alerts.append(product)
    return render(request, "tracker/alerts.html", {
        "form": form,
        "active_alerts": active_alerts,
        "reputation_alerts": reputation_alerts,
        "alert_total": len(active_alerts) + len(reputation_alerts),
        "threshold": preference.negative_threshold,
        "minimum_reviews": MIN_ALERT_REVIEWS,
        "monitored_count": products.count(),
    })

@login_required
def help_center(request):
    form = SupportRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        support_request = form.save(commit=False)
        support_request.user = request.user
        support_request.save()
        messages.success(
            request,
            "Your request has been submitted. A project administrator can review it in the admin panel.",
        )
        return redirect("help")
    requests = SupportRequest.objects.filter(user=request.user)[:10]
    return render(request, "tracker/help.html", {"form": form, "support_requests": requests})

@login_required
def account(request):
    profile_form = AccountProfileForm(instance=request.user, prefix="profile")
    password_form = PasswordChangeForm(user=request.user, prefix="password")
    if request.method == "POST":
        if request.POST.get("form_type") == "profile":
            profile_form = AccountProfileForm(
                request.POST, instance=request.user, prefix="profile",
            )
            if profile_form.is_valid():
                profile_form.save()
                messages.success(request, "Your account details have been updated.")
                return redirect("account")
        elif request.POST.get("form_type") == "password":
            password_form = PasswordChangeForm(
                user=request.user, data=request.POST, prefix="password",
            )
            if password_form.is_valid():
                updated_user = password_form.save()
                update_session_auth_hash(request, updated_user)
                messages.success(request, "Your password has been changed.")
                return redirect("account")
    return render(request, "tracker/account.html", {
        "profile_form": profile_form,
        "password_form": password_form,
    })

@login_required
def admin_dashboard(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    review_summary = SentimentResult.objects.aggregate(
        total=Count("review_id"),
        positive=Count("pk", filter=Q(review__label="Positive")),
        neutral=Count("pk", filter=Q(review__label="Neutral")),
        negative=Count("pk", filter=Q(review__label="Negative")),
        average=Avg("polarity_score"),
    )
    review_summary["average"] = round(float(review_summary["average"] or 0), 3)
    recent_products = Product.objects.select_related("user").annotate(
        review_count=Count("reviews", filter=Q(reviews__sentiment_result__isnull=False)),
    ).order_by("-created_at", "-pk")[:6]
    metrics = training_metrics()
    return render(request, "tracker/admin_dashboard.html", {
        "user_total": get_user_model().objects.count(),
        "product_total": Product.objects.count(),
        "support_total": SupportRequest.objects.count(),
        "open_support_total": SupportRequest.objects.filter(status="open").count(),
        "data_source_total": DataSource.objects.count(),
        "active_source_total": DataSource.objects.filter(is_active=True).count(),
        "flagged_report_total": GeneratedReport.objects.filter(is_flagged=True).count(),
        "review_summary": review_summary,
        "recent_products": recent_products,
        "recent_sources": DataSource.objects.order_by("-last_run_at", "source_name")[:6],
        "recent_flagged_reports": GeneratedReport.objects.filter(
            is_flagged=True,
        ).select_related("product", "user")[:6],
        "recent_users": get_user_model().objects.annotate(
            product_count=Count("products", distinct=True),
            review_count=Count("products__reviews", distinct=True),
        ).order_by("-date_joined", "-pk")[:8],
        "recent_support_requests": SupportRequest.objects.select_related("user")[:8],
        "support_status_choices": SupportRequest.STATUSES,
        "training_metrics": metrics,
    })

@login_required
@require_POST
def run_daily_collection(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    call_command("collect_daily_reviews")
    messages.success(request, "Daily collection completed. Existing demo records were not duplicated.")
    return redirect("admin_dashboard")

@login_required
@require_POST
def retrain_sentiment_model(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    metrics = retrain_model()
    messages.success(
        request,
        f"Demo classifier retrained: accuracy {metrics['accuracy']:.0%}, "
        f"macro F1 {metrics['macro_f1']:.3f}. Synthetic-data metrics are illustrative only.",
    )
    return redirect("admin_dashboard")

@login_required
@require_POST
def update_support_status(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied
    status = request.POST.get("status", "")
    if status not in dict(SupportRequest.STATUSES):
        messages.error(request, "Choose a valid support-request status.")
        return redirect("admin_dashboard")
    ticket = get_object_or_404(SupportRequest, pk=pk)
    ticket.status = status
    ticket.save(update_fields=["status", "updated_at"])
    messages.success(request, f"Updated support request “{ticket.subject}”.")
    return redirect("admin_dashboard")

@login_required
def dashboard(request, pk):
    product = get_object_or_404(_products_for(request.user), pk=pk)
    data = DashboardGenerator(product).summary()
    reviews = product.reviews.select_related("sentiment_result", "data_source").order_by("-created_at")[:12]
    return render(request, "tracker/dashboard.html", {"product": product, "data": data, "reviews": reviews})

@login_required
def export_csv(request, pk):
    product = get_object_or_404(_products_for(request.user), pk=pk)
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="{product.name}_reviews.csv"'
    w = csv.writer(resp)
    w.writerow(["review", "polarity", "confidence_pct", "sentiment", "source", "source_name"])
    for r in product.reviews.all():
        source_name = r.data_source.source_name if r.data_source_id else ""
        w.writerow([
            r.text, r.sentiment_result.polarity_score, r.sentiment_result.confidence_pct,
            r.label, r.source, source_name,
        ])
    return resp

@login_required
@require_POST
def delete_product(request, pk):
    get_object_or_404(_products_for(request.user), pk=pk).delete()
    return redirect("search")
