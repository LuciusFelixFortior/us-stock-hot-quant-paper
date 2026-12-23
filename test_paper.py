import unittest
import paper

def hist(n=260, drift=0.001):
    out = {}
    for j, s in enumerate(paper.SYMBOLS):
        base = 100 + j * 10
        out[s] = [base * ((1 + drift) ** i) * (1 + 0.01 * ((i % 7) - 3) / 3)
                  for i in range(n)]
    return out

class T(unittest.TestCase):
    def test_weights_capped(self):
        for drift in (0.002, -0.002, 0.0):
            w, scores = paper.target_weights(hist(drift=drift))
            self.assertLessEqual(sum(abs(v) for v in w.values()), 0.951)
            self.assertTrue(all(abs(v) <= paper.MAX_WEIGHT + 1e-9 for v in w.values()))
            self.assertEqual(set(scores), set(paper.SYMBOLS))
    def test_no_shorts_in_bull_regime(self):
        w, _ = paper.target_weights(hist(drift=0.002))
        self.assertTrue(all(v >= 0 for v in w.values()))
    def test_rebalance_5000(self):
        h = hist(); prices = {s: h[s][-1] for s in h}
        acct = {"cash": 5000.0, "positions": {}}
        w, _ = paper.target_weights(h)
        trades = paper.rebalance(acct, prices, w, "2026-12-23T00:00:00+00:00")
        self.assertLessEqual(paper.equity(acct, prices), 5000.0)
        self.assertGreater(paper.equity(acct, prices), 4950.0)
        self.assertEqual(paper.rebalance(acct, prices, w, "t"), [])
    def test_votes_bounded(self):
        h = hist()
        for s in paper.SYMBOLS:
            v = paper.analyst_votes(h[s], h["SPY"])
            for k in paper.WEIGHTS:
                self.assertGreaterEqual(v[k], -1.0); self.assertLessEqual(v[k], 1.0)

if __name__ == "__main__":
    unittest.main()
