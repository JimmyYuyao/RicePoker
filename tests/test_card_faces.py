import hashlib
import json
import unittest
from pathlib import Path

from rice_poker.guandan_referee import deck_counter
from rice_poker.guandan_visualizer import CARD_SIZE, card_image_path
from scripts.download_poker_cards import DEFAULT_OUTPUT_DIR

try:
    from PIL import Image
except ImportError:
    Image = None


ROOT = Path(__file__).resolve().parents[1]
FACES = ROOT / "assets" / "poker_cards"


class CardFacesTest(unittest.TestCase):
    def test_manifest_matches_published_deck(self):
        codes = set(deck_counter())
        self.assertEqual(len(codes), 54)
        self.assertEqual({p.stem for p in FACES.glob("*.jpg")}, codes)
        manifest = json.loads((FACES / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["items"]), len(codes))
        self.assertEqual({row["cardCode"] for row in manifest["items"]}, codes)
        self.assertEqual(len({row["sha256"] for row in manifest["items"]}), 54)
        for row in manifest["items"]:
            path = card_image_path(row["cardCode"])
            self.assertEqual(path.resolve(), (ROOT / row["file"]).resolve())
            content = path.read_bytes()
            self.assertEqual(len(content), row["bytes"])
            self.assertEqual(hashlib.sha256(content).hexdigest(), row["sha256"])

    def test_legacy_downloader_does_not_target_new_artwork(self):
        self.assertNotEqual((ROOT / DEFAULT_OUTPUT_DIR).resolve(), FACES.resolve())

    @unittest.skipUnless(Image, "Pillow is needed for pixel checks")
    def test_both_exposed_edges_show_two_matching_index_marks(self):
        for code in deck_counter():
            with self.subTest(code=code), Image.open(card_image_path(code)) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(image.size, tuple(n * 6 for n in CARD_SIZE))
                self.assertEqual(image.mode, "RGB")
                pixels = image.load()
                red = code == "BJ" or code[-1] in "HD"
                # Read both opposite corners at the effective 82 x 116 resolution.
                for start, end in [(2, 20), (22, 36)]:
                    marks = 0
                    for x in range(1, 18):
                        for y in range(start, end):
                            xx, yy = x * 6 + 3, y * 6 + 3
                            r, g, b = pixels[xx, yy]
                            if g > 90:
                                continue
                            marks += 1
                            self.assertEqual(r > b + 55, red)
                            opposite = pixels[image.width - 1 - xx, image.height - 1 - yy]
                            self.assertLess(abs(g - opposite[1]), 65)
                    self.assertGreater(marks, 34)
                # The visible strip beyond the index must not expose the central illustration.
                for x in range(8, 108, 3):
                    for y in range(225, image.height - 10, 6):
                        self.assertGreater(min(pixels[x, y]), 220)
                        self.assertGreater(min(pixels[image.width-1-x, image.height-1-y]), 220)
