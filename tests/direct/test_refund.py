"""Refunds when the KOL never submits evidence."""

from conftest import AFTER_DEADLINE, AMOUNT, addr_bytes


def test_refund_after_deadline_without_evidence(direct_vm, funded, sponsor, stranger, transfers):
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = stranger  # anyone can trigger it; the money only goes to the sponsor
    funded.refund_expired("c1")
    c = funded.get_campaign("c1")
    assert c["status"] == "refunded"
    assert c["verdict"] == ""
    assert transfers.items == [(addr_bytes(sponsor), AMOUNT)]
    assert funded.get_summary() == {"campaigns": 1, "total_held": 0, "open": 0, "paid": 0, "refunded": 1}


def test_no_refund_before_deadline(direct_vm, funded, sponsor):
    direct_vm.sender = sponsor
    with direct_vm.expect_revert("Deadline has not passed"):
        funded.refund_expired("c1")


def test_no_refund_when_evidence_waits_for_judgment(direct_vm, with_evidence, sponsor):
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = sponsor
    with direct_vm.expect_revert("Evidence was submitted; call settle"):
        with_evidence.refund_expired("c1")


def test_refund_only_once(direct_vm, funded, sponsor, transfers):
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = sponsor
    funded.refund_expired("c1")
    with direct_vm.expect_revert("Campaign is already refunded"):
        funded.refund_expired("c1")
    assert len(transfers.items) == 1
