from fractions import Fraction as F
from pathlib import Path
import tempfile
import unittest

import prices as pr
from pipeline import Store

T0, T1 = "0x" + "00"*19 + "01", "0x" + "00"*19 + "02"


class PriceTests(unittest.TestCase):
    def market(self, asset_token, kind="v3", **kw):
        return dict(dict(id="m", chain_id=1, kind=kind, token0=T0, token1=T1, decimals0=6,
                         decimals1=18, asset_token=asset_token, quote="ETH"), **kw)

    def test_orientation_and_decimals(self):
        raw = F(3 * 10**12)  # 3e12 token1 base units per token0 base unit = 3 token1 per token0
        self.assertEqual(pr.human_price(self.market(T0), raw), 3)
        self.assertEqual(pr.human_price(self.market(T1), raw), F(1, 3))

    def test_block_before_is_strictly_earlier(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            store.db.execute("INSERT INTO sources VALUES ('s','e','{}','t','h','b')")
            store.db.execute("INSERT INTO blocks VALUES (1,100,'0xh',1000,'s')")
            prices = pr.Prices(store, offline=True)
            # Irregular spacing: block n has timestamp 1000 + 12*(n-100), with a missed slot at 105.
            times = {n: 1000 + 12 * (n - 100) + (12 if n >= 105 else 0) for n in range(80, 140)}
            prices.timestamp = lambda chain, n: times[n]
            self.assertEqual(prices.block_before(1, times[110]), 109)
            self.assertEqual(prices.block_before(1, times[110] + 1), 110)
            self.assertEqual(prices.block_before(1, times[90]), 89)
            store.db.close()

    def test_v4_fee_direction(self):
        # protocolFee packs zeroForOne in the low 12 bits and oneForZero in the high 12 bits.
        self.assertEqual(pr.v4_swap_fees((2000 << 12) | 1000, 3000), (3997, 4994))
        # The 9/26 Ethereum pool: 0.1% protocol fee each way on a 9.9999% LP fee.
        self.assertEqual(pr.v4_swap_fees(0x3e83e8, 99999), (100900, 100900))


if __name__ == "__main__":
    unittest.main()
