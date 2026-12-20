import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import generate  # noqa: E402
import run_demo  # noqa: E402
import trade_rules  # noqa: E402


class PlantedPatterns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.minute, cls.days, cls.signals = run_demo.run()

    def hits(self, rule):
        return [s['execution']['event_time'][:16] for s in self.signals if s['rule'] == rule + '-v1']

    def test_each_planted_pattern_fires_once_at_its_minute(self):
        for rule, hhmm in generate.PLANTED.items():
            self.assertEqual(self.hits(rule), ['2026-11-02T' + hhmm], rule)

    def test_decoy_news_jump_does_not_fire(self):
        self.assertNotIn('2026-11-02T' + generate.DECOY, self.hits('R18'))

    def test_daily_statistics(self):
        self.assertEqual(self.hits('R14'), ['2026-11-03T23:59'])
        self.assertEqual(self.days[0]['signals'], [])

    def test_no_other_signals(self):
        self.assertEqual(len(self.signals), 4)

    def test_reproducible(self):
        a, b = generate.build_day1(), generate.build_day1()
        self.assertEqual(trade_rules._dataset(a), trade_rules._dataset(b))

    def test_everything_is_marked_synthetic(self):
        for s in self.signals:
            self.assertEqual(s['data_kind'], 'synthetic')
            for e in s['raw_events']:
                self.assertTrue(e['event_id'].startswith('SYN:'))

    def test_threshold_change_silences_mirror_prints(self):
        report = trade_rules.analyze_minutes(generate.SYMBOL, generate.build_day1(), {'R15': {'min_pairs': 40}})
        self.assertEqual([s for s in report['signals'] if s['rule'] == 'R15-v1'], [])

    def test_gap_blocks_the_calculation(self):
        day = generate.build_day1()
        del day[100]
        report = trade_rules.analyze_minutes(generate.SYMBOL, day)
        self.assertEqual(report['coverage'], 'Blocked')


if __name__ == '__main__':
    unittest.main()
