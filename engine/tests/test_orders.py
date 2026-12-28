import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import generate_orders as gen  # noqa: E402
import order_rules  # noqa: E402

LOG = gen.build_log()


def analyze(log=LOG, **params):
    return order_rules.analyze_orders(gen.SYMBOL, log, params)


def found(report):
    return [(s['rule'], s['account'], s['event_time'][11:16]) for s in report['signals']]


class PlantedBehaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = analyze()

    def test_only_the_planted_accounts_are_flagged(self):
        # Also covers the three decoys and the 60 ordinary accounts: nothing else may appear.
        self.assertEqual(found(self.report), [('R26-v1', gen.SPOOF, '10:52'), ('R27-v1', gen.LAYER, '11:25')])

    def test_evidence_holds_the_whole_lifecycle_of_the_cancelled_orders(self):
        layer = self.report['signals'][1]
        kinds = [(e['type'], e['side']) for e in layer['raw_events']]
        self.assertEqual(kinds.count(('NEW', 'BUY')), 5)
        self.assertEqual(kinds.count(('CANCEL', 'BUY')), 5)
        self.assertIn(('FILL', 'SELL'), kinds)
        self.assertEqual({e['account'] for e in layer['raw_events']}, {gen.LAYER})
        self.assertEqual(layer['data_kind'], 'synthetic')

    def test_reproducible(self):
        again = analyze(gen.build_log())
        self.assertEqual([s['id'] for s in again['signals']], [s['id'] for s in self.report['signals']])


class WhyTheDecoysStaySilent(unittest.TestCase):
    """Each decoy is stopped by one condition. Relaxing that condition must bring it back."""

    def flagged(self, **params):
        return {account for _, account, _ in found(analyze(**params))}

    def test_market_maker_is_stopped_by_the_size_comparison(self):
        self.assertIn(gen.MAKER, self.flagged(pressure_multiple=1, min_depth_share=0))
        self.assertNotIn(gen.MAKER, self.flagged(min_depth_share=0))

    def test_real_ladder_is_stopped_by_the_cancellation_timing(self):
        self.assertIn(gen.LADDER, self.flagged(cancel_ms=600000, max_life_ms=3600000))

    def test_cancelled_bids_without_a_trade_never_form_an_episode(self):
        self.assertNotIn(gen.CHANGE, self.flagged(pressure_multiple=1, min_depth_share=0, cancel_ms=600000, max_life_ms=3600000))


class Limits(unittest.TestCase):
    def test_two_episodes_are_not_enough_for_spoofing(self):
        third = gen.at('10:52')
        self.assertEqual(analyze([e for e in LOG if e['time_ms'] < third])['signals'], [])

    def test_repeats_outside_the_window_do_not_add_up(self):
        self.assertNotIn('R26-v1', [s['rule'] for s in analyze(repeat_window_ms=300000)['signals']])

    def test_slower_cancellation_escapes_both_rules(self):
        # A known blind spot, kept as a test so that it stays visible.
        slow = gen.build_log(slow_cancel_ms=5000)
        self.assertEqual(analyze(slow)['signals'], [])
        self.assertEqual(len(analyze(slow, cancel_ms=6000)['signals']), 2)


class BrokenInput(unittest.TestCase):
    def blocked(self, change):
        log = copy.deepcopy(LOG[:2000])
        change(log)
        report = analyze(log)
        self.assertEqual((report['coverage'], report['signals']), ('Blocked', []))

    def test_missing_event(self):
        self.blocked(lambda log: log.pop(500))

    def test_time_running_backwards(self):
        self.blocked(lambda log: log[500].update(time_ms=log[400]['time_ms'] - 1))

    def test_unknown_order(self):
        self.blocked(lambda log: next(e for e in log if e['type'] == 'CANCEL').update(order_id=-1))

    def test_changed_owner(self):
        self.blocked(lambda log: next(e for e in log if e['type'] == 'CANCEL').update(account='ACC-OTHER'))

    def test_oversized_fill(self):
        self.blocked(lambda log: next(e for e in log if e['type'] == 'FILL').update(qty='999999'))

    def test_empty_log(self):
        self.assertEqual(analyze([])['coverage'], 'Blocked')

    def test_invalid_parameters(self):
        for bad in ({'cancel_ms': -1}, {'layer_levels': 2.5}, {'pressure_multiple': 'x'}, {'spoof_repeats': True}, {'unknown': 1}):
            with self.assertRaises(ValueError):
                order_rules.parameters(bad)


if __name__ == '__main__':
    unittest.main()
