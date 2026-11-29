"""Normalize English review text while preserving polarity-changing negations."""
import re

from nltk.corpus import stopwords
from nltk.stem import SnowballStemmer, WordNetLemmatizer

FALLBACK_STOPWORDS = set("""a an the and or but if is are was were be been am i me my we our you your he she it its they them
their this that these those of in on at to for with from by as so than too very can will just do does did have has had not no""".split())
NEGATIONS = {"not", "no", "nor", "never"}
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
TOKEN_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")

try:
    STOP = set(stopwords.words("english")) - NEGATIONS
except LookupError:
    STOP = FALLBACK_STOPWORDS - NEGATIONS

STEMMER = SnowballStemmer("english")
LEMMATIZER = WordNetLemmatizer()
try:
    LEMMATIZER.lemmatize("reviews", "n")
except LookupError:
    LEMMATIZER = None


def clean_text(text: str) -> str:
    text = URL_RE.sub(" ", text.lower())
    tokens = TOKEN_RE.findall(text)
    normalized = []
    for token in tokens:
        if token in STOP:
            continue
        if LEMMATIZER:
            token = LEMMATIZER.lemmatize(token, "v")
            token = LEMMATIZER.lemmatize(token, "n")
        normalized.append(STEMMER.stem(token))
    return " ".join(normalized)
