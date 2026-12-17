// Live lifecycle run of Mihenk Campaign Judge on GenLayer Studionet.
//
//   npm install genlayer-js
//   node scripts/live_studionet.mjs contracts/mihenk_campaign_judge.py <evidence-base-url> [failing-evidence-url]
//
// Uses two throwaway Studionet accounts (sponsor and KOL) kept in .keys.json (never committed),
// funds them with Studionet test GEN, deploys with a settlement window of WINDOW_HOURS
// (default 1 for this demo; the contract default is 168), then runs the campaigns:
//   A  delivered evidence          -> KOL is paid
//   B  off-topic evidence          -> stays open before the deadline, refunded after it
//   C  no evidence by the deadline -> refunded
//   D  evidence page that always comes back empty (only with failing-evidence-url):
//      settle keeps failing, refund_expired waits for the settlement window,
//      then refunds the sponsor; the closed campaign cannot pay again
//   E  evidence page that shows an error first, then the post (only with FLAKY_URL and FLAKY_FILE,
//      a file this script can write that is served at FLAKY_URL): settle fails on the error page
//      after the deadline without refunding, then pays the KOL once the post loads
// Every transaction hash and the final state are printed as JSON lines.

import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { createAccount, createClient, generatePrivateKey } from "genlayer-js";
import { studionet } from "genlayer-js/chains";
import { encodeAbiParameters } from "viem";

const [contractPath, evidenceBase, failingUrl] = process.argv.slice(2);
const WINDOW_HOURS = Number(process.env.WINDOW_HOURS || 1);
const FLAKY_URL = process.env.FLAKY_URL;
const FLAKY_FILE = process.env.FLAKY_FILE;
const ERROR_PAGE = "Something went wrong. Try reloading.\n";
if (!contractPath || !evidenceBase) {
  console.error("usage: node scripts/live_studionet.mjs <contract.py> <evidence-base-url>");
  process.exit(1);
}

const RPC = "https://studio.genlayer.com/api";
const GEN = 10n ** 18n;
const KEYS = process.env.KEYS_FILE || ".keys.json";
const HANDLE = "@mihenk_demo";
const PROMISE = "Publish a post that says Mihenk AI measures what KOL calls actually did, with the link mihenkai.com.";
const DELIVERED = `${evidenceBase}/delivered-post.txt`;
const OFF_TOPIC = `${evidenceBase}/off-topic-post.txt`;

const log = (obj) => console.log(JSON.stringify({ t: new Date().toISOString(), ...obj }, (_, v) => (typeof v === "bigint" ? v.toString() : v)));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const iso = (ms) => new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");

function loadKeys() {
  if (!existsSync(KEYS)) {
    writeFileSync(KEYS, JSON.stringify({ sponsor: generatePrivateKey(), kol: generatePrivateKey() }), { mode: 0o600 });
  }
  return JSON.parse(readFileSync(KEYS, "utf8"));
}

async function rpc(method, params) {
  const res = await fetch(RPC, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) });
  const body = await res.json();
  if (body.error) throw new Error(`${method}: ${JSON.stringify(body.error)}`);
  return body.result;
}

const balance = async (addr) => BigInt(await rpc("eth_getBalance", [addr, "latest"]));

function summarize(r) {
  const leader = r?.consensus_data?.leader_receipt?.[0] ?? r?.consensusData?.leaderReceipt?.[0];
  return {
    status: r?.statusName ?? r?.status_name ?? r?.status,
    result: r?.resultName ?? r?.result_name ?? r?.result,
    execution: leader?.execution_result ?? leader?.executionResult ?? r?.txExecutionResultName,
  };
}

function contractAddressOf(r) {
  return r?.data?.contract_address ?? r?.txDataDecoded?.contractAddress ?? r?.recipient ?? r?.to_address;
}

const keys = loadKeys();
const sponsor = createAccount(keys.sponsor);
const kol = createAccount(keys.kol);
const asSponsor = createClient({ chain: studionet, account: sponsor });
const asKol = createClient({ chain: studionet, account: kol });
log({ step: "accounts", sponsor: sponsor.address, kol: kol.address });

await rpc("sim_fundAccount", [sponsor.address, Number(2n * GEN)]);
await rpc("sim_fundAccount", [kol.address, Number(GEN / 10n)]);
log({ step: "funded", sponsor_balance: await balance(sponsor.address), kol_balance: await balance(kol.address) });

// ---- deploy
const code = readFileSync(contractPath, "utf8");
const deployFees = await asSponsor.estimateTransactionFees();
const deployHash = await asSponsor.deployContract({ code, args: [WINDOW_HOURS], fees: deployFees });
const deployReceipt = await asSponsor.waitForTransactionReceipt({ hash: deployHash, waitUntil: "decided", interval: 3000, retries: 200 });
const address = contractAddressOf(deployReceipt);
log({ step: "deploy", hash: deployHash, address, window_hours: WINDOW_HOURS, ...summarize(deployReceipt) });
if (!address) {
  log({ step: "deploy-receipt-keys", keys: Object.keys(deployReceipt ?? {}) });
  process.exit(1);
}

const finalTxs = [];

// A payout is an external message (emit_transfer). Its fee comes from an allocation the caller attaches.
const EXT_GAS_LIMIT = 30000n;
const EXT_MAX_GAS_PRICE = 300000000n;
const payoutAllocation = (payee) => [{
  messageType: 0, // External
  recipient: payee,
  budget: EXT_GAS_LIMIT * EXT_MAX_GAS_PRICE,
  feeParams: encodeAbiParameters(
    [{ type: "tuple", components: [{ name: "gasLimit", type: "uint256" }, { name: "maxGasPrice", type: "uint256" }] }],
    [{ gasLimit: EXT_GAS_LIMIT, maxGasPrice: EXT_MAX_GAS_PRICE }],
  ),
}];

async function write(client, account, functionName, args, value = 0n, label = functionName, payee = null) {
  const messageAllocations = payee ? payoutAllocation(payee) : undefined;
  const fees = await client.estimateTransactionFeesForWrite({ account, address, functionName, args, value, messageAllocations });
  const hash = await client.writeContract({ account, address, functionName, args, value, fees });
  const r = await client.waitForTransactionReceipt({ hash, waitUntil: "decided", interval: 3000, retries: 300 });
  log({ step: label, hash, ...summarize(r) });
  return hash;
}

const read = (functionName, args = []) => asSponsor.readContract({ address, functionName, args, jsonSafeReturn: true });

// A call that is expected to fail: log the simulation error, then send it anyway with the
// last good fee estimate so the failure is also recorded on chain.
let lastFees = null;
async function expectFail(client, account, functionName, args, label) {
  try {
    const fees = await client.estimateTransactionFeesForWrite({ account, address, functionName, args, value: 0n });
    lastFees = fees;
    const hash = await client.writeContract({ account, address, functionName, args, value: 0n, fees });
    const r = await client.waitForTransactionReceipt({ hash, waitUntil: "decided", interval: 3000, retries: 300 });
    log({ step: label, expected: "failure", hash, ...summarize(r) });
  } catch (e) {
    log({ step: label, expected: "failure", simulation_error: String(e?.shortMessage || e?.message || e).slice(0, 300) });
  }
}
log({ step: "settings", settings: await read("get_settings") });

const now = Date.now();
const far = iso(now + 2 * 24 * 3600 * 1000);
const soon = iso(now + 7 * 60 * 1000);

// A: delivered -> paid
await write(asSponsor, sponsor, "create_campaign", ["demo-paid", HANDLE, kol.address, PROMISE, far], 3n * GEN / 10n, "A.create");
await write(asKol, kol, "submit_evidence", ["demo-paid", DELIVERED], 0n, "A.submit_evidence");
const kolBefore = await balance(kol.address);
finalTxs.push(await write(asKol, kol, "settle", ["demo-paid"], 0n, "A.settle", kol.address));
log({ step: "A.state", campaign: await read("get_campaign", ["demo-paid"]) });

// B, C and D: short deadline
await write(asSponsor, sponsor, "create_campaign", ["demo-miss", HANDLE, kol.address, PROMISE, soon], 2n * GEN / 10n, "B.create");
await write(asSponsor, sponsor, "create_campaign", ["demo-expired", HANDLE, kol.address, PROMISE, soon], GEN / 10n, "C.create");
await write(asKol, kol, "submit_evidence", ["demo-miss", OFF_TOPIC], 0n, "B.submit_evidence");
await write(asKol, kol, "settle", ["demo-miss"], 0n, "B.settle_early");
log({ step: "B.state_early", campaign: await read("get_campaign", ["demo-miss"]) });
if (failingUrl) {
  await write(asSponsor, sponsor, "create_campaign", ["demo-stuck", HANDLE, kol.address, PROMISE, soon], GEN / 10n, "D.create");
  await write(asKol, kol, "submit_evidence", ["demo-stuck", failingUrl], 0n, "D.submit_evidence");
  await expectFail(asKol, kol, "settle", ["demo-stuck"], "D.settle_early");
  log({ step: "D.state_early", campaign: await read("get_campaign", ["demo-stuck"]) });
}
if (FLAKY_URL && FLAKY_FILE) {
  writeFileSync(FLAKY_FILE, ERROR_PAGE);
  log({ step: "E.page", serving: "error page" });
  await write(asSponsor, sponsor, "create_campaign", ["demo-flaky", HANDLE, kol.address, PROMISE, soon], GEN / 10n, "E.create");
  await write(asKol, kol, "submit_evidence", ["demo-flaky", FLAKY_URL], 0n, "E.submit_evidence");
}

const wait = Date.parse(soon) - Date.now() + 45_000;
log({ step: "waiting_for_deadline", deadline: soon, wait_s: Math.max(0, Math.round(wait / 1000)) });
if (wait > 0) await sleep(wait);

const sponsorBefore = await balance(sponsor.address);
finalTxs.push(await write(asSponsor, sponsor, "settle", ["demo-miss"], 0n, "B.settle_final", sponsor.address));
finalTxs.push(await write(asSponsor, sponsor, "refund_expired", ["demo-expired"], 0n, "C.refund_expired", sponsor.address));

const ids = ["demo-paid", "demo-miss", "demo-expired"];
if (failingUrl) {
  ids.push("demo-stuck");
  await expectFail(asSponsor, sponsor, "settle", ["demo-stuck"], "D.settle_after_deadline");
  await expectFail(asSponsor, sponsor, "refund_expired", ["demo-stuck"], "D.refund_inside_window");
}
if (FLAKY_URL && FLAKY_FILE) {
  ids.push("demo-flaky");
  // the page still shows the error: the sponsor's settle must not refund
  await expectFail(asSponsor, sponsor, "settle", ["demo-flaky"], "E.settle_on_error_page");
  log({ step: "E.state_after_error", campaign: await read("get_campaign", ["demo-flaky"]) });
  // the post loads again: the KOL is paid inside the settlement window. The renderer can keep
  // returning its earlier copy for a while, so retry every 2 minutes until the window nears its end.
  writeFileSync(FLAKY_FILE, await (await fetch(DELIVERED)).text());
  log({ step: "E.page", serving: "delivered post" });
  const eUntil = Date.parse((await read("get_campaign", ["demo-flaky"])).settle_until);
  for (let attempt = 1; ; attempt++) {
    try {
      finalTxs.push(await write(asKol, kol, "settle", ["demo-flaky"], 0n, "E.settle_after_recovery", kol.address));
      break;
    } catch (e) {
      log({ step: "E.retry", attempt, simulation_error: String(e?.details || e?.shortMessage || e?.message || e).slice(0, 200) });
      if (Date.now() + 5 * 60_000 > eUntil) { log({ step: "E.gave_up" }); break; }
      await sleep(2 * 60_000);
    }
  }
  log({ step: "E.state", campaign: await read("get_campaign", ["demo-flaky"]) });
}
if (failingUrl) {
  const until = (await read("get_campaign", ["demo-stuck"])).settle_until;
  const waitD = Date.parse(until) - Date.now() + 45_000;
  log({ step: "waiting_for_settlement_window", settle_until: until, wait_s: Math.max(0, Math.round(waitD / 1000)) });
  if (waitD > 0) await sleep(waitD);
  await expectFail(asSponsor, sponsor, "settle", ["demo-stuck"], "D.settle_after_window");
  finalTxs.push(await write(asSponsor, sponsor, "refund_expired", ["demo-stuck"], 0n, "D.refund_after_window", sponsor.address));
  await expectFail(asKol, kol, "settle", ["demo-stuck"], "D.settle_after_refund");
  await expectFail(asSponsor, sponsor, "refund_expired", ["demo-stuck"], "D.refund_again");
}
if (FLAKY_URL && FLAKY_FILE) {
  await expectFail(asSponsor, sponsor, "refund_expired", ["demo-flaky"], "E.refund_after_payment");
}

for (const id of ids) {
  log({ step: "final_state", campaign: await read("get_campaign", [id]) });
}
log({ step: "summary", summary: await read("get_summary") });

// payouts are applied on finalization
for (const hash of finalTxs) {
  try {
    const r = await asSponsor.waitForTransactionReceipt({ hash, waitUntil: "finalized", interval: 10000, retries: 360 });
    log({ step: "finalized", hash, ...summarize(r) });
  } catch (e) {
    log({ step: "finalize_wait_failed", hash, error: String(e).slice(0, 200) });
  }
}
log({
  step: "balances",
  kol_before_payouts: kolBefore,
  kol_after: await balance(kol.address),
  sponsor_before_refunds: sponsorBefore,
  sponsor_after: await balance(sponsor.address),
});
