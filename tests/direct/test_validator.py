"""Replaying the validator side of the judgment."""

from conftest import PAGE_DELIVERED, PAGE_NO_HANDLE, PAGE_OFF_TOPIC, mock_page, mock_verdict

QUOTE = "Check it out: mihenkai.com"


def _settle_delivered(vm, judge, kol):
    mock_page(vm, PAGE_DELIVERED)
    mock_verdict(vm, True, QUOTE)
    vm.sender = kol
    judge.settle("c1")


def test_validator_agrees_on_same_page_and_verdict(direct_vm, with_evidence, kol):
    _settle_delivered(direct_vm, with_evidence, kol)
    assert direct_vm.run_validator() is True


def test_validator_disagrees_when_its_model_disagrees(direct_vm, with_evidence, kol):
    _settle_delivered(direct_vm, with_evidence, kol)
    direct_vm.clear_mocks()
    mock_page(direct_vm, PAGE_DELIVERED)
    mock_verdict(direct_vm, False)
    assert direct_vm.run_validator() is False


def test_validator_rejects_leader_quote_missing_from_its_copy(direct_vm, with_evidence, kol):
    _settle_delivered(direct_vm, with_evidence, kol)
    direct_vm.clear_mocks()
    mock_page(direct_vm, PAGE_OFF_TOPIC)  # the page changed or the leader saw a different one
    assert direct_vm.run_validator() is False


def test_validator_rejects_forged_leader_result(direct_vm, with_evidence, kol):
    _settle_delivered(direct_vm, with_evidence, kol)
    forged = {"delivered": True, "quote": "Mihenk AI paid me well", "reasoning": "x"}
    assert direct_vm.run_validator(leader_result=forged) is False


def test_validator_rejects_malformed_leader_result(direct_vm, with_evidence, kol):
    _settle_delivered(direct_vm, with_evidence, kol)
    assert direct_vm.run_validator(leader_result={"delivered": "yes"}) is False


def test_validator_agrees_on_missing_handle(direct_vm, with_evidence, kol):
    mock_page(direct_vm, PAGE_NO_HANDLE)
    direct_vm.sender = kol
    with_evidence.settle("c1")
    assert direct_vm.run_validator() is True


def test_validator_disagrees_when_leader_errored_but_it_did_not(direct_vm, with_evidence, kol):
    _settle_delivered(direct_vm, with_evidence, kol)
    assert direct_vm.run_validator(leader_error=Exception("[LLM_ERROR] broken output")) is False


def test_validators_agree_on_shared_transient_failure(direct_vm, with_evidence, kol):
    _settle_delivered(direct_vm, with_evidence, kol)
    direct_vm.clear_mocks()
    mock_page(direct_vm, "")  # this validator also cannot load the page
    assert direct_vm.run_validator(leader_error=Exception("[TRANSIENT] Evidence page is empty")) is True
