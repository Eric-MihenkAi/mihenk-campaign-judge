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

`scripts/live_studionet.mjs` deployed the contract to Studionet (chain 61999) on 4 Dec 2026 and ran three campaigns with two throwaway accounts and the synthetic evidence pages in `demo/`. Every transaction was accepted with validator agreement (`MAJORITY_AGREE`, execution `SUCCESS`), and the three that move money were finalized.

- Contract: [`0xBdAeac2f8b0334eE18904f82D451E6cA75FD34dc`](https://explorer-studio.genlayer.com/address/0xBdAeac2f8b0334eE18904f82D451E6cA75FD34dc)
- Sponsor: `0x29E781bfE1D2DDe637640bf4D6AF1b9bd91959c5`, KOL wallet: `0xC23e196bFD50bbFb4308Df2eac9d9fB1300570dc`

| Step | Transaction | Result |
|---|---|---|
| Deploy | [`0xcdfafdd2…f9d2d0`](https://explorer-studio.genlayer.com/tx/0xcdfafdd29ebcdf08fda74a3f2957fd45f92391037fd65ce18a14eb0810f9d2d0) | Contract created |
| A `create_campaign` (0.3 GEN) | [`0x3256477c…762fb9`](https://explorer-studio.genlayer.com/tx/0x3256477ce64fd697b5b74c7b1fc1bfbb4e89dec7aa1210a16bc70b6094762fb9) | Open |
| A `submit_evidence` (delivered post) | [`0xd9951911…8a5118`](https://explorer-studio.genlayer.com/tx/0xd99519111c2500eb32eb6f8b5304cda543c59191ff98c244acbac300ce8a5118) | Evidence set |
| A `settle` by the KOL | [`0x91475ad5…267a71`](https://explorer-studio.genlayer.com/tx/0x91475ad51b665595f6afda026c96d884a26f7130a3799db984e8046dc6267a71) | Delivered, paid 0.3 GEN to the KOL; finalized |
| B `create_campaign` (0.2 GEN, 7-minute deadline) | [`0xc269f9a0…92c8d1`](https://explorer-studio.genlayer.com/tx/0xc269f9a0b7a4d508f1f551ee34f5bd4a0b0891263868df2b0b097d65c892c8d1) | Open |
| C `create_campaign` (0.1 GEN, 7-minute deadline) | [`0x680173a2…480894`](https://explorer-studio.genlayer.com/tx/0x680173a21a5db91af7519ad04515642b2809f98cce44694c18f8e3c392480894) | Open |
| B `submit_evidence` (off-topic post) | [`0x510194cc…0873ab`](https://explorer-studio.genlayer.com/tx/0x510194cc032ddf81f08fbbfa80a02f149fdb6dccc85f40c2dfde3515f70873ab) | Evidence set |
| B `settle` by the KOL before the deadline | [`0x418b019f…a5cd3d`](https://explorer-studio.genlayer.com/tx/0x418b019fa31995a78fcae75e6bf6ab27bec49c04f939b24ca19129d696a5cd3d) | Not delivered; campaign stays open |
| B `settle` by the sponsor after the deadline | [`0xb5f2c6ba…bd65d2`](https://explorer-studio.genlayer.com/tx/0xb5f2c6ba5c8834d1bf6e323548177da27de8b7b0de6f69bcaecdc01e58bd65d2) | Not delivered, refunded 0.2 GEN to the sponsor; finalized |
| C `refund_expired` after the deadline | [`0x768b3021…cb598c`](https://explorer-studio.genlayer.com/tx/0x768b30210256ae941860d3123b38a27b12c330b57e8483a5c6a442ab53cb598c) | No evidence, refunded 0.1 GEN to the sponsor; finalized |

Recorded verdicts:

- A: delivered, with the quote "Mihenk AI measures what KOL calls actually did after they were posted, not how many followers a KOL has. Check it out: mihenkai.com".
- B, before the deadline: not delivered. "The post by @mihenk_demo says 'GM everyone. Coffee first, charts later.' but does not mention Mihenk AI measuring what KOL calls actually did, nor does it include the link mihenkai.com."
- B, after the deadline: not delivered, refunded.

After finalization `get_summary()` returned 3 campaigns: 1 paid, 2 refunded, 0 held. The KOL balance rose by about 0.3 GEN after the payout and the sponsor balance by 0.3 GEN minus fees after the two refunds.

Payout messages need a fee allocation for the external message; the script shows how to attach one with `genlayer-js`.

## License

MIT
