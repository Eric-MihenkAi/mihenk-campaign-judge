# Mihenk Campaign Judge

Pay-on-delivery for paid KOL promotions, as a GenLayer Intelligent Contract.

A sponsor funds a campaign for a named KOL with a written promise and a deadline. The KOL submits a link to the post that delivers it. GenLayer validators each open that page, check that the KOL's handle is on it and judge the promise against the page text. The contract pays the KOL only when they agree it was delivered, and returns the payment to the sponsor when the deadline passes without a delivered verdict.

It is built by [Mihenk AI](https://mihenkai.com), which measures crypto KOLs by what their calls actually do. Mihenk Pay already pays creators only for measured results on EVM chains; there, our server checks the result and sends the settlement. Here the check itself runs in GenLayer consensus, so neither side has to trust us.

## Why GenLayer

Whether a promotion was delivered is a judgment about a public web page: did this account post this message, with this link, before the deadline? A normal smart contract cannot read the page, and a single oracle or model would decide alone. On GenLayer every validator fetches its own copy of the page and makes its own judgment, and the payment moves only when they agree.

## Lifecycle

| Step | Method | Who | What happens |
|---|---|---|---|
| 1 | `create_campaign(campaign_id, kol_handle, kol_wallet, promise, deadline)` payable | Sponsor | The attached value is held for the campaign. |
| 2 | `submit_evidence(campaign_id, evidence_url)` | KOL wallet only, before the deadline | Sets or replaces the evidence link. X links must be a post of the KOL's own handle. |
| 3 | `settle(campaign_id)` | KOL before the deadline (at most 3 times); anyone after it | Validators judge the evidence. Delivered: the KOL is paid. Not delivered: before the deadline the campaign stays open so the KOL can fix the post; after it the sponsor is refunded. |
| 4 | `refund_expired(campaign_id)` | Anyone, after the deadline | If no evidence was ever submitted, the sponsor is refunded. |

Views: `get_campaign(campaign_id)`, `get_campaign_ids()`, `get_summary()`.

There is no owner, admin or upgrade path. Money leaves the contract only through `settle` and `refund_expired`, to the KOL wallet or to the sponsor recorded at creation, with `emit_transfer` (applied on finalization).

## Consensus design

`settle` runs one `gl.vm.run_nondet` block.

**Leader**

1. Renders the evidence page as text (`gl.nondet.web.render`, capped at 15,000 characters).
2. Deterministic gate: if the KOL handle is not on the page, the verdict is "not delivered" and no model is called.
3. Asks the model for `{"delivered", "quote", "reasoning"}`. The page is wrapped as untrusted data and the prompt tells the model to ignore instructions inside it.
4. Fails closed: a "delivered" verdict must carry a quote, and the quote must appear on the page (case, spacing, curly quotes and dashes normalized). Otherwise the leader raises an `[LLM_ERROR]` and the round rotates instead of storing a guess.

**Validators**

1. Render their own copy of the page.
2. If the leader said "delivered", the leader's quote must be on the validator's copy. A quote the validator cannot find is a disagreement.
3. Run the same assessment independently and agree only if `delivered` matches.

**Errors** are classified so validators can compare failures: `[EXPECTED]` business rules and `[EXTERNAL]` client errors must match exactly, `[TRANSIENT]` page-load failures agree when both sides hit them, and `[LLM_ERROR]` never agrees, which forces rotation.

## State

`Campaign`: `sponsor`, `kol_handle`, `kol_wallet`, `promise`, `deadline` (UTC ISO 8601), `amount` (atto-GEN), `evidence_url`, `status` (`open` / `paid` / `refunded`), `verdict` (latest judgment), `quote`, `reasoning`, `judgments`, `created_at`, `closed_at`.

Contract: `campaigns: TreeMap[str, Campaign]`, `campaign_ids: DynArray[str]`, `total_held: u256`.

## Limits and known trade-offs

- The judgment uses the page text at settle time. Images and video are not judged. A post deleted after payment is not clawed back.
- Before the deadline only the KOL can ask for a judgment, at most 3 times, so a sponsor cannot burn the KOL's attempts and the KOL cannot spam validators.
- Evidence is checked against the KOL handle, not against the wallet. The sponsor chooses which wallet represents the handle when funding the campaign.
- Deadlines are at most 180 days ahead.

## Tests

51 direct-mode tests (`genlayer-test`): creation and input validation, evidence rules, every settle path (paid, open after a miss, refunded after the deadline, paid when judged after the deadline), the deterministic handle gate (no model call), quote checks, verdict parsing, refunds, closed campaigns, and validator replays (agreement, a different model verdict, a leader quote missing from the validator's copy, forged and malformed leader results, shared transient failures). Native transfers are captured with a call hook and asserted by recipient and amount.

```bash
pip install -r requirements-dev.txt
GENVM_VERSION=v0.6.0-rc14 pytest
```

`genvm-lint check contracts/mihenk_campaign_judge.py` passes validation. Its lint step reports E014 on `@gl.storage.allow`, which is a known false positive for v0.4 runners.

## Live run on Studionet

`scripts/live_studionet.mjs` deploys the contract and runs three campaigns with two throwaway accounts and the synthetic evidence pages in `demo/`.

_Results are added below after the run._

## License

MIT
