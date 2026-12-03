from dataclasses import replace
import unittest

from quaybulletin.fixtures import load_settings
from quaybulletin.bulletin_editions.contracts import BulletinEditionsEntry
from quaybulletin.desk_postings.contracts import DeskPostingsMatch
from quaybulletin.queue_estimates.contracts import QueueEstimatesFeature
from quaybulletin.counter_selection.contracts import CounterSelectionCandidate
from quaybulletin.trip_advice import GO, NO_GO, UNCERTAIN, advise


def candidate(entry_row, feature, code='notice-trip'):
    entry = BulletinEditionsEntry.read(entry_row | {'identifier': code})
    return CounterSelectionCandidate(entry, DeskPostingsMatch(code, (), 0.2, 1.0), feature)


BASE_ROW = {
    'title': '夜间窗口测试柜', 'detail': '夜间窗口 码头报关', 'source': '登记点1',
    'district': '北区', 'category': '单证类别甲', 'tags': ['夜间窗口'], 'audience': ['public'],
    'opens': 1000, 'closes': 10_000, 'capacity': 5, 'desk_grade': 3.0,
    'fallback': 24, 'quality': 0.9, 'flags': [],
}


class TestTripVerdict(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        self.at = 5000
        # service_seconds=360, buffer=180 in the shipped policy.

    def test_measured_window_with_buffer_is_go(self):
        # 10 min queue => wait 600s; completion 5960; buffered 6140; closes 10000.
        feature = QueueEstimatesFeature(10, 'median', 30, None)
        advice = advise((candidate(BASE_ROW, feature),), self.at, self.settings)
        self.assertEqual(advice.verdict, GO)
        window = advice.windows[0]
        self.assertEqual(window.verdict, GO)
        self.assertEqual(window.projected_completion, 5960)
        self.assertIn('closes_at=10000', window.basis)
        self.assertIn('signal_reason=None', window.basis)

    def test_measured_window_fitting_only_without_buffer_is_uncertain(self):
        # closes so that plain completion fits but buffered completion does not.
        projected = self.at + 600 + self.settings['service_seconds']
        row = BASE_ROW | {'closes': projected + 60}  # slack 60, buffered slack 60-180 < 0
        feature = QueueEstimatesFeature(10, 'median', 30, None)
        advice = advise((candidate(row, feature),), self.at, self.settings)
        self.assertEqual(advice.verdict, UNCERTAIN)
        self.assertEqual(advice.windows[0].verdict, UNCERTAIN)
        self.assertTrue(any('safety buffer' in risk for risk in advice.risks))

    def test_measured_window_past_close_is_no_go(self):
        row = BASE_ROW | {'closes': self.at + 100}
        feature = QueueEstimatesFeature(10, 'median', 30, None)
        advice = advise((candidate(row, feature),), self.at, self.settings)
        self.assertEqual(advice.verdict, NO_GO)
        self.assertEqual(advice.summary, 'every_window_closes_before_completion')

    def test_expired_measurement_never_upgrades_to_go(self):
        # Even with a generous close, stale evidence must stay uncertain.
        feature = QueueEstimatesFeature(24, 'baseline', None, 'expired_observation')
        advice = advise((candidate(BASE_ROW, feature, 'stale-desk'),), self.at, self.settings)
        self.assertEqual(advice.verdict, UNCERTAIN)
        self.assertEqual(advice.windows[0].verdict, UNCERTAIN)
        self.assertTrue(advice.risks[0].startswith('stale-desk: expired_observation'))

    def test_stale_estimate_past_close_is_no_go_not_uncertain(self):
        row = BASE_ROW | {'closes': self.at + 60}
        feature = QueueEstimatesFeature(24, 'baseline', None, 'no_observation_as_of')
        advice = advise((candidate(row, feature, 'empty-desk'),), self.at, self.settings)
        self.assertEqual(advice.verdict, NO_GO)

    def test_one_go_window_lifts_the_whole_trip(self):
        good = QueueEstimatesFeature(5, 'median', 10, None)
        stale = QueueEstimatesFeature(24, 'baseline', None, 'expired_observation')
        advice = advise((candidate(BASE_ROW, stale, 'stale'), candidate(BASE_ROW, good, 'fresh')),
                        self.at, self.settings)
        self.assertEqual(advice.verdict, GO)
        self.assertEqual({window.identifier: window.verdict for window in advice.windows},
                         {'stale': UNCERTAIN, 'fresh': GO})

    def test_empty_candidate_set_is_no_go(self):
        advice = advise((), self.at, self.settings)
        self.assertEqual(advice.verdict, NO_GO)
        self.assertEqual(advice.summary, 'no_window_available')


if __name__ == '__main__':
    unittest.main()
