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
| 3 | `settle(campaign_id)` | KOL before the deadline (at most 3 times); anyone after it, until the settlement window closes | Validators judge the evidence. Delivered: the KOL is paid. Not delivered: before the deadline the campaign stays open so the KOL can fix the post; after it the sponsor is refunded. A page without the KOL's handle is not judged at all (see below). |
| 4 | `refund_expired(campaign_id)` | Anyone, after the deadline | No evidence: the sponsor is refunded at once. Evidence submitted: the sponsor is refunded once the settlement window has closed without a verdict (see below). |

Deployment: `__init__(settle_window_hours=168)`, 1 to 720 hours.

Views: `get_campaign(campaign_id)` (includes `settle_until`), `get_campaign_ids()`, `get_summary()`, `get_settings()`.

## Bounded recovery

Submitted evidence can fail to produce a verdict: the page keeps failing to load, comes back empty or as an error page, the model output is unusable, or the validators never agree. Each of those makes `settle` revert, and without a limit the payment could stay locked.

An error page is not a verdict. A page that carries the KOL's post always shows their handle (on X, the author line), so a copy without it is treated as a page that did not load: an error, login or rate-limit page, or the wrong page. `settle` reverts with `[TRANSIENT]` instead of deciding "not delivered", so an outage right after the deadline cannot refund the sponsor for a post that was delivered. The next `settle` inside the window judges the real page.

The contract therefore gives every campaign with evidence a settlement window that ends `settle_window_hours` after the deadline (`settle_until` in `get_campaign`).

- Inside the window, anyone can call `settle` as often as needed; a successful judgment pays or refunds as usual.
- Once the window has closed, `settle` is rejected and `refund_expired` returns the full amount to the sponsor, whoever calls it. The campaign records why it was refunded.
- A closed campaign (paid or refunded) cannot be settled, refunded or given new evidence again, so the payment can never move twice.

The window is fixed at deployment, between 1 and 720 hours, and is the same for every campaign on that contract (`get_settings()`). The default is 168 hours (7 days). The KOL can also ask for up to 3 judgments before the deadline, so a working post is normally paid long before the window matters.

There is no owner, admin or upgrade path. Money leaves the contract only through `settle` and `refund_expired`, to the KOL wallet or to the sponsor recorded at creation, with `emit_transfer` (applied on finalization). No campaign can stay funded past `settle_until`: after it, `refund_expired` always succeeds.

## Consensus design

`settle` runs one `gl.vm.run_nondet` block.

**Leader**

1. Renders the evidence page as text (`gl.nondet.web.render`, capped at 15,000 characters).
2. Deterministic gate: if the KOL handle is not on the page, no model is called and no verdict is stored. The leader raises `[TRANSIENT]`, because the page did not load as the post (an error, login or rate-limit page, or the wrong page).
3. Asks the model for `{"delivered", "quote", "reasoning"}`. The page is wrapped as untrusted data and the prompt tells the model to ignore instructions inside it.
4. Fails closed: a "delivered" verdict must carry a quote, and the quote must appear on the page (case, spacing, curly quotes and dashes normalized). Otherwise the leader raises an `[LLM_ERROR]` and the round rotates instead of storing a guess.

**Validators**

1. Render their own copy of the page.
2. If the leader said "delivered", the leader's quote must be on the validator's copy. A quote the validator cannot find is a disagreement.
3. Run the same assessment independently and agree only if `delivered` matches. A validator whose own copy is unusable (no handle, empty, failed load or unusable model output) disagrees, so another leader tries.

**Errors** are classified so validators can compare failures: `[EXPECTED]` business rules and `[EXTERNAL]` client errors must match exactly, `[TRANSIENT]` page-load failures agree when both sides hit them, and `[LLM_ERROR]` never agrees, which forces rotation.

## State

`Campaign`: `sponsor`, `kol_handle`, `kol_wallet`, `promise`, `deadline` (UTC ISO 8601), `amount` (atto-GEN), `evidence_url`, `status` (`open` / `paid` / `refunded`), `verdict` (latest judgment), `quote`, `reasoning`, `judgments`, `created_at`, `closed_at`.

Contract: `campaigns: TreeMap[str, Campaign]`, `campaign_ids: DynArray[str]`, `total_held: u256`, `settle_window_hours: u256`.

## Limits and known trade-offs

- The judgment uses the page text at settle time. Images and video are not judged. A post deleted after payment is not clawed back.
- Because a page without the KOL's handle is never judged, evidence that points to the wrong page is refunded only when the settlement window closes, not right after the deadline. The sponsor waits up to `settle_window_hours` longer; in exchange a temporary error page cannot cost the KOL a delivered post.
- Before the deadline only the KOL can ask for a judgment, at most 3 times, so a sponsor cannot burn the KOL's attempts and the KOL cannot spam validators.
- Evidence is checked against the KOL handle, not against the wallet. The sponsor chooses which wallet represents the handle when funding the campaign.
- Deadlines are at most 180 days ahead.

## Tests

66 direct-mode tests (`genlayer-test`): creation and input validation, evidence rules, every settle path (paid, open after a miss, refunded after the deadline, paid when judged after the deadline), the deterministic handle gate (no model call, no verdict), quote checks, verdict parsing, refunds, closed campaigns, and validator replays (agreement, a different model verdict, a leader quote missing from the validator's copy, forged and malformed leader results, shared transient failures, an error page on one side only). Native transfers are captured with a call hook and asserted by recipient and amount.

`tests/direct/test_recovery.py` covers the bounded recovery path: an evidence page that cannot be loaded, one that stays empty and model output that stays unusable all keep `settle` failing until the last second of the window, `refund_expired` waits until `settle_until` and then refunds the sponsor in full; after that the campaign cannot be settled, refunded or given evidence again and exactly one transfer was made. It checks that an error page after the deadline (HTTP 503) does not refund the sponsor and that the KOL is paid once the post loads again inside the window, and that an error page that never clears (HTTP 500) is refunded at window end. It also checks that a delivered judgment inside the window still pays the KOL, that a paid campaign cannot be refunded later, a custom 24-hour window, and the 1-720 hour bounds.

```bash
pip install -r requirements-dev.txt
GENVM_VERSION=v0.6.0-rc14 pytest
```

`genvm-lint check contracts/mihenk_campaign_judge.py` passes validation. Its lint step reports E014 on `@gl.storage.allow`, which is a known false positive for v0.4 runners.

## Live run on Studionet

`scripts/live_studionet.mjs` deployed v0.5 (bounded recovery, error pages not judged) to Studionet (chain 61999) on 17 Dec 2026, with a 1-hour settlement window so the whole recovery path fits in one run. It ran five campaigns with two throwaway accounts. Evidence pages: `demo/delivered-post.txt` and `demo/off-topic-post.txt` from this repository; for campaign D a page that always comes back empty (`https://mihenkai.com/genlayer-demo/empty-post.txt`, a zero-byte file); for campaign E a page that first shows an error message and later the delivered post (`https://mihenkai.com/genlayer-demo/flaky-post.txt`). Every transaction below was accepted with validator agreement (`MAJORITY_AGREE`, execution `SUCCESS`), and the five that move money were finalized.

- Contract: [`0x1e40486a54357C01f2DedAC594F42d5d3438AbBd`](https://explorer-studio.genlayer.com/address/0x1e40486a54357C01f2DedAC594F42d5d3438AbBd)
- Sponsor: `0x29E781bfE1D2DDe637640bf4D6AF1b9bd91959c5`, KOL wallet: `0xC23e196bFD50bbFb4308Df2eac9d9fB1300570dc`

| Step | Transaction | Result |
|---|---|---|
| Deploy (settlement window 1 hour) | [`0x4abb0516…5f0239`](https://explorer-studio.genlayer.com/tx/0x4abb05166341eedf295afbcafb4ec7d640271c51f74afe419f41e3ab9b5f0239) | Contract created; `get_settings()` = 1 hour |
| A `create_campaign` (0.3 GEN) | [`0xb6defdcb…c8f03a`](https://explorer-studio.genlayer.com/tx/0xb6defdcbbc1caeef15847c837f368af0df1633555402365f08e513fc9fc8f03a) | Open |
| A `submit_evidence` (delivered post) | [`0xd94e2418…ea0797`](https://explorer-studio.genlayer.com/tx/0xd94e24185d3415dc711e2acbf31630a9a485d1e8e3ec4b1a89747c3936ea0797) | Evidence set |
| A `settle` by the KOL | [`0x4ca0906b…163332`](https://explorer-studio.genlayer.com/tx/0x4ca0906bebad91ec96701db965a25a47912220d21d0b9b7c9d75200c9b163332) | Delivered, paid 0.3 GEN to the KOL; finalized |
| B `create_campaign` (0.2 GEN, deadline 02:16:07 UTC) | [`0x5cd88a72…88d558`](https://explorer-studio.genlayer.com/tx/0x5cd88a72fa126f165f8be450bedfb0822a300244ccd9f8e501b95f47b188d558) | Open |
| C `create_campaign` (0.1 GEN, same deadline) | [`0x97af45a4…28f35b`](https://explorer-studio.genlayer.com/tx/0x97af45a4a4dd70f330b14b1c25aba9a5f1ac8a5029177e65ef6622674328f35b) | Open |
| B `submit_evidence` (off-topic post) | [`0x421ca6f8…d306c0`](https://explorer-studio.genlayer.com/tx/0x421ca6f8559e54496fd2ec6463c350caed20c670b5587f7f4c451cc356d306c0) | Evidence set |
| B `settle` by the KOL before the deadline | [`0xec2a94f6…f443e9`](https://explorer-studio.genlayer.com/tx/0xec2a94f6e60266e5b49e7255cb03eef19ec6532331c25adabf59467986f443e9) | Not delivered; campaign stays open |
| D `create_campaign` (0.1 GEN, same deadline) | [`0xf8fc6d0c…9c8b65`](https://explorer-studio.genlayer.com/tx/0xf8fc6d0c71470cc3a0f67cfd496605e595696d850305942d932da0ba969c8b65) | Open |
| D `submit_evidence` (a page that is always empty) | [`0xa9a7a9bc…68eb51`](https://explorer-studio.genlayer.com/tx/0xa9a7a9bca7d26768f04e47af7ff8c4f1accc5cf2a7aec3d750dde6c19468eb51) | Evidence set; `settle_until` 03:16:07 UTC |
| E `create_campaign` (0.1 GEN, same deadline) | [`0x572c2de4…a7899e`](https://explorer-studio.genlayer.com/tx/0x572c2de4dd8e5df7f93bcc86b38fd4a10171825bdf42bde3de35eafd15a7899e) | Open |
| E `submit_evidence` (a page showing an error message) | [`0xa721096b…2f3bef`](https://explorer-studio.genlayer.com/tx/0xa721096b20440a7a80ba301a24981e2ad4bdd765932bfab96ad353369a2f3bef) | Evidence set |
| B `settle` after the deadline | [`0x72d1b418…b0296a`](https://explorer-studio.genlayer.com/tx/0x72d1b41825a9a96142288946a3a97df72a8a4e81085afc7eda0a7ba652b0296a) | Not delivered, refunded 0.2 GEN to the sponsor; finalized |
| C `refund_expired` after the deadline | [`0xa9fda0de…ef36ee`](https://explorer-studio.genlayer.com/tx/0xa9fda0de0abce4cb68a70a5f12b141fc758a42f8a38a45ecc78e8bd653ef36ee) | No evidence, refunded 0.1 GEN to the sponsor; finalized |
| E `settle` at 02:22 UTC, after the page showed the post again | [`0x95c669c8…ae1b63`](https://explorer-studio.genlayer.com/tx/0x95c669c8e3830ec0618ca47a30cad52c0ab14fb181310aa1ad55648167ae1b63) | Delivered, paid 0.1 GEN to the KOL; finalized |
| D `refund_expired` at 03:16:54 UTC, after the window | [`0x70db6dfc…be6ae3`](https://explorer-studio.genlayer.com/tx/0x70db6dfc2b2219a1cc0f25960333f8c9c70acc94f626fdade7d7e8d76ebe6ae3) | No verdict within the window, refunded 0.1 GEN to the sponsor; finalized |

Campaign E, a temporary error page:

- The page first served only "Something went wrong. Try reloading.", with no handle on it. After the deadline (02:17 UTC) the sponsor's `settle` was rejected; the leader's result in the rejected simulation reads `[TRANSIENT] @mihenk_demo is not on the evidence page; it may not have loaded`. The campaign stayed `open` with its 0.1 GEN and no verdict. Under v0.4 the same call would have closed it as "not delivered" and refunded the sponsor.
- The page then served the delivered post. A retry one second later still got the error page from Studionet's renderer. The script had no retry loop at that point and exited; its remaining steps were sent with the same calls from a resume script, and the retry loop is now part of `live_studionet.mjs`.
- The next `settle`, at 02:22 UTC, judged the post delivered and paid the KOL inside the settlement window.

Campaign D, the evidence page that never yields a verdict:

- `settle` was rejected before the deadline (02:10 UTC), after the deadline (02:22 UTC) and again after the window closed (03:16:53 UTC).
- `refund_expired` was rejected inside the window (02:22 UTC). The campaign stayed `open` with its 0.1 GEN until the window closed.
- The first `refund_expired` after `settle_until` returned the full 0.1 GEN to the sponsor and recorded the reason: "No verdict closed the campaign within the settlement window; the payment returned to the sponsor."
- After that, `settle` and `refund_expired` on D were both rejected, and `refund_expired` on the paid campaign E was rejected: closed campaigns moved no more money.

Studionet rejects these calls in simulation, so the rejected calls have no transaction hash; the exact revert messages are asserted in `tests/direct/test_recovery.py`.

After finalization `get_summary()` returned 5 campaigns: 2 paid, 3 refunded, 0 open, 0 held.

### Earlier run (v0.4, 4 Dec 2026)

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
