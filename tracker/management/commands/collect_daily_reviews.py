import csv
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from tracker.models import Product
from tracker.services.ingestion import get_data_source, record_source_run, save_analyzed_review

DEMO_FEED = Path(__file__).resolve().parents[2] / "data" / "demo_source_feed.csv"


class Command(BaseCommand):
    help = "Collect new entries from the bundled synthetic review feed."

    def handle(self, *args, **options):
        source = get_data_source("Synthetic demo review feed", "demo")
        if not source.is_active:
            self.stdout.write(self.style.WARNING("Synthetic demo review feed is disabled."))
            return

        user_model = get_user_model()
        owner = user_model.objects.filter(is_superuser=True).order_by("date_joined").first()
        owner = owner or user_model.objects.order_by("date_joined").first()
        if owner is None:
            raise CommandError("Create an account before collecting the demo feed.")

        try:
            with DEMO_FEED.open(encoding="utf-8", newline="") as feed:
                entries = list(csv.DictReader(feed))
        except OSError as exc:
            record_source_run(source, "error", error=str(exc))
            raise CommandError(f"Could not read the demo feed at {DEMO_FEED}.") from exc

        created_count = 0
        for entry in entries:
            product, _ = Product.objects.get_or_create(
                user=owner,
                name=entry["product_name"],
                defaults={
                    "category": entry["category"],
                    "url": entry["base_url"],
                },
            )
            _, created = save_analyzed_review(
                product=product,
                text=entry["review"],
                source="demo",
                data_source=source,
                external_id=entry["external_id"],
            )
            created_count += int(created)

        record_source_run(source, "success", created_count)
        self.stdout.write(self.style.SUCCESS(
            f"Processed {len(entries)} sample rows; added {created_count} new demo reviews. "
            "The feed is synthetic, not live customer data."
        ))
