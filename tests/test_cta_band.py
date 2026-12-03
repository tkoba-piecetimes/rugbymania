import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pipeline'))
import generate_site as gs


class CtaBand(unittest.TestCase):
    def test_player_category_gets_gakuchika_band(self):
        html = gs.article_cta_band({'cta': 'sponsor', 'category': '技術'})
        self.assertIn('data-cta="cv_gakuchika_click" data-position="cta_band_gakuchika_player"', html)
        self.assertIn('utm_campaign=gakuchika-template', html)
        self.assertIn('cta_band_media', html)  # 取材募集の副帯は残る

    def test_other_categories_keep_their_band(self):
        self.assertIn('data-position="cta_band_sponsor"', gs.article_cta_band({'cta': 'sponsor', 'category': '観戦ガイド'}))
        self.assertIn('data-position="cta_band_gakuchika"', gs.article_cta_band({'cta': 'shukatsu', 'category': '技術'}))
        self.assertNotIn('_player', gs.article_cta_band({'cta': 'listing', 'category': '技術'}))
        self.assertEqual(gs.article_cta_band({'category': '技術'}), '')

    def test_position_is_same_for_view_and_click(self):
        html = gs.article_cta_band({'cta': 'sponsor', 'category': '観戦ガイド'})
        self.assertIn("position:'cta_band_sponsor'", html)
        self.assertIn('data-position="cta_band_sponsor"', html)
        self.assertIn("position:'cta_band_media'", html)
        self.assertIn('data-position="cta_band_media"', html)


if __name__ == '__main__':
    unittest.main()
