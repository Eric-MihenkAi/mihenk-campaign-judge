"""Creating and funding campaigns."""

from conftest import AMOUNT, DEADLINE, KOL, PROMISE, START, addr_hex


def _create(vm, judge, sender, kol, **over):
    args = {
        "campaign_id": "c1",
        "kol_handle": KOL,
        "kol_wallet": addr_hex(kol),
        "promise": PROMISE,
        "deadline": DEADLINE,
    }
    args.update(over)
    vm.sender = sender
    vm.value = AMOUNT
    try:
        judge.create_campaign(args["campaign_id"], args["kol_handle"], args["kol_wallet"], args["promise"], args["deadline"])
    finally:
        vm.value = 0


def test_create_stores_campaign(direct_vm, judge, sponsor, kol):
    _create(direct_vm, judge, sponsor, kol)
    c = judge.get_campaign("c1")
    assert c["sponsor"] == addr_hex(sponsor)
    assert c["kol_wallet"] == addr_hex(kol)
    assert c["kol_handle"] == KOL
    assert c["promise"] == PROMISE
    assert c["deadline"] == DEADLINE
    assert c["amount"] == AMOUNT
    assert c["status"] == "open"
    assert c["verdict"] == ""
    assert c["evidence_url"] == ""
    assert c["judgments"] == 0
    assert c["created_at"] == START
    assert judge.get_campaign_ids() == ["c1"]
    assert judge.get_summary() == {"campaigns": 1, "total_held": AMOUNT, "open": 1, "paid": 0, "refunded": 0}


def test_deadline_is_normalized_to_utc(direct_vm, judge, sponsor, kol):
    _create(direct_vm, judge, sponsor, kol, deadline="2026-12-12T13:00:00+03:00")
    assert judge.get_campaign("c1")["deadline"] == "2026-12-12T10:00:00Z"


def test_total_held_adds_up(direct_vm, judge, sponsor, kol):
    _create(direct_vm, judge, sponsor, kol)
    _create(direct_vm, judge, sponsor, kol, campaign_id="c2")
    assert judge.get_summary()["total_held"] == 2 * AMOUNT


def test_rejects_zero_value(direct_vm, judge, sponsor, kol):
    direct_vm.sender = sponsor
    direct_vm.value = 0
    with direct_vm.expect_revert("Attach the campaign payment"):
        judge.create_campaign("c1", KOL, addr_hex(kol), PROMISE, DEADLINE)


def test_rejects_bad_id(direct_vm, judge, sponsor, kol):
    with direct_vm.expect_revert("Campaign id must be"):
        _create(direct_vm, judge, sponsor, kol, campaign_id="bad id!")


def test_rejects_duplicate_id(direct_vm, judge, sponsor, kol):
    _create(direct_vm, judge, sponsor, kol)
    with direct_vm.expect_revert("Campaign id already exists"):
        _create(direct_vm, judge, sponsor, kol)


def test_rejects_bad_handle(direct_vm, judge, sponsor, kol):
    with direct_vm.expect_revert("KOL handle must look like @name"):
        _create(direct_vm, judge, sponsor, kol, kol_handle="cryptoanna")


def test_rejects_bad_wallet(direct_vm, judge, sponsor, kol):
    with direct_vm.expect_revert("KOL wallet is not a valid address"):
        _create(direct_vm, judge, sponsor, kol, kol_wallet="0x1234")


def test_rejects_sponsor_as_kol(direct_vm, judge, sponsor, kol):
    with direct_vm.expect_revert("Sponsor and KOL wallet must differ"):
        _create(direct_vm, judge, sponsor, kol, kol_wallet=addr_hex(sponsor))


def test_rejects_empty_promise(direct_vm, judge, sponsor, kol):
    with direct_vm.expect_revert("Promise must be"):
        _create(direct_vm, judge, sponsor, kol, promise="   ")


def test_rejects_long_promise(direct_vm, judge, sponsor, kol):
    with direct_vm.expect_revert("Promise must be"):
        _create(direct_vm, judge, sponsor, kol, promise="x" * 1001)


def test_rejects_deadline_without_timezone(direct_vm, judge, sponsor, kol):
    with direct_vm.expect_revert("Deadline must be ISO 8601"):
        _create(direct_vm, judge, sponsor, kol, deadline="2026-12-12T10:00:00")


def test_rejects_past_deadline(direct_vm, judge, sponsor, kol):
    with direct_vm.expect_revert("Deadline must be in the future"):
        _create(direct_vm, judge, sponsor, kol, deadline="2026-12-01T00:00:00Z")


def test_rejects_far_deadline(direct_vm, judge, sponsor, kol):
    with direct_vm.expect_revert("Deadline must be within 180 days"):
        _create(direct_vm, judge, sponsor, kol, deadline="2027-12-01T00:00:00Z")


def test_unknown_campaign(direct_vm, judge):
    with direct_vm.expect_revert("Campaign not found"):
        judge.get_campaign("nope")
