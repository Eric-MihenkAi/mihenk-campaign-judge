"""Shared fixtures for the Mihenk Campaign Judge direct-mode tests."""

import json

import pytest

CONTRACT = "contracts/mihenk_campaign_judge.py"
START = "2026-12-05T10:00:00Z"
DEADLINE = "2026-12-12T10:00:00Z"
AFTER_DEADLINE = "2026-12-12T10:00:01Z"
AMOUNT = 5 * 10**17  # 0.5 GEN
KOL = "@cryptoanna"
PROMISE = "Post on X that Mihenk AI measures KOL calls, and include the link mihenkai.com."
POST_URL = "https://x.com/cryptoanna/status/1865000000000000001"
PAGE_DELIVERED = (
    "Anna (@cryptoanna) on X: Found a tool that measures what KOL calls actually did "
    "after they were posted. Check it out: mihenkai.com 9:14 PM Dec 6, 2026 1.2K Views"
)
PAGE_OFF_TOPIC = "Anna (@cryptoanna) on X: GM everyone, coffee first. 8:01 AM Dec 6, 2026"
PAGE_NO_HANDLE = "This page is not available. Something went wrong, try reloading."


def llm_json(obj) -> str:
    # genlayer-test 0.30 json.loads() string mocks once; the SDK then expects the raw model text.
    return json.dumps(json.dumps(obj))


def mock_page(vm, text: str, url_pattern: str = r".*x\.com/cryptoanna/status/.*") -> None:
    vm.mock_web(url_pattern, {"status": 200, "body": text})


def mock_verdict(vm, delivered, quote: str = "", reasoning: str = "Checked against the page.") -> None:
    vm.mock_llm(r".*You check whether a crypto KOL delivered.*", llm_json(
        {"delivered": delivered, "quote": quote, "reasoning": reasoning}
    ))


class TransferLog:
    """Records the native transfers the contract emits (EmitExternalMessage)."""

    def __init__(self):
        self.items = []

    def __call__(self, vm, request):
        msg = request.get("EmitExternalMessage") if isinstance(request, dict) else None
        if msg is None:
            return None
        self.items.append((bytes(msg["address"].as_bytes), int(msg["value"])))
        return {"ok": None}


@pytest.fixture
def transfers(direct_vm):
    log = TransferLog()
    direct_vm._gl_call_hook = log
    return log


@pytest.fixture
def judge(direct_vm, direct_deploy, transfers):
    direct_vm.warp(START)
    direct_vm.strict_mocks = True
    return direct_deploy(CONTRACT)


@pytest.fixture
def sponsor(direct_alice):
    return direct_alice


@pytest.fixture
def kol(direct_bob):
    return direct_bob


@pytest.fixture
def stranger(direct_charlie):
    return direct_charlie


def addr_hex(addr) -> str:
    return "0x" + bytes(addr).hex() if not hasattr(addr, "as_hex") else addr.as_hex


def addr_bytes(addr) -> bytes:
    return bytes(addr.as_bytes) if hasattr(addr, "as_bytes") else bytes(addr)


@pytest.fixture
def funded(direct_vm, judge, sponsor, kol):
    """A campaign 'c1' funded with AMOUNT by the sponsor for the KOL."""
    direct_vm.sender = sponsor
    direct_vm.value = AMOUNT
    judge.create_campaign("c1", KOL, addr_hex(kol), PROMISE, DEADLINE)
    direct_vm.value = 0
    return judge


@pytest.fixture
def with_evidence(direct_vm, funded, kol):
    direct_vm.sender = kol
    funded.submit_evidence("c1", POST_URL)
    return funded
