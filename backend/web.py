"""
Free live information for Chloro: news headlines, weather and Wikipedia facts.
No accounts or API keys. Fetched only when a question needs it.
"""

import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

# Short, so a slow connection never holds up a spoken reply for long
TIMEOUT_SECONDS = 6
# Wikipedia asks every client to name itself
USER_AGENT = "Chloro/1.0 (personal voice assistant)"

WEATHER_RE = re.compile(r"\b(?:weather|temperature|forecast|rain|raining|umbrella)\b")
PLACE_RE   = re.compile(r"\b(?:in|for|at)\s+([a-z][a-z .'-]*?)\s*(?:today|tomorrow|now|right now|this week)?[?.!]*$")
NOT_PLACES = {"today", "tomorrow", "tonight", "now", "right now", "this week", "the weekend", "home"}
NEWS_RE    = re.compile(r"\b(?:news|headlines?|current events|happening)\b")
TOPIC_RE   = re.compile(r"\b(?:news|headlines?|happening)\s+(?:about|on|with|in)\s+(.+?)[?.!]*$")
LOOKUP_RE  = re.compile(r"\b(?:who is|who's|who are|current|currently|latest|newest|recent|still|look up|search for|google)\b")
# Questions about Chloro, Sir, or the clock aren't encyclopedia questions
SKIP_LOOKUP_RE = re.compile(r"\b(?:i|me|my|you|your|yourself|chloro|time|date)\b")

STOP_WORDS = {"who", "what", "is", "are", "was", "the", "a", "an", "of", "in", "on", "to", "and", "s",
              "does", "do", "now", "today", "tell", "me", "about", "look", "up", "search", "for", "google"}
# "current" helps pick the right sentence but sends the search to the wrong article, so search on the topic only
SEARCH_NOISE = STOP_WORDS | {"which", "were", "current", "currently", "latest", "newest", "recent", "right", "still"}

# Open-Meteo reports conditions as WMO weather codes
WEATHER_CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light rain showers", 81: "rain showers", 82: "violent rain showers", 85: "snow showers", 86: "snow showers",
    95: "thunderstorms", 96: "thunderstorms with hail", 99: "thunderstorms with hail",
}


def _get(url: str, params: dict) -> bytes:
    request = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        return response.read()


def headlines(topic: str | None = None, count: int = 5) -> list[str]:
    """Top Google News headlines for CHLORO_COUNTRY, or the latest on `topic`."""
    country = os.getenv("CHLORO_COUNTRY", "US").upper()
    params = {"hl": f"en-{country}", "gl": country, "ceid": f"{country}:en"}
    url = "https://news.google.com/rss"
    if topic:
        # Without "when:", weeks-old posts come first
        url, params["q"] = f"{url}/search", f"{topic} when:7d"
    # Titles end in " - Outlet"; drop it so Chloro doesn't read out every outlet name
    titles = [item.findtext("title", "").rsplit(" - ", 1)[0] for item in ET.fromstring(_get(url, params)).iter("item")]
    # Hashtag-laden social posts and empty titles read badly aloud
    return [_shorten(title) for title in titles if title and "#" not in title][:count]


def _shorten(title: str, limit: int = 120) -> str:
    """Cuts long bulletin-style titles at a word, so one headline can't take a minute to read."""
    return title if len(title) <= limit else title[:limit].rsplit(" ", 1)[0]


def news_answer(question: str) -> str | None:
    """Reads the headlines out for news questions. Done without the model, which garbled them into false summaries."""
    q = question.lower()
    if not NEWS_RE.search(q):
        return None
    topic = TOPIC_RE.search(q)
    try:
        found = headlines(topic.group(1) if topic else None)
    except (OSError, ValueError, ET.ParseError):
        return "I couldn't reach the news right now, Sir."
    if not found:
        return "I couldn't find any headlines on that, Sir."
    intro = f"Here are the latest headlines on {topic.group(1)}, Sir." if topic else "Here are the top headlines, Sir."
    return " ".join([intro, *(f"{title.rstrip('.')}." for title in found)])


def weather(place: str) -> str:
    found = json.loads(_get("https://geocoding-api.open-meteo.com/v1/search", {"name": place, "count": 1})).get("results")
    if not found:
        return f"No place called {place} was found."
    spot = found[0]
    data = json.loads(_get("https://api.open-meteo.com/v1/forecast", {
        "latitude": spot["latitude"], "longitude": spot["longitude"], "timezone": "auto", "forecast_days": 2,
        "current": "temperature_2m,weather_code,wind_speed_10m",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
    }))
    now, days = data["current"], data["daily"]

    def day(i):
        return (f"{WEATHER_CODES.get(days['weather_code'][i], 'mixed conditions')}, high {days['temperature_2m_max'][i]:.0f}, "
                f"low {days['temperature_2m_min'][i]:.0f} degrees Celsius, {days['precipitation_probability_max'][i]}% chance of rain")

    return (f"Weather in {spot['name']}, {spot.get('country', '')}. "
            f"Now: {WEATHER_CODES.get(now['weather_code'], 'mixed conditions')}, {now['temperature_2m']:.0f} degrees Celsius, "
            f"wind {now['wind_speed_10m']:.0f} km/h. Today: {day(0)}. Tomorrow: {day(1)}.")


def wikipedia(question: str) -> str | None:
    """The most relevant few sentences of the best-matching Wikipedia article's intro."""
    topic = " ".join(w for w in re.findall(r"[a-z0-9]+", question.lower()) if w not in SEARCH_NOISE)
    if not topic:
        return None
    data = json.loads(_get("https://en.wikipedia.org/w/api.php", {
        "action": "query", "generator": "search", "gsrsearch": topic, "gsrlimit": 1,
        "prop": "extracts", "exintro": 1, "explaintext": 1, "format": "json",
    }))
    pages = data.get("query", {}).get("pages")
    if not pages:
        return None
    page = next(iter(pages.values()))
    return f"Wikipedia, {page['title']}: {relevant_sentences(page.get('extract', ''), question)}"


def relevant_sentences(text: str, question: str, keep: int = 3) -> str:
    """
    The first sentence plus the `keep` sentences that best match the question, in their original order.
    Rare words count most, so "current" finds "Trump is the 47th and current president" in a long intro.
    Keeps the model's reading short, which matters on a CPU.
    """
    # Not after an initial, so "Warren G. Harding" stays one sentence
    sentences = re.split(r"(?<=[.!?])(?<!\s[A-Z]\.)\s+", text.strip())
    words_in = [set(re.findall(r"[a-z0-9]+", s.lower())) for s in sentences]
    wanted = set(re.findall(r"[a-z0-9]+", question.lower())) - STOP_WORDS
    seen_in = {w: sum(w in words for words in words_in) for w in wanted}

    def score(i):
        return sum(1 / seen_in[w] for w in wanted & words_in[i])

    best = sorted(range(1, len(sentences)), key=score, reverse=True)[:keep]
    return " ".join(sentences[i] for i in sorted({0, *best}))


def live_info(question: str) -> str:
    """Fresh weather or Wikipedia facts for a question that needs them, as a block for the model; "" otherwise."""
    q = question.lower().strip()
    try:
        if WEATHER_RE.search(q):
            named = PLACE_RE.search(q)
            place = named.group(1) if named and named.group(1) not in NOT_PLACES else os.getenv("CHLORO_CITY")
            info = weather(place) if place else "No city was named and CHLORO_CITY isn't set, so ask Sir which city."
        elif LOOKUP_RE.search(q) and not SKIP_LOOKUP_RE.search(q) and not NEWS_RE.search(q):
            info = wikipedia(q)
            if not info:
                return ""
        else:
            return ""
    except (OSError, ValueError, KeyError, IndexError, ET.ParseError):
        info = "The internet couldn't be reached, so there is no live information."
    return f"[LIVE INFO, fetched just now]\n{info}\n"
