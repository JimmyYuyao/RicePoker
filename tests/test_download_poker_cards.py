import unittest

from scripts.download_poker_cards import (
    CARD_CODES,
    ImageRecord,
    build_download_items,
    extract_article_images,
)


class DownloadPokerCardsTest(unittest.TestCase):
    def test_extract_article_images_dedupes_cdn_hosts_and_strips_resize_suffix(self):
        sample = """
        <img src="//i2.hdslb.com/bfs/article/abc123.jpg@894w_1364h">
        <script>{"url":"https:\\u002F\\u002Fi0.hdslb.com\\u002Fbfs\\u002Farticle\\u002Fabc123.jpg"}</script>
        <img src="//static.hdslb.com/mobile/img/app_logo.png">
        """

        records = extract_article_images(sample)

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].key, "abc123.jpg")
        self.assertTrue(records[0].urls[0].endswith("/bfs/article/abc123.jpg"))
        self.assertNotIn("@", records[0].urls[0])

    def test_build_download_items_skips_intro_and_assigns_card_codes(self):
        records = [
            ImageRecord(index=i + 1, key=f"{i:02d}.jpg", extension=".jpg", urls=(f"https://i0.test/{i}.jpg",))
            for i in range(58)
        ]

        items = build_download_items(records, cards_only=True, skip_intro=4)

        self.assertEqual(len(items), 54)
        self.assertEqual(items[0].card_code, CARD_CODES[0])
        self.assertEqual(items[0].filename, "AS.jpg")
        self.assertEqual(items[-1].card_code, "BJ")
        self.assertEqual(items[-1].filename, "BJ.jpg")


if __name__ == "__main__":
    unittest.main()

