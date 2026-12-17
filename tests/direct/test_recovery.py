"""Bounded recovery: evidence that never gets a verdict cannot lock the payment."""

from conftest import (
    AFTER_DEADLINE, AMOUNT, CONTRACT, KOL, PAGE_DELIVERED, POST_URL, PROMISE, START,
    addr_bytes, addr_hex, mock_page, mock_verdict,
)

WINDOW_END = "2026-12-19T10:00:00Z"              # DEADLINE + 168 h (default window)
JUST_BEFORE_WINDOW_END = "2026-12-19T09:59:59Z"
QUOTE = "Check it out: mihenkai.com"
EMPTY_PAGE = "   "


def test_default_window_is_168_hours(funded):
    assert funded.get_settings() == {"settle_window_hours": 168}
    assert funded.get_campaign("c1")["settle_until"] == WINDOW_END


def test_failing_page_is_refunded_once_the_window_closes(direct_vm, with_evidence, sponsor, stranger, transfers):
    mock_page(direct_vm, EMPTY_PAGE)  # the evidence page keeps coming back empty
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = stranger
    with direct_vm.expect_revert("Evidence page is empty"):
        with_evidence.settle("c1")
    with direct_vm.expect_revert("call settle for the final judgment until 2026-12-19T10:00:00Z"):
        with_evidence.refund_expired("c1")

    # last second of the window: settle is still tried and still fails, refund still waits
    direct_vm.warp(JUST_BEFORE_WINDOW_END)
    with direct_vm.expect_revert("Evidence page is empty"):
        with_evidence.settle("c1")
    with direct_vm.expect_revert("Evidence was submitted"):
        with_evidence.refund_expired("c1")
    assert transfers.items == []

    # window closed: anyone can release the funds, and they go only to the sponsor
    direct_vm.warp(WINDOW_END)
    with_evidence.refund_expired("c1")
    c = with_evidence.get_campaign("c1")
    assert c["status"] == "refunded"
    assert c["closed_at"] == WINDOW_END
    assert "settlement window" in c["reasoning"]
    assert transfers.items == [(addr_bytes(sponsor), AMOUNT)]
    assert with_evidence.get_summary() == {"campaigns": 1, "total_held": 0, "open": 0, "paid": 0, "refunded": 1}


def test_page_that_cannot_load_is_refunded_once_the_window_closes(direct_vm, with_evidence, sponsor, transfers):
    # no page is mocked for the evidence URL, so every render raises, as when the page cannot be fetched
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = sponsor
    with direct_vm.expect_revert("Evidence page could not be loaded"):
        with_evidence.settle("c1")
    direct_vm.warp(JUST_BEFORE_WINDOW_END)
    with direct_vm.expect_revert("Evidence page could not be loaded"):
        with_evidence.settle("c1")
    with direct_vm.expect_revert("Evidence was submitted"):
        with_evidence.refund_expired("c1")
    assert transfers.items == []
    direct_vm.warp(WINDOW_END)
    with_evidence.refund_expired("c1")
    assert with_evidence.get_campaign("c1")["status"] == "refunded"
    assert transfers.items == [(addr_bytes(sponsor), AMOUNT)]


def test_error_page_after_the_deadline_does_not_cost_the_kol(direct_vm, with_evidence, sponsor, kol, transfers):
    # X answers with an error page right after the deadline; the post itself is fine
    direct_vm.mock_web(r".*x\.com/cryptoanna/status/.*", {"status": 503, "body": "Something went wrong. Try reloading."})
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = sponsor
    with direct_vm.expect_revert("@cryptoanna is not on the evidence page"):
        with_evidence.settle("c1")
    assert with_evidence.get_campaign("c1")["status"] == "open"
    assert transfers.items == []

    # later, inside the window, the post loads again and the KOL is paid
    direct_vm.clear_mocks()
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, True, QUOTE)
    direct_vm.warp(JUST_BEFORE_WINDOW_END)
    with_evidence.settle("c1")
    assert with_evidence.get_campaign("c1")["status"] == "paid"
    assert transfers.items == [(addr_bytes(kol), AMOUNT)]


def test_error_page_that_never_clears_is_refunded_once_the_window_closes(direct_vm, with_evidence, sponsor, transfers):
    direct_vm.mock_web(r".*x\.com/cryptoanna/status/.*", {"status": 500, "body": "Internal Server Error"})
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = sponsor
    with direct_vm.expect_revert("@cryptoanna is not on the evidence page"):
        with_evidence.settle("c1")
    with direct_vm.expect_revert("Evidence was submitted"):
        with_evidence.refund_expired("c1")
    direct_vm.warp(WINDOW_END)
    with direct_vm.expect_revert("Settlement window has closed"):
        with_evidence.settle("c1")
    with_evidence.refund_expired("c1")
    assert with_evidence.get_campaign("c1")["status"] == "refunded"
    assert transfers.items == [(addr_bytes(sponsor), AMOUNT)]


def test_unusable_model_output_is_refunded_once_the_window_closes(direct_vm, with_evidence, sponsor, transfers):
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, "maybe", QUOTE)  # adjudication keeps failing
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = sponsor
    with direct_vm.expect_revert("'delivered' is not a boolean"):
        with_evidence.settle("c1")
    direct_vm.warp(WINDOW_END)
    with_evidence.refund_expired("c1")
    assert with_evidence.get_campaign("c1")["status"] == "refunded"
    assert transfers.items == [(addr_bytes(sponsor), AMOUNT)]


def test_refunded_campaign_cannot_pay_twice(direct_vm, with_evidence, sponsor, kol, transfers):
    direct_vm.warp(WINDOW_END)
    direct_vm.sender = sponsor
    with_evidence.refund_expired("c1")

    # the closed campaign moves no more money, whoever asks (strict mocks: no page or model call happens)
    direct_vm.sender = kol
    with direct_vm.expect_revert("Campaign is already refunded"):
        with_evidence.settle("c1")
    with direct_vm.expect_revert("Campaign is already refunded"):
        with_evidence.refund_expired("c1")
    with direct_vm.expect_revert("Campaign is already refunded"):
        with_evidence.submit_evidence("c1", "https://x.com/cryptoanna/status/1865000000000000009")
    assert transfers.items == [(addr_bytes(sponsor), AMOUNT)]
    assert with_evidence.get_summary()["total_held"] == 0


def test_settle_is_closed_after_the_window(direct_vm, with_evidence, kol, transfers):
    direct_vm.warp(WINDOW_END)
    direct_vm.sender = kol
    with direct_vm.expect_revert("Settlement window has closed; call refund_expired"):
        with_evidence.settle("c1")
    assert transfers.items == []


def test_delivered_inside_the_window_still_pays_the_kol(direct_vm, with_evidence, kol, transfers):
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, True, QUOTE)
    direct_vm.warp(JUST_BEFORE_WINDOW_END)
    direct_vm.sender = kol
    with_evidence.settle("c1")
    assert with_evidence.get_campaign("c1")["status"] == "paid"
    assert transfers.items == [(addr_bytes(kol), AMOUNT)]


def test_paid_campaign_cannot_be_refunded_after_the_window(direct_vm, with_evidence, kol, transfers):
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, True, QUOTE)
    direct_vm.sender = kol
    with_evidence.settle("c1")
    direct_vm.warp(WINDOW_END)
    with direct_vm.expect_revert("Campaign is already paid"):
        with_evidence.refund_expired("c1")
    assert transfers.items == [(addr_bytes(kol), AMOUNT)]


def test_custom_window_set_at_deployment(direct_vm, direct_deploy, sponsor, kol, transfers):
    direct_vm.warp(START)
    direct_vm.strict_mocks = True
    judge = direct_deploy(CONTRACT, 24)
    assert judge.get_settings() == {"settle_window_hours": 24}

    direct_vm.sender = sponsor
    direct_vm.value = AMOUNT
    judge.create_campaign("c1", KOL, addr_hex(kol), PROMISE, "2026-12-12T10:00:00Z")
    direct_vm.value = 0
    direct_vm.sender = kol
    judge.submit_evidence("c1", POST_URL)
    assert judge.get_campaign("c1")["settle_until"] == "2026-12-13T10:00:00Z"

    direct_vm.warp("2026-12-13T09:59:59Z")
    with direct_vm.expect_revert("Evidence was submitted"):
        judge.refund_expired("c1")
    direct_vm.warp("2026-12-13T10:00:00Z")
    judge.refund_expired("c1")
    assert judge.get_campaign("c1")["status"] == "refunded"
    assert transfers.items == [(addr_bytes(sponsor), AMOUNT)]


def test_window_too_short_is_rejected(direct_vm, direct_deploy):
    direct_vm.warp(START)
    with direct_vm.expect_revert("Settlement window must be 1-720 hours"):
        direct_deploy(CONTRACT, 0)


def test_window_too_long_is_rejected(direct_vm, direct_deploy):
    direct_vm.warp(START)
    with direct_vm.expect_revert("Settlement window must be 1-720 hours"):
        direct_deploy(CONTRACT, 721)
