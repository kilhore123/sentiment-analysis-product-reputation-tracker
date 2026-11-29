"""TF-IDF and Logistic Regression classifier trained on an illustrative demo dataset."""
import csv
from functools import lru_cache
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import Pipeline

from .preprocess import clean_text

MODEL_VERSION = "tfidf-logistic-demo-v1"
TRAINING_DATA = Path(__file__).resolve().parents[1] / "data" / "demo_training_reviews.csv"
LABELS = ("Negative", "Neutral", "Positive")
RANDOM_STATE = 42
CV_FOLDS = 5


def _read_training_data():
    with TRAINING_DATA.open(encoding="utf-8", newline="") as dataset:
        rows = list(csv.DictReader(dataset))
    texts = [clean_text(row["review"]) for row in rows]
    labels = [row["label"].strip().title() for row in rows]
    if not texts or any(not text for text in texts):
        raise ValueError(f"Training data at {TRAINING_DATA} contains an empty review.")
    if set(labels) != set(LABELS):
        raise ValueError(f"Training data must contain exactly these labels: {', '.join(LABELS)}.")
    return texts, labels


def _make_pipeline():
    return Pipeline([
        ("tfidf", TfidfVectorizer(
            lowercase=False,
            ngram_range=(1, 2),
            sublinear_tf=True,
            token_pattern=r"(?u)\b\w+\b",
        )),
        ("classifier", LogisticRegression(
            max_iter=1000,
            class_weight="balanced",
            random_state=RANDOM_STATE,
        )),
    ])


@lru_cache(maxsize=1)
def _trained_model():
    texts, labels = _read_training_data()
    validation_model = _make_pipeline()
    validation_predictions = cross_val_predict(
        validation_model,
        texts,
        labels,
        cv=StratifiedKFold(
            n_splits=CV_FOLDS,
            shuffle=True,
            random_state=RANDOM_STATE,
        ),
    )
    metrics = {
        "accuracy": round(float(accuracy_score(labels, validation_predictions)), 3),
        "macro_f1": round(float(f1_score(labels, validation_predictions, average="macro", zero_division=0)), 3),
        "folds": CV_FOLDS,
        "dataset_size": len(texts),
        "classification_report": classification_report(
            labels,
            validation_predictions,
            labels=LABELS,
            zero_division=0,
            output_dict=True,
        ),
        "dataset_notice": (
            "Synthetic illustrative data; evaluated using five-fold stratified cross-validation. "
            "metrics are not evidence of real-world accuracy."
        ),
    }
    model = _make_pipeline()
    model.fit(texts, labels)
    return model, metrics


def training_metrics():
    return _trained_model()[1].copy()


def retrain_model():
    _trained_model.cache_clear()
    return training_metrics()


class NLPProcessor:
    def analyze(self, raw_text: str):
        cleaned = clean_text(raw_text)
        model, _ = _trained_model()
        text_for_model = cleaned or "emptyreview"
        predicted_label = str(model.predict([text_for_model])[0])
        probabilities = model.predict_proba([text_for_model])[0]
        class_probabilities = dict(zip(model.classes_, probabilities))
        polarity = class_probabilities.get("Positive", 0.0) - class_probabilities.get("Negative", 0.0)
        confidence = max(probabilities) * 100
        return cleaned, round(float(polarity), 3), predicted_label, round(float(confidence), 2)
