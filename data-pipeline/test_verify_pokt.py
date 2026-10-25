import json
import unittest

import verify_pokt as v

E, B = v.CASE["eth"], v.CASE["base"]
PAD = v.CASE["trader"][2:].rjust(64, "0")
CTX = dict(base_block_at_eth_buy=B["block"] - 8)


def uint(n):
    return "0x" + format(n, "064x")


def call(chain, to, signature, block, result=None, error=None, args=""):
    row = dict(chain_id=chain, endpoint="https://example.invalid", method="eth_call",
               params=[dict(to=to, data=v.selector(signature) + args), block],
               label=f"{signature}@{to}", block_tag=block)
    row.update({"error": error} if error is not None else {"result": result})
    return row


def balance(chain, token, number, raw):
    return call(chain, token, "balanceOf(address)", hex(number), uint(raw), args=PAD)


def finding(findings, key):
    return next(f for f in findings["inferred"] if f["key"] == key)


class KeccakAndDecodeTests(unittest.TestCase):
    def test_known_selectors(self):
        self.assertEqual(v.selector("transfer(address,uint256)"), "0xa9059cbb")
        self.assertEqual(v.selector("remoteToken()"), "0xd6c0b2c4")
        self.assertEqual(v.selector("l1Token()"), "0xc01e1bd6")
        self.assertTrue(v.TRANSFER_TOPIC.startswith("0xddf252ad"))
        self.assertEqual(v.INTERFACES["IOptimismMintableERC20"], "0xec4fc8e3")
        self.assertEqual(v.INTERFACES["ILegacyMintableERC20"], "0x1d1d8b63")

    def test_decode_abi_string_uint_address(self):
        text = "0x" + uint(32)[2:] + uint(5)[2:] + b"wPOKT".hex().ljust(64, "0")
        self.assertEqual(v.decode("symbol()", text), "wPOKT")
        self.assertEqual(v.decode("decimals()", uint(6)), 6)
        self.assertEqual(v.decode("remoteToken()", "0x" + E["token"][2:].rjust(64, "0")), E["token"])
        self.assertIsNone(v.decode("remoteToken()", "0x"))
        with self.assertRaises(ValueError):
            v.as_address(uint(2 ** 200))


class DeriveTests(unittest.TestCase):
    def test_revert_is_not_a_link(self):
        rows = [call(8453, B["token"], s, hex(B["block"]), error=dict(code=3, message="execution reverted"))
                for s in ("remoteToken()", "l1Token()", "REMOTE_TOKEN()", "BRIDGE()", "bridge()")]
        f = v.derive(rows, CTX)
        self.assertEqual(finding(f, "same_asset_onchain_link")["value"], "not_shown_on_chain")
        self.assertTrue(finding(f, "base_pokt_is_not_op_standard_mintable")["value"])

    def test_remote_token_pointing_to_wpokt_is_confirmed(self):
        rows = [call(8453, B["token"], "remoteToken()", hex(B["block"]), "0x" + E["token"][2:].rjust(64, "0")),
                call(8453, B["token"], "bridge()", hex(B["block"]),
                     "0x" + v.OP_L2_STANDARD_BRIDGE[2:].rjust(64, "0"))]
        link = finding(v.derive(rows, CTX), "same_asset_onchain_link")
        self.assertEqual(link["value"], "confirmed_on_chain")
        self.assertTrue(link["bridge_is_op_standard"])

    def test_inventory_and_eth_retention(self):
        rows = [balance(8453, B["token"], B["block"] - 1, B["amount_raw"] - 1),
                balance(1, E["token"], E["block"] - 1, 10),
                balance(1, E["token"], E["block"], 10 + E["amount_raw"])]
        f = v.derive(rows, CTX)
        self.assertFalse(finding(f, "base_sell_covered_by_prior_balance")["value"])
        self.assertTrue(finding(f, "eth_bought_wpokt_stayed_on_ethereum")["value"])
        keys = [x["key"] for x in f["inferred"]]
        self.assertNotIn("no_base_inflow_between_buy_and_sell", keys)  # logs not fetched -> no claim

    def test_saved_evidence_rederives_identically(self):
        if not v.OUT.exists():
            self.skipTest("pokt_evidence.json not collected")
        saved = json.loads(v.OUT.read_text())
        self.assertEqual(v.derive(saved["calls"], saved["context"]), saved["findings"])
        tags = {x["tag"] for x in saved["findings"]["observed"]} | {x["tag"] for x in saved["findings"]["inferred"]}
        self.assertEqual(tags, {"observed", "inferred"})


if __name__ == "__main__":
    unittest.main()
