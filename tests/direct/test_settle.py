"""Judging evidence and moving the payment."""

from conftest import (
    AFTER_DEADLINE, AMOUNT, PAGE_DELIVERED, PAGE_NO_HANDLE, PAGE_OFF_TOPIC,
    addr_bytes, mock_page, mock_verdict,
)

QUOTE = "Check it out: mihenkai.com"


def test_delivered_pays_kol(direct_vm, with_evidence, kol, transfers):
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, True, QUOTE)
    direct_vm.sender = kol
    with_evidence.settle("c1")

    c = with_evidence.get_campaign("c1")
    assert c["status"] == "paid"
    assert c["verdict"] == "delivered"
    assert c["quote"] == QUOTE
    assert c["judgments"] == 1
    assert c["closed_at"] == "2026-12-05T10:00:00Z"
    assert transfers.items == [(addr_bytes(kol), AMOUNT)]
    assert with_evidence.get_summary()["total_held"] == 0
    assert with_evidence.get_summary()["paid"] == 1


def test_not_delivered_before_deadline_stays_open(direct_vm, with_evidence, kol, transfers):
    mock_page(direct_vm, PAGE_OFF_TOPIC)
    mock_verdict(direct_vm, False, reasoning="The post does not mention Mihenk AI.")
    direct_vm.sender = kol
    with_evidence.settle("c1")

    c = with_evidence.get_campaign("c1")
    assert c["status"] == "open"
    assert c["verdict"] == "not_delivered"
    assert c["reasoning"] == "The post does not mention Mihenk AI."
    assert c["judgments"] == 1
    assert transfers.items == []
    assert with_evidence.get_summary()["total_held"] == AMOUNT


def test_kol_can_fix_and_get_paid_before_deadline(direct_vm, with_evidence, kol, transfers):
    mock_page(direct_vm, PAGE_OFF_TOPIC)
    mock_verdict(direct_vm, False)
    direct_vm.sender = kol
    with_evidence.settle("c1")

    direct_vm.clear_mocks()
    with_evidence.submit_evidence("c1", "https://x.com/cryptoanna/status/1865000000000000009")
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, True, QUOTE)
    with_evidence.settle("c1")

    assert with_evidence.get_campaign("c1")["status"] == "paid"
    assert with_evidence.get_campaign("c1")["judgments"] == 2
    assert transfers.items == [(addr_bytes(kol), AMOUNT)]


def test_not_delivered_after_deadline_refunds_sponsor(direct_vm, with_evidence, sponsor, stranger, transfers):
    mock_page(direct_vm, PAGE_OFF_TOPIC)
    mock_verdict(direct_vm, False)
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = stranger  # anyone may ask for the final judgment
    with_evidence.settle("c1")

    c = with_evidence.get_campaign("c1")
    assert c["status"] == "refunded"
    assert c["verdict"] == "not_delivered"
    assert c["closed_at"] == AFTER_DEADLINE
    assert transfers.items == [(addr_bytes(sponsor), AMOUNT)]
    assert with_evidence.get_summary()["refunded"] == 1


def test_delivered_judged_after_deadline_still_pays_kol(direct_vm, with_evidence, kol, stranger, transfers):
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, True, QUOTE)
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = stranger
    with_evidence.settle("c1")
    assert with_evidence.get_campaign("c1")["status"] == "paid"
    assert transfers.items == [(addr_bytes(kol), AMOUNT)]


def test_missing_handle_is_not_a_verdict_without_model(direct_vm, with_evidence, kol, sponsor, transfers):
    # strict mocks: no LLM mock is registered, so a model call would fail the test
    mock_page(direct_vm, PAGE_NO_HANDLE)  # an error page: it does not show the post or its author
    direct_vm.sender = kol
    with direct_vm.expect_revert("@cryptoanna is not on the evidence page"):
        with_evidence.settle("c1")
    # after the deadline the same page cannot close the campaign either
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = sponsor
    with direct_vm.expect_revert("@cryptoanna is not on the evidence page"):
        with_evidence.settle("c1")
    c = with_evidence.get_campaign("c1")
    assert (c["status"], c["verdict"], c["judgments"]) == ("open", "", 0)
    assert transfers.items == []


def test_quote_not_on_page_is_rejected(direct_vm, with_evidence, kol):
    mock_page(direct_vm, PAGE_OFF_TOPIC)
    mock_verdict(direct_vm, True, "Mihenk AI is the best KOL tool")  # invented quote
    direct_vm.sender = kol
    with direct_vm.expect_revert("Supporting quote is not on the page"):
        with_evidence.settle("c1")


def test_delivered_without_quote_is_rejected(direct_vm, with_evidence, kol):
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, True, "")
    direct_vm.sender = kol
    with direct_vm.expect_revert("Delivered without a supporting quote"):
        with_evidence.settle("c1")


def test_string_verdict_is_coerced(direct_vm, with_evidence, kol):
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, "yes", QUOTE)
    direct_vm.sender = kol
    with_evidence.settle("c1")
    assert with_evidence.get_campaign("c1")["status"] == "paid"


def test_unusable_verdict_is_rejected(direct_vm, with_evidence, kol):
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, "maybe", QUOTE)
    direct_vm.sender = kol
    with direct_vm.expect_revert("'delivered' is not a boolean"):
        with_evidence.settle("c1")


def test_quote_matching_ignores_case_quotes_and_spacing(direct_vm, with_evidence, kol):
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, True, "check it   OUT:  MIHENKAI.COM")
    direct_vm.sender = kol
    with_evidence.settle("c1")
    assert with_evidence.get_campaign("c1")["status"] == "paid"


def test_only_kol_settles_before_deadline(direct_vm, with_evidence, sponsor, stranger):
    for who in (sponsor, stranger):
        direct_vm.sender = who
        with direct_vm.expect_revert("Before the deadline only the KOL"):
            with_evidence.settle("c1")


def test_early_judgment_limit(direct_vm, with_evidence, kol):
    mock_page(direct_vm, PAGE_OFF_TOPIC)
    mock_verdict(direct_vm, False)
    direct_vm.sender = kol
    for _ in range(3):
        with_evidence.settle("c1")
    with direct_vm.expect_revert("Early judgment limit reached"):
        with_evidence.settle("c1")
    # after the deadline the final judgment is still possible
    direct_vm.warp(AFTER_DEADLINE)
    with_evidence.settle("c1")
    assert with_evidence.get_campaign("c1")["status"] == "refunded"


def test_settle_needs_evidence(direct_vm, funded, kol):
    direct_vm.sender = kol
    with direct_vm.expect_revert("No evidence submitted yet"):
        funded.settle("c1")


def test_closed_campaign_cannot_move_again(direct_vm, with_evidence, kol):
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, True, QUOTE)
    direct_vm.sender = kol
    with_evidence.settle("c1")
    with direct_vm.expect_revert("Campaign is already paid"):
        with_evidence.settle("c1")
    with direct_vm.expect_revert("Campaign is already paid"):
        with_evidence.submit_evidence("c1", "https://x.com/cryptoanna/status/2")
    direct_vm.warp(AFTER_DEADLINE)
    with direct_vm.expect_revert("Campaign is already paid"):
        with_evidence.refund_expired("c1")


def test_page_load_failure_reverts(direct_vm, with_evidence, kol):
    mock_page(direct_vm, "   ")
    direct_vm.sender = kol
    with direct_vm.expect_revert("Evidence page is empty"):
        with_evidence.settle("c1")
