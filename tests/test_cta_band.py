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


class StandingsNotice(unittest.TestCase):
    def lg(self, official, results):
        return dict(matches=[dict(status='played', date='2026-11-29', stage='リーグ戦')],
                    meta=dict(standings_kind='official', standings_official_played=official,
                              standings_result_played=results, region='関東', source='協会',
                              standings_asof='2026-12-04', standings_source_url='https://example.test/'))

    def test_notice_when_official_lags(self):
        lg = self.lg(27, 28)
        self.assertIn('順位・勝点は公式の順位表の更新を待っている試合があります', gs.standings_asof(lg))
        self.assertNotIn('の試合まで反映</p>', gs.standings_asof(lg))
        self.assertIn('釣り合わない', gs.standings_note(lg))

    def test_plain_notice_when_in_step_or_ahead(self):
        for official in (28, 29):
            lg = self.lg(official, 28)
            self.assertEqual(gs.standings_asof(lg), '<p class="note">11月29日の試合まで反映</p>')
            self.assertNotIn('釣り合わない', gs.standings_note(lg))


if __name__ == '__main__':
    unittest.main()
