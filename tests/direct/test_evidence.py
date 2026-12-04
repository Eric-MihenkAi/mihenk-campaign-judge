"""Submitting evidence links."""

from conftest import AFTER_DEADLINE, POST_URL


def test_kol_submits_post(direct_vm, funded, kol):
    direct_vm.sender = kol
    funded.submit_evidence("c1", POST_URL)
    assert funded.get_campaign("c1")["evidence_url"] == POST_URL


def test_resubmission_replaces_link(direct_vm, funded, kol):
    direct_vm.sender = kol
    funded.submit_evidence("c1", POST_URL)
    second = "https://x.com/CryptoAnna/status/1865000000000000002"  # handle match is case-insensitive
    funded.submit_evidence("c1", second)
    assert funded.get_campaign("c1")["evidence_url"] == second


def test_non_x_https_link_is_accepted(direct_vm, funded, kol):
    direct_vm.sender = kol
    funded.submit_evidence("c1", "https://www.youtube.com/watch?v=abc123")
    assert funded.get_campaign("c1")["evidence_url"].startswith("https://www.youtube.com/")


def test_only_kol_can_submit(direct_vm, funded, sponsor, stranger):
    for who in (sponsor, stranger):
        direct_vm.sender = who
        with direct_vm.expect_revert("Only the KOL wallet can submit evidence"):
            funded.submit_evidence("c1", POST_URL)


def test_rejects_http_link(direct_vm, funded, kol):
    direct_vm.sender = kol
    with direct_vm.expect_revert("must be an https:// link"):
        funded.submit_evidence("c1", "http://x.com/cryptoanna/status/1")


def test_rejects_post_from_another_account(direct_vm, funded, kol):
    direct_vm.sender = kol
    with direct_vm.expect_revert("belongs to a different account"):
        funded.submit_evidence("c1", "https://x.com/someoneelse/status/1865000000000000001")


def test_rejects_x_link_that_is_not_a_post(direct_vm, funded, kol):
    direct_vm.sender = kol
    with direct_vm.expect_revert("X links must point to a post"):
        funded.submit_evidence("c1", "https://x.com/cryptoanna")


def test_rejects_after_deadline(direct_vm, funded, kol):
    direct_vm.warp(AFTER_DEADLINE)
    direct_vm.sender = kol
    with direct_vm.expect_revert("Deadline has passed"):
        funded.submit_evidence("c1", POST_URL)
