from datetime import timedelta
from io import StringIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from .models import (
    DataSource, GeneratedReport, Product, Review, ReviewAlertPreference,
    SentimentResult, SupportRequest,
)
from .services.aspects import summarize_aspects
from .services.dashboard import DashboardGenerator
from .services.preprocess import clean_text
from .services.reputation import calculate_reputation
from .services.sentiment import NLPProcessor


def create_review(product, text, label, polarity, confidence=87.5, **kwargs):
    review = Review.objects.create(
        product=product,
        text=text,
        label=label,
        source=kwargs.get("source", "scraped"),
    )
    SentimentResult.objects.create(
        review=review,
        polarity_score=polarity,
        confidence_pct=confidence,
        model_version=kwargs.get("model_version", "tfidf-logistic-demo-v1"),
    )
    return review


class UnitTests(TestCase):
    def test_cleaning_removes_noise(self):
        out = clean_text("Great 😀 product!!! visit http://x.com NOW")
        self.assertNotIn("http", out); self.assertNotIn("😀", out)
    def test_sentiment_labels(self):
        n = NLPProcessor()
        self.assertEqual(n.analyze("This is excellent, I love it")[2], "Positive")
        self.assertEqual(n.analyze("Terrible, awful and broken")[2], "Negative")
        _, polarity, label, confidence = n.analyze("The headphones are excellent and comfortable.")
        self.assertEqual(label, "Positive")
        self.assertGreater(polarity, 0)
        self.assertGreater(confidence, 0)
        self.assertLessEqual(confidence, 100)

    def test_preprocessing_preserves_negations_and_stems_words(self):
        cleaned = clean_text("This is NOT working; the batteries are dying!")

        self.assertIn("not", cleaned.split())
        self.assertIn("batteri", cleaned.split())
        self.assertIn("work", cleaned.split())

    def test_demo_classifier_reports_cross_validation_metrics_and_discloses_synthetic_data(self):
        from .services.sentiment import training_metrics

        metrics = training_metrics()

        self.assertEqual(metrics["folds"], 5)
        self.assertGreater(metrics["dataset_size"], metrics["folds"])
        self.assertGreaterEqual(metrics["accuracy"], 0)
        self.assertLessEqual(metrics["accuracy"], 1)
        self.assertIn("Synthetic illustrative data", metrics["dataset_notice"])

class IntegrationTests(TestCase):  # form -> NLP -> DB -> dashboard
    def test_paste_flow(self):
        User.objects.create_user("u", "u@x.com", "pass12345!")
        self.client.login(username="u", password="pass12345!")
        r = self.client.post(reverse("search"), {"name": "Phone", "pasted": "Love it\nAwful phone", "max_reviews": 10})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(r["Location"]).status_code, 200)
    def test_login_required(self):
        self.assertEqual(self.client.get(reverse("search")).status_code, 302)
        self.assertEqual(self.client.get(reverse("product_search")).status_code, 302)

class DashboardTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("dashboard-user", password="pass12345!")
        self.product = Product.objects.create(user=self.user, name="Test headphones")
        self.client.force_login(self.user)

    def test_summary_includes_sentiment_breakdown_and_recent_trend(self):
        create_review(self.product, "Great sound", "Positive", 0.8)
        create_review(self.product, "Poor battery", "Negative", -0.7)

        summary = DashboardGenerator(self.product).summary()

        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["breakdown"], [
            {"label": "Positive", "count": 1},
            {"label": "Neutral", "count": 0},
            {"label": "Negative", "count": 1},
        ])
        self.assertEqual(summary["positive_rate"], 50)
        self.assertEqual(sum(summary["timeline"]["positive"]), 1)

    def test_empty_product_has_zeroed_chart_data(self):
        summary = DashboardGenerator(self.product).summary()

        self.assertEqual(summary["total"], 0)
        self.assertEqual(summary["counts"], [0, 0, 0])
        self.assertEqual(summary["positive_rate"], 0)
        self.assertEqual(summary["bins"], [0, 0, 0, 0, 0])

    def test_navigation_uses_separate_product_and_review_pages(self):
        response = self.client.get(reverse("search"))

        self.assertContains(response, "Overview")
        self.assertContains(response, ">Search</a>")
        self.assertContains(response, "Products")
        self.assertContains(response, "Reviews")
        self.assertNotContains(response, ">Dashboard</a>")

    def test_product_directory_search_is_limited_to_the_current_user(self):
        other_user = User.objects.create_user("other-user", password="pass12345!")
        Product.objects.create(user=other_user, name="Private camera")

        response = self.client.get(reverse("products"), {"q": "Test"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Test headphones")
        self.assertNotContains(response, "Private camera")

    def test_product_search_finds_saved_products_by_name_or_category_only_for_owner(self):
        matching_product = Product.objects.create(
            user=self.user, name="Travel speaker", category="Audio",
        )
        other_user = User.objects.create_user("search-other", password="pass12345!")
        Product.objects.create(user=other_user, name="Private camera", category="Audio")

        by_name = self.client.get(reverse("product_search"), {"q": "speaker"})
        by_category = self.client.get(reverse("product_search"), {"q": "audio"})

        self.assertEqual(by_name.status_code, 200)
        self.assertEqual(by_name.context["product_total"], 1)
        self.assertContains(by_name, matching_product.name)
        self.assertNotContains(by_name, "Private camera")
        self.assertContains(by_category, matching_product.name)
        self.assertNotContains(by_category, "Private camera")

    def test_reviews_page_filters_by_sentiment_and_product_and_paginates(self):
        for index in range(21):
            create_review(self.product, f"Neutral review {index}", "Neutral", 0)
        create_review(self.product, "Poor battery", "Negative", -0.7)

        filtered = self.client.get(reverse("reviews"), {
            "sentiment": "Negative", "product": self.product.pk,
        })
        second_page = self.client.get(reverse("reviews"), {"page": 2})

        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(filtered.context["review_total"], 1)
        self.assertContains(filtered, "Poor battery")
        self.assertEqual(second_page.context["page_obj"].number, 2)
        self.assertEqual(len(second_page.context["page_obj"]), 2)

    def test_reputation_score_weights_recent_reviews_more_than_old_reviews(self):
        old_review = create_review(self.product, "Old negative", "Negative", -1)
        create_review(self.product, "Recent positive", "Positive", 1)
        Review.objects.filter(pk=old_review.pk).update(
            created_at=timezone.now() - timedelta(days=90),
        )

        score = calculate_reputation(
            self.product.reviews.select_related("sentiment_result"),
        )

        self.assertAlmostEqual(score, 66.67, places=2)

class ProjectScopeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("scope-user", password="pass12345!")
        self.product = Product.objects.create(user=self.user, name="Scope headphones")
        self.client.force_login(self.user)

    def test_compare_does_not_expose_another_users_products(self):
        other_user = User.objects.create_user("scope-other", password="pass12345!")
        private_product = Product.objects.create(user=other_user, name="Private speaker")

        response = self.client.get(reverse("compare"), {"products": private_product.pk})

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Private speaker")
        self.assertContains(response, "Scope headphones")

    def test_topic_summary_groups_aspects_and_sentiment(self):
        create_review(
            self.product, "The battery lasts a long time.", "Positive", 0.8,
        )
        create_review(
            self.product, "Battery life is disappointing.", "Negative", -0.7,
        )

        summary = summarize_aspects(self.product.reviews.all())

        self.assertEqual(summary["classified_count"], 2)
        self.assertEqual(summary["aspects"][0]["name"], "Battery & charging")
        self.assertEqual(summary["aspects"][0]["positive"], 1)
        self.assertEqual(summary["aspects"][0]["negative"], 1)

    def test_csv_import_analyzes_reviews_and_records_source(self):
        uploaded_file = SimpleUploadedFile(
            "customer-reviews.csv",
            b"review\nGreat product and fast delivery\nPoor battery life\n",
            content_type="text/csv",
        )

        response = self.client.post(reverse("sources"), {
            "name": "Imported earbuds", "url": "", "file": uploaded_file,
        })

        self.assertRedirects(response, reverse("sources"))
        imported = Product.objects.get(name="Imported earbuds", user=self.user)
        self.assertEqual(imported.reviews.count(), 2)
        self.assertEqual(set(imported.reviews.values_list("source", flat=True)), {"csv"})

    def test_invalid_csv_header_does_not_create_product(self):
        uploaded_file = SimpleUploadedFile(
            "bad.csv", b"customer,comment\nuser,not a review\n", content_type="text/csv",
        )

        response = self.client.post(reverse("sources"), {
            "name": "Should not exist", "url": "", "file": uploaded_file,
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Product.objects.filter(name="Should not exist").exists())
        self.assertContains(response, "Add a column named")

    def test_report_filters_and_csv_export_respect_product_ownership(self):
        create_review(self.product, "Own review", "Positive", 0.7)
        other_user = User.objects.create_user("report-other", password="pass12345!")
        private_product = Product.objects.create(user=other_user, name="Private item")
        create_review(private_product, "Private review", "Negative", -0.8)

        response = self.client.get(reverse("reports"), {"product": self.product.pk})
        exported = self.client.get(reverse("report_export"), {"product": self.product.pk})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["summary"]["total"], 1)
        self.assertContains(exported, "Own review")
        self.assertNotContains(exported, "Private review")

    def test_alert_threshold_is_saved_and_used_to_find_products(self):
        for index in range(2):
            create_review(self.product, f"Negative feedback {index}", "Negative", -0.6)
        for index in range(3):
            create_review(self.product, f"Positive feedback {index}", "Positive", 0.5)

        self.assertContains(self.client.get(reverse("alerts")), "40.0%")
        response = self.client.post(reverse("alerts"), {"negative_threshold": 50})

        self.assertRedirects(response, reverse("alerts"))
        self.assertEqual(ReviewAlertPreference.objects.get(user=self.user).negative_threshold, 50)
        self.assertNotContains(self.client.get(reverse("alerts")), "40.0%")

    def test_help_request_is_saved_and_only_shown_to_its_owner(self):
        response = self.client.post(reverse("help"), {
            "category": "complaint",
            "subject": "CSV import problem",
            "message": "My valid CSV file did not import.",
        })

        self.assertRedirects(response, reverse("help"))
        ticket = SupportRequest.objects.get(user=self.user)
        self.assertEqual(ticket.status, "open")
        self.assertEqual(ticket.category, "complaint")
        self.assertContains(self.client.get(reverse("help")), "CSV import problem")

        other_user = User.objects.create_user("support-other", password="pass12345!")
        self.client.force_login(other_user)
        self.assertNotContains(self.client.get(reverse("help")), "CSV import problem")

    def test_site_name_and_theme_switch_are_in_shared_navigation(self):
        response = self.client.get(reverse("help"))

        self.assertContains(response, "SENTIMENT ANALYSIS &amp; PRODUCT REPUTATION TRACKER")
        self.assertContains(response, "data-theme-toggle")
        self.assertContains(response, "Help")

    def test_admin_dashboard_is_superuser_only_and_shows_management_overview(self):
        create_review(self.product, "Good sound", "Positive", 0.7)
        SupportRequest.objects.create(
            user=self.user, category="bug", subject="Import issue", message="CSV import failed.",
        )

        forbidden_response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(forbidden_response.status_code, 403)

        self.client.logout()
        self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 302)

        staff_user = User.objects.create_user(
            "staff-not-admin", password="staff-password-123", is_staff=True,
        )
        self.client.force_login(staff_user)
        self.assertEqual(self.client.get(reverse("admin_dashboard")).status_code, 403)

        staff_user = User.objects.create_superuser(
            "site-admin", "admin@example.com", "admin-password-123",
        )
        self.client.force_login(staff_user)
        admin_response = self.client.get(reverse("admin_dashboard"))

        self.assertEqual(admin_response.status_code, 200)
        self.assertEqual(admin_response.context["user_total"], 3)
        self.assertEqual(admin_response.context["product_total"], 1)
        self.assertEqual(admin_response.context["review_summary"]["total"], 1)
        self.assertEqual(admin_response.context["open_support_total"], 1)
        self.assertEqual(admin_response.context["recent_users"][0].username, "site-admin")
        self.assertContains(admin_response, "Import issue")
        self.assertContains(admin_response, "USER DASHBOARD")
        self.assertContains(admin_response, "Recent accounts")
        self.assertContains(admin_response, "Manage users")
        self.assertContains(admin_response, "Open support inbox")

    def test_admin_can_update_support_status_but_other_users_cannot(self):
        ticket = SupportRequest.objects.create(
            user=self.user, category="bug", subject="Review import issue",
            message="Import failed.",
        )
        self.assertEqual(
            self.client.post(reverse("admin_support_status", args=[ticket.pk]), {"status": "resolved"}).status_code,
            403,
        )

        admin_user = User.objects.create_superuser(
            "support-admin", "support-admin@example.com", "admin-password-123",
        )
        self.client.force_login(admin_user)
        response = self.client.post(
            reverse("admin_support_status", args=[ticket.pk]), {"status": "resolved"},
        )

        self.assertRedirects(response, reverse("admin_dashboard"))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, "resolved")

        response = self.client.post(
            reverse("admin_support_status", args=[ticket.pk]), {"status": "not-a-status"},
        )
        self.assertRedirects(response, reverse("admin_dashboard"))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, "resolved")

    def test_demo_daily_collection_is_idempotent_and_records_source_health(self):
        User.objects.create_superuser(
            "collection-admin", "collection-admin@example.com", "admin-password-123",
        )

        call_command("collect_daily_reviews", stdout=StringIO())
        first_count = Review.objects.filter(source="demo").count()
        source = DataSource.objects.get(source_name="Synthetic demo review feed")
        self.assertEqual(first_count, 24)
        self.assertEqual(source.last_status, "success")
        self.assertEqual(source.last_review_count, 24)

        call_command("collect_daily_reviews", stdout=StringIO())

        self.assertEqual(Review.objects.filter(source="demo").count(), first_count)
        source.refresh_from_db()
        self.assertEqual(source.last_review_count, 0)

    def test_saved_report_snapshot_persists_reputation_and_counts(self):
        create_review(self.product, "Clear useful sound", "Positive", 0.8)
        create_review(self.product, "Poor battery life", "Negative", -0.7)

        response = self.client.post(reverse("report_save"), {
            "product": self.product.pk,
        })

        report = GeneratedReport.objects.get(user=self.user, product=self.product)
        self.assertRedirects(response, f"{reverse('reports')}?product={self.product.pk}")
        self.assertEqual(report.total_reviews, 2)
        self.assertEqual(report.positive_count, 1)
        self.assertEqual(report.negative_count, 1)
        self.assertIsNotNone(report.final_score)
        self.assertContains(self.client.get(reverse("reports")), "Report history")

    def test_jwt_api_returns_only_the_authenticated_users_products(self):
        create_review(self.product, "Great sound", "Positive", 0.8)
        other_user = User.objects.create_user("api-other", password="pass12345!")
        private_product = Product.objects.create(user=other_user, name="Private API product")

        api_client = APIClient()
        token_response = api_client.post(reverse("api_token"), {
            "username": self.user.username,
            "password": "pass12345!",
        })
        self.assertEqual(token_response.status_code, 200)
        self.assertIn("access", token_response.data)
        api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token_response.data['access']}")
        response = api_client.get(reverse("api_products"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual([item["id"] for item in response.data], [self.product.pk])
        self.assertEqual(response.data[0]["reputation_score"], 90.0)
        private_response = api_client.get(reverse("api_product_reviews", args=[private_product.pk]))
        self.assertEqual(private_response.status_code, 404)

    def test_admin_navigation_link_is_only_shown_to_staff(self):
        self.assertNotContains(self.client.get(reverse("search")), ">Admin</a>")
        self.assertContains(self.client.get(reverse("search")), ">Account</a>")

        staff_user = User.objects.create_user(
            "nav-staff", password="staff-password-123", is_staff=True,
        )
        self.client.force_login(staff_user)
        self.assertNotContains(self.client.get(reverse("search")), ">Admin</a>")

        staff_user = User.objects.create_superuser(
            "nav-admin", "nav-admin@example.com", "admin-password-123",
        )
        self.client.force_login(staff_user)
        self.assertContains(self.client.get(reverse("search")), ">Admin</a>")

    def test_account_profile_update_only_changes_signed_in_user(self):
        response = self.client.post(reverse("account"), {
            "form_type": "profile",
            "profile-username": "updated-scope-user",
            "profile-first_name": "Deepti",
            "profile-last_name": "Student",
            "profile-email": "updated@example.com",
        })

        self.assertRedirects(response, reverse("account"))
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "updated-scope-user")
        self.assertEqual(self.user.first_name, "Deepti")
        self.assertEqual(self.user.email, "updated@example.com")
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_account_password_change_requires_current_password_and_keeps_session(self):
        response = self.client.post(reverse("account"), {
            "form_type": "password",
            "password-old_password": "wrong-password",
            "password-new_password1": "A-New-Secure-Password-123!",
            "password-new_password2": "A-New-Secure-Password-123!",
        })
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("pass12345!"))

        response = self.client.post(reverse("account"), {
            "form_type": "password",
            "password-old_password": "pass12345!",
            "password-new_password1": "A-New-Secure-Password-123!",
            "password-new_password2": "A-New-Secure-Password-123!",
        })

        self.assertRedirects(response, reverse("account"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("A-New-Secure-Password-123!"))
        self.assertEqual(self.client.get(reverse("account")).status_code, 200)
