import unittest


from x_parser.ui.url_inspector import extract_url_entries, url_breakdown_json


class UrlInspectorTests(unittest.TestCase):
    def test_tweet_media_urls(self):
        tw = {
            "source": '<a href="http://twitter.com/download/iphone" rel="nofollow">Twitter for iPhone</a>',
            "full_text": "Repost her everywhere https://t.co/T5Tu8iCeU8",
            "entities": {
                "urls": [],
                "media": [
                    {
                        "expanded_url": "https://x.com/Soa1418798/status/2008486989457494137/photo/1",
                        "url": "https://t.co/T5Tu8iCeU8",
                        "media_url": "http://pbs.twimg.com/media/G9-URIzWkAAIAKg.jpg",
                        "media_url_https": "https://pbs.twimg.com/media/G9-URIzWkAAIAKg.jpg",
                        "display_url": "pic.x.com/T5Tu8iCeU8",
                    }
                ],
            },
            "extended_entities": {"media": []},
        }
        entries = extract_url_entries(tw)
        kinds = {e.kind for e in entries}
        self.assertIn("SOURCE_APP_HREF", kinds)
        self.assertIn("TCO_TEXT", kinds)
        self.assertIn("XCOM_EXPANDED", kinds)
        self.assertIn("MEDIA_HTTPS", kinds)
        self.assertIn("MEDIA_HTTP", kinds)
        self.assertIn("DISPLAY_URL", kinds)

        js = url_breakdown_json(tw)
        self.assertIn("pbs.twimg.com", js)
        self.assertIn("t.co", js)

    def test_dm_text_urls(self):
        dm = {"messageCreate": {"text": "See https://example.com and http://test.local/x"}}
        entries = extract_url_entries(dm)
        self.assertEqual(len(entries), 2)
        self.assertTrue(all(e.kind == "DM_TEXT_URL" for e in entries))


if __name__ == "__main__":
    unittest.main()

