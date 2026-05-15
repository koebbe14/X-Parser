import unittest


from x_parser.ui.tweet_timeline import tweet_row_enrichment


class TweetEnrichmentRetweetTests(unittest.TestCase):
    def test_retweet_rt_prefix_and_media_source_ids(self):
        tw = {
            "id_str": "2009594515716546639",
            "created_at": "Fri Jan 09 11:54:03 +0000 2026",
            "retweeted": False,
            "full_text": "RT @Sora416285: Braces😵‍💫 https://t.co/ANruq9YdWE",
            "entities": {
                "user_mentions": [{"screen_name": "Sora416285", "id_str": "2009088012358176769"}],
                "media": [{"source_status_id_str": "2009594269099864150", "source_user_id_str": "2009088012358176769"}],
            },
        }
        en = tweet_row_enrichment(tw, media_files=[])
        self.assertEqual(en["is_retweet"], "True")
        self.assertEqual(en.get("original_tweet_id"), "2009594269099864150")

    def test_non_retweet_plain_text(self):
        tw = {
            "id_str": "1",
            "created_at": "Fri Jan 09 11:54:03 +0000 2026",
            "retweeted": False,
            "full_text": "Hello world (not a retweet)",
            "entities": {"user_mentions": []},
        }
        en = tweet_row_enrichment(tw, media_files=[])
        self.assertEqual(en["is_retweet"], "False")
        self.assertEqual(en.get("retweet_evidence", ""), "")

    def test_non_retweet_rt_in_middle(self):
        tw = {
            "id_str": "2",
            "created_at": "Fri Jan 09 11:54:03 +0000 2026",
            "retweeted": False,
            "full_text": "I saw RT @someone in a quote, but it is not a retweet wrapper",
            "entities": {"user_mentions": [{"screen_name": "someone", "id_str": "9"}]},
        }
        en = tweet_row_enrichment(tw, media_files=[])
        self.assertEqual(en["is_retweet"], "False")

    def test_counts_and_edit_info_and_media_counts(self):
        tw = {
            "id_str": "3",
            "created_at": "Fri Jan 09 11:54:03 +0000 2026",
            "favorite_count": "7",
            "retweet_count": 2,
            "possibly_sensitive": False,
            "full_text": "Hello",
            "entities": {
                "media": [
                    {"media_url_https": "https://pbs.twimg.com/media/1.jpg"},
                    {"media_url_https": "https://pbs.twimg.com/media/2.jpg"},
                ]
            },
            "edit_info": {
                "initial": {
                    "editsRemaining": "5",
                    "editableUntil": "2026-01-09T12:54:03.664Z",
                    "isEditEligible": False,
                    "editTweetIds": ["3"],
                }
            },
        }
        en = tweet_row_enrichment(tw, media_files=["a.jpg"])
        self.assertEqual(en.get("favorite_count"), "7")
        self.assertEqual(en.get("retweet_count"), "2")
        # Individual url/file count columns were removed from the UI, but media_count remains.
        self.assertEqual(en.get("media_count"), "2")
        self.assertEqual(en.get("Edited?"), "No")

        tw2 = {
            "id_str": "4",
            "created_at": "Fri Jan 09 11:54:03 +0000 2026",
            "full_text": "Hello edited",
            "edit_info": {"initial": {"editTweetIds": ["4", "44"]}},
        }
        en2 = tweet_row_enrichment(tw2, media_files=[])
        self.assertIn("Yes", str(en2.get("Edited?")))
        self.assertIn("1 edit", str(en2.get("Edited?")))
        self.assertIn("44", str(en2.get("Edited?")))


if __name__ == "__main__":
    unittest.main()

