# SENTIMENT ANALYSIS & PRODUCT REPUTATION TRACKER

A Django project for collecting product reviews, classifying sentiment, and tracking a recency-weighted reputation score. It includes a user dashboard, product and review pages, comparison, topic summaries, reports, support requests, administrator tools, and a JWT-protected API.

## Review data and project scope

Users can analyze reviews by pasting text, importing a UTF-8 CSV with a `review` or `text` column, or submitting a public review-page URL supported by the configured selectors in `tracker/services/scraper.py`. Website layouts vary, so URL scraping is best-effort; respect site terms and robots.txt. This project does not verify purchases or connect to a retailer account.

The bundled `demo_source_feed.csv` contains synthetic sample reviews. Running the daily collection command processes that feed only; it does not fetch live customer reviews. These examples are for demonstrating the workflow, not representing real customers.

## Analysis workflow

1. A user adds a product and submits review text from a supported input source.
2. Preprocessing normalizes English text, removes noise and stop words, preserves negations, and applies lemmatization/stemming when the NLTK data is installed.
3. A TF-IDF + Logistic Regression classifier predicts Positive, Neutral, or Negative using the bundled synthetic labeled training set. The stored polarity is `P(Positive) - P(Negative)`; confidence is the highest predicted class probability.
4. Raw review, cleaned text, source, sentiment label, and the separate `SentimentResult` are persisted.
5. Product pages display sentiment trends and topic summaries. Reputation is the weighted mean polarity mapped to 0–100: `50 + 50 × weighted_mean_polarity`, clamped to that range. Review weights decay with a documented 90-day half-life, so recent feedback contributes more.

The classifier's cross-validation metrics are calculated on the small synthetic dataset. They are illustrative only and are not evidence of real-world accuracy. Use a larger, representative, human-labeled dataset before relying on model results for real decisions.

## Data model

The synopsis entities are represented by Django's built-in `User` and the `Product`, `Review`, `DataSource`, `SentimentResult`, and `GeneratedReport` models in `tracker/models.py`. Review alert preferences and support requests remain as application features. Migrations preserve existing products, reviews, and legacy polarity values.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
python -c "import nltk; nltk.download('stopwords'); nltk.download('wordnet')"
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open `http://127.0.0.1:8000/`. Run the project tests with `python manage.py test`.

SQLite is used by default. To use MySQL instead, install and start a MySQL server, create a database and user, then set:

```bash
export DB_ENGINE=mysql
export DB_NAME=sentiment_db
export DB_USER=your_database_user
export DB_PASSWORD=your_database_password
export DB_HOST=localhost
python manage.py migrate
```

Do not use the development `SECRET_KEY` or `DEBUG=1` setting for a public deployment. Configure a unique secret key, `DEBUG=0`, and suitable `ALLOWED_HOSTS` before deployment.

## Daily demo collection

Run the sample feed once manually:

```bash
python manage.py collect_daily_reviews
```

It is safe to rerun: the source/external ID pair prevents duplicate entries. To schedule it daily on Ubuntu, add a cron entry after replacing the example paths:

```cron
0 2 * * * /path/to/project/.venv/bin/python /path/to/project/manage.py collect_daily_reviews >> /path/to/project/collection.log 2>&1
```

This demonstrates scheduled collection and source-health tracking. Configure a permitted, real source adapter and appropriate review-source policy before collecting live data.

## Web and API access

- Django session authentication protects the website; only superusers can access `/manage/` and Django's `/admin/`.
- The **Search** page (`/product-search/`) finds products already saved to the signed-in user's account by name or category. It is not an external retailer catalog search.
- JWT API: `POST /api/token/` with `username` and `password`, then use `Authorization: Bearer <access-token>`.
- Authenticated API routes: `GET /api/products/` and `GET /api/products/<id>/reviews/`. Products are scoped to the signed-in user; staff API accounts can view all products.
- The bundled setup guide is [UBUNTU_SETUP.md](UBUNTU_SETUP.md).
