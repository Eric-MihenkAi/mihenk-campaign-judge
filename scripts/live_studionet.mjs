// Live lifecycle run of Mihenk Campaign Judge on GenLayer Studionet.
//
//   npm install genlayer-js
//   node scripts/live_studionet.mjs contracts/mihenk_campaign_judge.py <evidence-base-url>
//
// Uses two throwaway Studionet accounts (sponsor and KOL) kept in .keys.json (never committed),
// funds them with Studionet test GEN, then runs three campaigns:
//   A  delivered evidence          -> KOL is paid
//   B  off-topic evidence          -> stays open before the deadline, refunded after it
//   C  no evidence by the deadline -> refunded
// Every transaction hash and the final state are printed as JSON lines.

import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { createAccount, createClient, generatePrivateKey } from "genlayer-js";
import { studionet } from "genlayer-js/chains";
import { encodeAbiParameters } from "viem";

const [contractPath, evidenceBase] = process.argv.slice(2);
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
const deployHash = await asSponsor.deployContract({ code, args: [], fees: deployFees });
const deployReceipt = await asSponsor.waitForTransactionReceipt({ hash: deployHash, waitUntil: "decided", interval: 3000, retries: 200 });
const address = contractAddressOf(deployReceipt);
log({ step: "deploy", hash: deployHash, address, ...summarize(deployReceipt) });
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

const now = Date.now();
const far = iso(now + 2 * 24 * 3600 * 1000);
const soon = iso(now + 7 * 60 * 1000);

// A: delivered -> paid
await write(asSponsor, sponsor, "create_campaign", ["demo-paid", HANDLE, kol.address, PROMISE, far], 3n * GEN / 10n, "A.create");
await write(asKol, kol, "submit_evidence", ["demo-paid", DELIVERED], 0n, "A.submit_evidence");
const kolBefore = await balance(kol.address);
finalTxs.push(await write(asKol, kol, "settle", ["demo-paid"], 0n, "A.settle", kol.address));
log({ step: "A.state", campaign: await read("get_campaign", ["demo-paid"]) });

// B and C: short deadline
await write(asSponsor, sponsor, "create_campaign", ["demo-miss", HANDLE, kol.address, PROMISE, soon], 2n * GEN / 10n, "B.create");
await write(asSponsor, sponsor, "create_campaign", ["demo-expired", HANDLE, kol.address, PROMISE, soon], GEN / 10n, "C.create");
await write(asKol, kol, "submit_evidence", ["demo-miss", OFF_TOPIC], 0n, "B.submit_evidence");
await write(asKol, kol, "settle", ["demo-miss"], 0n, "B.settle_early");
log({ step: "B.state_early", campaign: await read("get_campaign", ["demo-miss"]) });

const wait = Date.parse(soon) - Date.now() + 45_000;
log({ step: "waiting_for_deadline", deadline: soon, wait_s: Math.max(0, Math.round(wait / 1000)) });
if (wait > 0) await sleep(wait);

const sponsorBefore = await balance(sponsor.address);
finalTxs.push(await write(asSponsor, sponsor, "settle", ["demo-miss"], 0n, "B.settle_final", sponsor.address));
finalTxs.push(await write(asSponsor, sponsor, "refund_expired", ["demo-expired"], 0n, "C.refund_expired", sponsor.address));

for (const id of ["demo-paid", "demo-miss", "demo-expired"]) {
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
  kol_before_A_settle: kolBefore,
  kol_after: await balance(kol.address),
  sponsor_before_refunds: sponsorBefore,
  sponsor_after: await balance(sponsor.address),
});
