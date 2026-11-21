"""
test_web.py — Tests for the live news, weather and Wikipedia lookups.
Answers come from canned responses, so no internet is needed.
Run with: python -m unittest test_web
"""

import json
import os
import unittest
import urllib.error
from unittest.mock import patch

import web

RSS = b"""<rss><channel>
<item><title>Typhoon nears Luzon - Inquirer</title></item>
<item><title>PTV. . #UlatBayan | Maulap na panahon - PTV</title></item>
<item><title></title></item>
<item><title>Peso gains - BusinessWorld</title></item>
<item><title>Gilas wins - Rappler</title></item>
</channel></rss>"""

PLACES = {"results": [{"name": "Manila", "country": "Philippines", "latitude": 14.6, "longitude": 121.0}]}
FORECAST = {
    "current": {"temperature_2m": 32.4, "weather_code": 51, "wind_speed_10m": 11.7},
    "daily": {"temperature_2m_max": [32.6, 31.0], "temperature_2m_min": [26.1, 25.4],
              "precipitation_probability_max": [99, 40], "weather_code": [61, 2]},
}
WIKI_INTRO = (
    "The president of the United States is the head of state and head of government of the United States. "
    "The president directs the executive branch of the federal government. "
    "The power of the presidency has grown since the first president took office in 1789. "
    "The president is elected indirectly through the Electoral College. "
    "Donald Trump is the 47th and current president since January 20, 2025. "
    "The office has been held by 45 individuals."
)
WIKI = {"query": {"pages": {"1": {"title": "President of the United States", "extract": WIKI_INTRO}}}}


class LiveCase(unittest.TestCase):
    """Answers web._get calls from canned data and records what was asked."""

    def setUp(self):
        self.calls = []

        def fake_get(url, params):
            self.calls.append((url, params))
            if "news.google.com" in url:
                return RSS
            if "geocoding" in url:
                return json.dumps(PLACES if params["name"] != "atlantis" else {}).encode()
            if "forecast" in url:
                return json.dumps(FORECAST).encode()
            if "wikipedia" in url:
                return json.dumps(WIKI).encode()
            raise AssertionError(f"unexpected url {url}")

        patcher = patch.object(web, "_get", side_effect=fake_get)
        patcher.start()
        self.addCleanup(patcher.stop)
        env = patch.dict(os.environ, {"CHLORO_CITY": "Manila", "CHLORO_COUNTRY": "PH"})
        env.start()
        self.addCleanup(env.stop)

    def urls(self):
        return [url for url, _ in self.calls]


class TestRouting(LiveCase):
    def test_everyday_questions_fetch_nothing(self):
        for question in ("what is the capital of Japan?", "blue + green what color will it be",
                         "who are you?", "what's the current time?", "what is my name?", "open discord"):
            with self.subTest(question=question):
                self.assertEqual(web.live_info(question), "")
                self.assertIsNone(web.news_answer(question))
        self.assertEqual(self.calls, [])

    def test_news_never_goes_to_the_model(self):
        self.assertEqual(web.live_info("what's the latest news?"), "")
        self.assertEqual(self.calls, [])

    def test_weather_question_gets_weather(self):
        info = web.live_info("what's the weather like?")
        self.assertTrue(info.startswith("[LIVE INFO, fetched just now]\n"))
        self.assertIn("Weather in Manila, Philippines. Now: light drizzle, 32 degrees Celsius", info)
        self.assertIn("Today: light rain, high 33, low 26 degrees Celsius, 99% chance of rain", info)
        self.assertIn("Tomorrow: partly cloudy, high 31, low 25 degrees Celsius, 40% chance of rain", info)

    def test_news_question_reads_headlines(self):
        self.assertEqual(web.news_answer("Chloro what's the latest news?"),
                         "Here are the top headlines, Sir. Typhoon nears Luzon. Peso gains. Gilas wins.")
        self.assertEqual(self.calls[0][1], {"hl": "en-PH", "gl": "PH", "ceid": "PH:en"})

    def test_current_facts_come_from_wikipedia(self):
        info = web.live_info("who is the current president of the United States?")
        self.assertIn("Donald Trump is the 47th and current president", info)
        url, params = self.calls[0]
        self.assertTrue(url.startswith("https://en.wikipedia.org"))
        # Searched on the topic only; "who is the current" sent Wikipedia to the wrong article
        self.assertEqual(params["gsrsearch"], "president united states")

    def test_offline_is_said_plainly(self):
        web._get.side_effect = urllib.error.URLError("offline")
        self.assertIn("internet couldn't be reached", web.live_info("what's the weather?"))
        self.assertEqual(web.news_answer("what's the news?"), "I couldn't reach the news right now, Sir.")


class TestWeather(LiveCase):
    def test_named_place_beats_default_city(self):
        web.live_info("will it rain in quezon city tomorrow?")
        self.assertEqual(self.calls[0][1]["name"], "quezon city")

    def test_time_words_are_not_places(self):
        for question in ("what's the weather for tomorrow?", "is it going to rain today", "weather at home"):
            with self.subTest(question=question):
                self.calls.clear()
                web.live_info(question)
                self.assertEqual(self.calls[0][1]["name"], "Manila")

    def test_unknown_place(self):
        self.assertIn("No place called atlantis was found", web.live_info("weather in atlantis"))

    def test_no_city_anywhere(self):
        with patch.dict(os.environ, {"CHLORO_CITY": ""}):
            self.assertIn("ask Sir which city", web.live_info("what's the weather?"))
        self.assertEqual(self.calls, [])


class TestNews(LiveCase):
    def test_topic_searches_the_news(self):
        answer = web.news_answer("any news about the typhoon?")
        self.assertTrue(answer.startswith("Here are the latest headlines on the typhoon, Sir. Typhoon nears Luzon."))
        url, params = self.calls[0]
        self.assertTrue(url.endswith("/rss/search"))
        self.assertEqual(params["q"], "the typhoon when:7d")

    def test_headline_count(self):
        self.assertEqual(len(web.headlines(count=2)), 2)

    def test_long_titles_are_cut_at_a_word(self):
        cut = web._shorten("As of 2:00 PM today the typhoon is being monitored outside the area " * 3)
        self.assertLessEqual(len(cut), 120)
        self.assertTrue(cut.endswith("monitored"))


class TestRelevantSentences(unittest.TestCase):
    def test_keeps_first_sentence_and_the_rare_match(self):
        picked = web.relevant_sentences(WIKI_INTRO, "who is the current president of the united states", keep=1)
        self.assertEqual(picked, "The president of the United States is the head of state and head of government "
                                 "of the United States. Donald Trump is the 47th and current president since January 20, 2025.")

    def test_initials_do_not_end_a_sentence(self):
        text = "Presidents have died in office. Warren G. Harding died in 1923. Others served full terms."
        self.assertIn("Warren G. Harding died in 1923.", web.relevant_sentences(text, "harding", keep=1))

    def test_short_text_is_kept_whole(self):
        self.assertEqual(web.relevant_sentences("Only one sentence.", "anything"), "Only one sentence.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
