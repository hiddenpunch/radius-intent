"""Collect read-only on-chain evidence for the POKT cross-chain candidate.

Questions (mentor request):
  (a) Are Ethereum WPOKT and Base POKT linked by an on-chain bridge relationship?
  (b) Did the Base sell use inventory that already existed before the Ethereum buy?

This is the original getter/inventory probe snapshot. For the subsequent Lockbox,
VAA and historical proxy checks, use verify_pokt_link.py. An absent remote-token
getter here does not negate that separately established conversion relationship.

Every RPC attempt (success or error) is recorded verbatim in pokt_evidence.json.
Findings are derived only from those recorded calls by ``derive`` and are tagged
"observed" (read directly from a call result) or "inferred" (a reading of observed values).

  python3 data-pipeline/verify_pokt.py            # query public RPCs, write pokt_evidence.json
  python3 data-pipeline/verify_pokt.py --offline  # re-derive findings from the saved calls only
"""
import argparse
import json
from pathlib import Path
import sys
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "pokt_evidence.json"
VERSION = "pokt-evidence-v1"

# Taken from the cached receipts in output/base-pilot/responses (not guessed):
#   Ethereum logs  5cd7a982...json (Blockscout), tx 4e94b83b...json  -> block 26061689
#   Base receipt   2cc1c90c...json (mainnet.base.org)               -> block 0x316b044
CASE = dict(
    trader="0xbcf1d8f8e1b11a85c99d780fc2ed2a42eda7a047",
    eth=dict(chain_id=1, tx="0xddaace7d11713563d0b3ec40897a8715484b69a34ef546a0400fbb6f65b92dd9",
             block=26061689, token="0x67f4c72a50f8df6487720261e188f2abe83f57d7", amount_raw=15203053142),
    base=dict(chain_id=8453, tx="0xf97bdad11ec2e641d928a7ff4223b96fba5f579674ec2be748ba0c3764c948fe",
              block=51818564, token="0x764a726d9ced0433a8d7643335919deb03a9a935", amount_raw=15203000000),
)
ENDPOINTS = {
    1: ["https://eth.drpc.org", "https://ethereum-rpc.publicnode.com"],
    8453: ["https://mainnet.base.org", "https://base-rpc.publicnode.com", "https://base.drpc.org"],
}
OP_L2_STANDARD_BRIDGE = "0x4200000000000000000000000000000000000010"
EIP1967_IMPL = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
EIP1967_ADMIN = "0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103"


# ---------------------------------------------------------------- keccak-256 (stdlib has no Keccak)
_RC = [0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
       0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
       0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
       0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
       0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
       0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008]
_ROT = [[0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61], [28, 55, 25, 21, 56], [27, 20, 39, 8, 14]]
_M = (1 << 64) - 1


def _f(a):
    for rc in _RC:
        c = [a[x][0] ^ a[x][1] ^ a[x][2] ^ a[x][3] ^ a[x][4] for x in range(5)]
        d = [c[(x - 1) % 5] ^ (((c[(x + 1) % 5] << 1) | (c[(x + 1) % 5] >> 63)) & _M) for x in range(5)]
        a = [[a[x][y] ^ d[x] for y in range(5)] for x in range(5)]
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                r = _ROT[x][y]
                b[y][(2 * x + 3 * y) % 5] = ((a[x][y] << r) | (a[x][y] >> (64 - r))) & _M if r else a[x][y]
        a = [[b[x][y] ^ ((~b[(x + 1) % 5][y]) & b[(x + 2) % 5][y]) for y in range(5)] for x in range(5)]
        a[0][0] ^= rc
    return a


def keccak256(data: bytes) -> bytes:
    rate = 136
    data = bytearray(data) + b"\x01"
    data += b"\x00" * (-len(data) % rate)
    data[-1] |= 0x80
    a = [[0] * 5 for _ in range(5)]
    for off in range(0, len(data), rate):
        for i in range(rate // 8):
            a[i % 5][i // 5] ^= int.from_bytes(data[off + 8 * i: off + 8 * i + 8], "little")
        a = _f(a)
    return b"".join(a[i % 5][i // 5].to_bytes(8, "little") for i in range(4))


def selector(signature):
    return "0x" + keccak256(signature.encode()).hex()[:8]


def interface_id(*signatures):
    value = 0
    for s in signatures:
        value ^= int(selector(s), 16)
    return "0x%08x" % value


TRANSFER_TOPIC = "0x" + keccak256(b"Transfer(address,address,uint256)").hex()
METADATA = ["name()", "symbol()", "decimals()", "totalSupply()"]
LINKAGE = ["remoteToken()", "l1Token()", "REMOTE_TOKEN()", "BRIDGE()", "bridge()", "l2Bridge()",
           "l1Bridge()", "owner()", "minter()", "getOwner()", "implementation()"]
INTERFACES = {
    "IOptimismMintableERC20": interface_id("remoteToken()", "bridge()", "mint(address,uint256)",
                                           "burn(address,uint256)"),
    "ILegacyMintableERC20": interface_id("l1Token()", "mint(address,uint256)", "burn(address,uint256)"),
}
# Other read-only probes kept verbatim (raw 32-byte words), e.g. role ids and the Base owner's Safe setup.
BASE_OWNER = "0x87da1a366ef1269ee29f25e2ce397f6f30d388b9"  # value returned by Base POKT owner()
EXTRA_PROBES = ["token()", "nttManager()", "getMinter()", "MINTER_ROLE()", "DEFAULT_ADMIN_ROLE()", "paused()"]
# Off-chain statements: separate from chain data; never used to derive an on-chain verdict.
OFFCHAIN = [
    dict(tag="offchain_doc", url="https://docs.pocket.network/token/bridge/", retrieved="2026-10-25",
         claim=("bridge.pocket.network 'uses the Wormhole token bridge infrastructure and handles the multichain "
                "side — Base, Arbitrum, and Solana'; Base->Ethereum step described as 'bridge POKT on Base to "
                "wPOKT on Ethereum'."),
         limits="No contract addresses, no conversion ratio, no statement whether it is Wormhole NTT or lock/mint."),
    dict(tag="offchain_search_snippet_unverified",
         url="https://docs.pokt.network/who-we-are/pokt-overview/what-network-is-usdpokt-on",
         retrieved="2026-10-25",
         claim="Search snippet lists 0x764A726d9ceD0433A8D7643335919dEb03a9a935 as the official POKT contract on Base.",
         limits="Page returned HTTP 404 when fetched; the snippet could not be checked against the page."),
]


# ---------------------------------------------------------------- ABI decoding (pure, tested offline)
def word(hexdata, i=0):
    body = hexdata[2:] if hexdata.startswith("0x") else hexdata
    chunk = body[64 * i: 64 * (i + 1)]
    if len(chunk) != 64:
        raise ValueError("short ABI word")
    return int(chunk, 16)


def as_address(hexdata):
    value = word(hexdata)
    if value >> 160:
        raise ValueError("not an address word")
    return "0x%040x" % value


def as_string(hexdata):
    body = hexdata[2:]
    if len(body) == 64:  # bytes32-style string
        return bytes.fromhex(body).rstrip(b"\x00").decode("utf-8")
    offset, length = word(hexdata, 0), word(hexdata, (word(hexdata, 0) // 32))
    start = 2 * (offset + 32)
    return bytes.fromhex(body[start: start + 2 * length]).decode("utf-8")


def decode(signature, result):
    """Decode a successful eth_call result; empty '0x' means the call returned nothing."""
    if result in (None, "0x"):
        return None
    if signature in ("name()", "symbol()"):
        return as_string(result)
    if signature in ("decimals()", "totalSupply()") or signature.startswith("balanceOf"):
        return word(result)
    if signature.startswith("supportsInterface"):
        return bool(word(result))
    return as_address(result)


# ---------------------------------------------------------------- RPC with full attempt log
class Recorder:
    def __init__(self):
        self.calls = []

    def post(self, endpoint, method, params):
        request = dict(jsonrpc="2.0", id=1, method=method, params=params)
        entry = dict(endpoint=endpoint, method=method, params=params)
        try:
            req = urllib.request.Request(endpoint, json.dumps(request).encode(),
                                         {"Content-Type": "application/json",
                                          "User-Agent": "radius-intent-research/1.0"})
            with urllib.request.urlopen(req, timeout=30) as response:
                answer = json.loads(response.read())
            if "error" in answer:
                entry["error"] = answer["error"]
            else:
                entry["result"] = answer.get("result")
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            entry["error"] = dict(transport=type(error).__name__, message=str(error)[:300])
        return entry

    def call(self, chain, method, params, label, endpoints=None, accept=None):
        """Try endpoints in order; every attempt is kept. Stop at the first usable answer.

        ``accept`` decides whether an error is definitive (e.g. an execution revert is the same
        everywhere) or whether to fall through to the next endpoint (archive/rate limit)."""
        last = None
        for endpoint in endpoints or ENDPOINTS[chain]:
            entry = self.post(endpoint, method, params)
            entry.update(chain_id=chain, label=label,
                         block_tag=params[-1] if method in ("eth_call", "eth_getStorageAt",
                                                            "eth_getCode") else None)
            self.calls.append(entry)
            last = entry
            if "error" not in entry or is_revert(entry["error"]):
                return entry
        return last


def is_revert(error):
    text = json.dumps(error).lower()
    return "revert" in text or "execution reverted" in text or error.get("code") == 3


def eth_call(rec, chain, to, signature, block, args=""):
    data = selector(signature) + args
    return rec.call(chain, "eth_call", [dict(to=to, data=data), block], f"{signature}@{to}")


def collect():
    rec = Recorder()
    e, b, trader = CASE["eth"], CASE["base"], CASE["trader"]
    pad = trader[2:].rjust(64, "0")

    # Block headers fix timestamps for the cross-chain window.
    for chain, number in ((1, e["block"]), (8453, b["block"]), (8453, b["block"] - 1)):
        rec.call(chain, "eth_getBlockByNumber", [hex(number), False], f"block {number}")
    eth_ts = int(next(c for c in rec.calls if c["label"] == f"block {e['block']}")["result"]["timestamp"], 16)
    sell_ts = int(next(c for c in rec.calls if c["label"] == f"block {b['block']}")["result"]["timestamp"], 16)
    # Base produces a block every 2 s; this estimate is then checked by fetching that header.
    base_at_buy = b["block"] - (sell_ts - eth_ts) // 2
    rec.call(8453, "eth_getBlockByNumber", [hex(base_at_buy), False], f"block {base_at_buy}")
    rec.call(8453, "eth_getBlockByNumber", [hex(base_at_buy - 1), False], f"block {base_at_buy - 1}")

    # (a) token identity and bridge linkage, at the sell/buy blocks (archive) and at latest.
    for chain, token, block in ((1, e["token"], e["block"]), (8453, b["token"], b["block"])):
        rec.call(chain, "eth_getCode", [token, hex(block)], f"code@{token}")
        for slot, name in ((EIP1967_IMPL, "eip1967.implementation"), (EIP1967_ADMIN, "eip1967.admin")):
            rec.call(chain, "eth_getStorageAt", [token, slot, hex(block)], f"{name}@{token}")
        for sig in METADATA:
            eth_call(rec, chain, token, sig, hex(block))
        eth_call(rec, chain, token, "totalSupply()", "latest")
        for sig in LINKAGE:
            eth_call(rec, chain, token, sig, hex(block))
        for name, iid in INTERFACES.items():
            eth_call(rec, chain, token, "supportsInterface(bytes4)", hex(block), iid[2:].ljust(64, "0"))
    for chain, token, block in ((1, e["token"], e["block"]), (8453, b["token"], b["block"])):
        for sig in EXTRA_PROBES:
            eth_call(rec, chain, token, sig, hex(block))
    impl = rec.calls[[c["label"] for c in rec.calls].index(f"eip1967.implementation@{b['token']}")]
    if "result" in impl and int(impl["result"], 16):
        rec.call(8453, "eth_getCode", ["0x" + impl["result"][-40:], hex(b["block"])], "code@base.implementation")
    rec.call(8453, "eth_getCode", [BASE_OWNER, hex(b["block"])], f"code@{BASE_OWNER}")
    for sig in ("getOwners()", "getThreshold()"):
        eth_call(rec, 8453, BASE_OWNER, sig, hex(b["block"]))

    # (b) inventory: balances around both trades.
    for chain, token, blocks in ((8453, b["token"], [base_at_buy - 1, b["block"] - 1, b["block"]]),
                                 (1, e["token"], [e["block"] - 1, e["block"], e["block"] + 10])):
        for number in blocks:
            eth_call(rec, chain, token, "balanceOf(address)", hex(number), pad)
    # Any POKT received by the trader on Base from the Ethereum-buy block through the sell block.
    rec.call(8453, "eth_getLogs", [dict(address=b["token"], fromBlock=hex(base_at_buy - 1),
                                        toBlock=hex(b["block"]), topics=[TRANSFER_TOPIC, None, "0x" + pad])],
             "base POKT transfers to trader (buy..sell)")
    # Wider look-back (about 1 hour) to see how the inventory was built.
    rec.call(8453, "eth_getLogs", [dict(address=b["token"], fromBlock=hex(b["block"] - 1800),
                                        toBlock=hex(b["block"]), topics=[TRANSFER_TOPIC, None, "0x" + pad])],
             "base POKT transfers to trader (sell-1800..sell)")
    # Did the WPOKT bought on Ethereum leave the trader shortly after (e.g. to a bridge)?
    rec.call(1, "eth_getLogs", [dict(address=e["token"], fromBlock=hex(e["block"]),
                                     toBlock=hex(e["block"] + 10), topics=[TRANSFER_TOPIC, "0x" + pad])],
             "eth WPOKT transfers from trader (buy..buy+10)")
    return rec.calls, dict(base_block_at_eth_buy=base_at_buy)


# ---------------------------------------------------------------- derivation (pure)
def _final(calls, label, method=None):
    """The last attempt for a label is the one that decided the outcome."""
    rows = [c for c in calls if c["label"] == label and (method is None or c["method"] == method)]
    return rows[-1] if rows else None


def _call_value(calls, signature, to, block):
    for c in reversed(calls):
        if c["method"] == "eth_call" and c["label"] == f"{signature}@{to}" and c["block_tag"] == block:
            if "error" in c:
                return dict(status="reverted" if is_revert(c["error"]) else "error", error=c["error"],
                            endpoint=c["endpoint"])
            try:
                return dict(status="ok", value=decode(signature, c["result"]), endpoint=c["endpoint"])
            except (ValueError, UnicodeDecodeError) as err:
                return dict(status="undecodable", raw=c["result"], reason=str(err), endpoint=c["endpoint"])
    return dict(status="not_called")


def _balance(calls, chain, token, number):
    pad = CASE["trader"][2:].rjust(64, "0")
    for c in reversed(calls):
        if (c["method"] == "eth_call" and c["chain_id"] == chain and c["params"][0]["to"] == token
                and c["params"][0]["data"] == selector("balanceOf(address)") + pad and c["block_tag"] == hex(number)):
            if "error" in c:
                return dict(status="error", error=c["error"], endpoint=c["endpoint"])
            return dict(status="ok", raw=word(c["result"]), endpoint=c["endpoint"])
    return dict(status="not_called")


def _logs(calls, label):
    c = _final(calls, label, "eth_getLogs")
    if c is None:
        return dict(status="not_called")
    if "error" in c:
        return dict(status="error", error=c["error"], endpoint=c["endpoint"])
    rows = [dict(block=int(l["blockNumber"], 16), tx=l["transactionHash"],
                 sender="0x" + l["topics"][1][-40:], recipient="0x" + l["topics"][2][-40:],
                 amount_raw=int(l["data"], 16)) for l in c["result"]]
    return dict(status="ok", endpoint=c["endpoint"], range=[int(c["params"][0]["fromBlock"], 16),
                int(c["params"][0]["toBlock"], 16)], transfers=rows)


def derive(calls, context):
    e, b, trader = CASE["eth"], CASE["base"], CASE["trader"]
    observed, inferred = [], []

    def obs(key, value, **kw):
        observed.append(dict(key=key, tag="observed", value=value, **kw))

    tokens = {}
    for side, chain, token, block in (("eth", 1, e["token"], e["block"]), ("base", 8453, b["token"], b["block"])):
        meta = {sig: _call_value(calls, sig, token, hex(block)) for sig in METADATA}
        meta["totalSupply()@latest"] = _call_value(calls, "totalSupply()", token, "latest")
        link = {sig: _call_value(calls, sig, token, hex(block)) for sig in LINKAGE}
        code = _final(calls, f"code@{token}", "eth_getCode")
        slots = {}
        for name in ("eip1967.implementation", "eip1967.admin"):
            s = _final(calls, f"{name}@{token}", "eth_getStorageAt")
            slots[name] = None if s is None or "error" in s else "0x" + s["result"][-40:]
        ifaces = {}
        for name, iid in INTERFACES.items():
            for c in reversed(calls):
                if (c["method"] == "eth_call" and c["params"][0]["to"] == token
                        and c["params"][0]["data"] == selector("supportsInterface(bytes4)") + iid[2:].ljust(64, "0")):
                    ifaces[name] = (dict(status="reverted" if is_revert(c["error"]) else "error", error=c["error"])
                                    if "error" in c else dict(status="ok", value=decode("supportsInterface", c["result"])))
                    break
        tokens[side] = dict(chain_id=chain, address=token, block=block, metadata=meta, linkage=link,
                            code_bytes=None if code is None or "error" in code else (len(code["result"]) - 2) // 2,
                            eip1967=slots, interfaces=dict(ids=INTERFACES, results=ifaces))
        obs(f"{side}.token", tokens[side])

    probes = []
    for c in calls:
        if c["method"] == "eth_call" and (c["label"].split("@")[0] in EXTRA_PROBES
                                          or c["params"][0]["to"] == BASE_OWNER):
            probes.append(dict(chain_id=c["chain_id"], label=c["label"], block_tag=c["block_tag"],
                               endpoint=c["endpoint"], **({"error": c["error"]} if "error" in c
                                                          else {"raw": c["result"]})))
    obs("extra_probes", probes)
    for c in calls:
        if c["method"] == "eth_getCode" and c["label"] in ("code@base.implementation", f"code@{BASE_OWNER}"):
            obs(c["label"], dict(address=c["params"][0], block_tag=c["block_tag"],
                                 code_bytes=None if "error" in c else (len(c["result"]) - 2) // 2))

    base_link = tokens["base"]["linkage"]
    pointers = {sig: r["value"] for sig, r in base_link.items()
                if r["status"] == "ok" and r["value"] is not None and sig in
                ("remoteToken()", "l1Token()", "REMOTE_TOKEN()")}
    bridges = {sig: r["value"] for sig, r in base_link.items()
               if r["status"] == "ok" and r["value"] is not None and sig in ("BRIDGE()", "bridge()", "l2Bridge()")}
    points_to_wpokt = [sig for sig, v in pointers.items() if v.lower() == e["token"]]
    if points_to_wpokt:
        verdict = "confirmed_on_chain"
        reason = f"Base POKT {', '.join(points_to_wpokt)} returns Ethereum WPOKT {e['token']}"
    elif pointers:
        verdict = "points_elsewhere"
        reason = f"Base POKT remote-token getters return {pointers}, not Ethereum WPOKT"
    else:
        verdict = "not_shown_on_chain"
        reason = ("No remote-token getter (remoteToken/l1Token/REMOTE_TOKEN) on Base POKT returned an address; "
                  "on-chain data does not link the two contracts")
    inferred.append(dict(key="same_asset_onchain_link", tag="inferred", value=verdict, reason=reason,
                         remote_token_getters=pointers, bridge_getters=bridges,
                         op_standard_bridge=OP_L2_STANDARD_BRIDGE,
                         bridge_is_op_standard=any(v.lower() == OP_L2_STANDARD_BRIDGE for v in bridges.values())))
    dec = (tokens["eth"]["metadata"]["decimals()"].get("value"), tokens["base"]["metadata"]["decimals()"].get("value"))
    inferred.append(dict(key="decimals_equal", tag="inferred", value=dec[0] == dec[1] and dec[0] is not None,
                         decimals=dict(eth=dec[0], base=dec[1]),
                         note="Equal decimals are consistent with, but do not prove, a 1:1 representation"))

    # (b) inventory
    base_at_buy = context["base_block_at_eth_buy"]
    headers = {}
    for c in calls:
        if c["method"] == "eth_getBlockByNumber" and "result" in c and c["result"]:
            headers[(c["chain_id"], int(c["result"]["number"], 16))] = int(c["result"]["timestamp"], 16)
    obs("block_timestamps", {f"{ch}:{n}": t for (ch, n), t in sorted(headers.items())})
    bal = {
        "base_before_eth_buy": _balance(calls, 8453, b["token"], base_at_buy - 1),
        "base_before_sell": _balance(calls, 8453, b["token"], b["block"] - 1),
        "base_after_sell": _balance(calls, 8453, b["token"], b["block"]),
        "eth_before_buy": _balance(calls, 1, e["token"], e["block"] - 1),
        "eth_after_buy": _balance(calls, 1, e["token"], e["block"]),
        "eth_after_buy_plus10": _balance(calls, 1, e["token"], e["block"] + 10),
    }
    blocks = {"base_before_eth_buy": base_at_buy - 1, "base_before_sell": b["block"] - 1,
              "base_after_sell": b["block"], "eth_before_buy": e["block"] - 1,
              "eth_after_buy": e["block"], "eth_after_buy_plus10": e["block"] + 10}
    for k, v in bal.items():
        obs(f"balance.{k}", v, block=blocks[k])
    window = _logs(calls, "base POKT transfers to trader (buy..sell)")
    lookback = _logs(calls, "base POKT transfers to trader (sell-1800..sell)")
    eth_out = _logs(calls, "eth WPOKT transfers from trader (buy..buy+10)")
    obs("base_inbound_transfers_buy_to_sell", window)
    obs("base_inbound_transfers_lookback_1800", lookback)
    obs("eth_outbound_transfers_buy_to_plus10", eth_out)

    pre = bal["base_before_sell"]
    if pre["status"] == "ok":
        inferred.append(dict(key="base_sell_covered_by_prior_balance", tag="inferred",
                             value=pre["raw"] >= b["amount_raw"], balance_raw=pre["raw"],
                             sell_raw=b["amount_raw"], block=b["block"] - 1))
    early = bal["base_before_eth_buy"]
    if early["status"] == "ok":
        inferred.append(dict(key="base_inventory_existed_before_eth_buy", tag="inferred",
                             value=early["raw"] >= b["amount_raw"], balance_raw=early["raw"],
                             block=base_at_buy - 1,
                             note="Block chosen from header timestamps as the Base block just before the Ethereum buy"))
    if window["status"] == "ok":
        inferred.append(dict(key="no_base_inflow_between_buy_and_sell", tag="inferred",
                             value=not window["transfers"], count=len(window["transfers"])))
    eb, ea = bal["eth_before_buy"], bal["eth_after_buy"]
    if eb["status"] == "ok" and ea["status"] == "ok":
        inferred.append(dict(key="eth_bought_wpokt_stayed_on_ethereum", tag="inferred",
                             value=ea["raw"] - eb["raw"] == e["amount_raw"],
                             delta_raw=ea["raw"] - eb["raw"], bought_raw=e["amount_raw"],
                             after_plus10_raw=bal["eth_after_buy_plus10"].get("raw")))
    endpoints = sorted({(c["chain_id"], c["endpoint"], "ok" if "error" not in c else "error") for c in calls})
    inferred.append(dict(key="base_pokt_is_not_op_standard_mintable", tag="inferred",
                         value=all(base_link[g]["status"] == "reverted" for g in
                                   ("remoteToken()", "l1Token()", "REMOTE_TOKEN()", "BRIDGE()", "bridge()")),
                         note=("All OptimismMintableERC20 getters revert through the proxy, so the token is not the "
                               "OP/Base standard-bridge representation. This does not exclude other bridges.")))
    return dict(observed=observed, inferred=inferred, offchain=OFFCHAIN,
                endpoint_outcomes=[dict(chain_id=c, endpoint=u, outcome=o) for c, u, o in endpoints])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--offline", action="store_true", help="re-derive findings from the saved calls")
    parser.add_argument("--path", type=Path, default=OUT)
    args = parser.parse_args(argv)
    if args.offline:
        saved = json.loads(args.path.read_text())
        findings = derive(saved["calls"], saved["context"])
        same = findings == saved["findings"]
        print(json.dumps(dict(findings_match_saved=same, inferred=findings["inferred"]), indent=2, ensure_ascii=False))
        return 0 if same else 1
    calls, context = collect()
    doc = dict(version=VERSION, case=CASE, context=context,
               note=("calls: every RPC attempt in order, including errors and fallbacks. findings.observed are "
                     "values read directly from call results; findings.inferred are readings of them."),
               calls=calls, findings=derive(calls, context))
    args.path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(doc["findings"]["inferred"], indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
