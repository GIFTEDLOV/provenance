/**
 * Submission screenshots, desktop width. Chain + wallet are mocked so the states are reproducible
 * and contain NO personal wallet address, private data or secret env value.
 */

import { test } from "@playwright/test";
import path from "path";
import { mockChain, seedAttempts, seedCache } from "./mocks";

const OUT = path.resolve(__dirname, "../../readme-assets/frontend");
const REPO = "https://github.com/GIFTEDLOV/verifyai";
const NORM = "github.com/giftedlov/verifyai";

const shot = (name: string) => ({ path: path.join(OUT, `${name}.png`), fullPage: true });

const RECENT = [
  { check_id: "4", repo_url: "github.com/giftedlov/genlayer-price-feed", submitter: "0x0", verdict: "ORIGINAL", similarity_score: 0, most_resembles_id: "", most_resembles_url: "", reasoning: "", registered: true, epoch: "" },
  { check_id: "3", repo_url: "github.com/giftedlov/genlayer-social-data", submitter: "0x0", verdict: "ORIGINAL", similarity_score: 0, most_resembles_id: "", most_resembles_url: "", reasoning: "", registered: true, epoch: "" },
  { check_id: "2", repo_url: "github.com/bob/freelance-vault", submitter: "0x0", verdict: "LIKELY_COPY", similarity_score: 910, most_resembles_id: "1", most_resembles_url: "github.com/alice/escrow", reasoning: "", registered: false, epoch: "" },
  { check_id: "1", repo_url: "github.com/erin/escrow-plus", submitter: "0x0", verdict: "DERIVATIVE", similarity_score: 620, most_resembles_id: "1", most_resembles_url: "github.com/alice/escrow", reasoning: "", registered: false, epoch: "" },
];

const PROJECTS = [
  { project_id: "1", repo_url: "github.com/giftedlov/vantadrop", title: "VantaDrop", core_idea: "Confidential token distributions using TokenOps, ERC-7984 and Zama FHE, so allocation amounts stay private until claim.", infrastructure: "A GenLayer intelligent contract paired with Zama's fhEVM for encrypted balances.", key_mechanics: "Claim vouchers are encrypted per recipient; the contract verifies eligibility without revealing the amount to anyone but the claimant.", check_id: "1", registered_epoch: "" },
  { project_id: "2", repo_url: "github.com/giftedlov/cipherwrap", title: "CipherWrap", core_idea: "A confidential wrapper registry that lets any ERC-20 be wrapped into an encrypted, confidentially-transferable form.", infrastructure: "Solidity on Sepolia with the Zama Protocol; a registry contract tracks wrapper deployments.", key_mechanics: "One canonical wrapper per underlying asset, with a registry preventing duplicate or malicious wrappers from being registered.", check_id: "2", registered_epoch: "" },
];

test.use({ viewport: { width: 1440, height: 900 } });

test("home", async ({ page }) => {
  await mockChain(page, "empty");
  await seedCache(page, "recent", RECENT, 1000);
  await seedCache(page, "registryCount", 5, 1000);
  await page.goto("/");
  await page.waitForTimeout(2500);
  await page.screenshot(shot("01-home"));
});

test("analysing", async ({ page }) => {
  await mockChain(page, "empty");
  await seedAttempts(page, {
    [NORM]: {
      repoUrl: REPO,
      normalized: NORM,
      attempts: [{ attempt: 1, txId: "0x7d7a6779036f7e292ad7e3e97929261499db0b1ba431c2fd85953e22f09e0365", submittedAt: Date.now() - 52_000, lifecycle: "leader_analysing", tx: { status: "PROPOSING", result: null, execution: null, votes: [] } }],
    },
  });
  await page.goto("/");
  await page.waitForTimeout(2000);
  await page.screenshot(shot("02-analysing"));
});

test("accepted-original", async ({ page }) => {
  await mockChain(page, "empty");
  await seedAttempts(page, {
    [NORM]: {
      repoUrl: REPO,
      normalized: NORM,
      attempts: [{ attempt: 1, txId: "0x7d7a6779036f7e292ad7e3e97929261499db0b1ba431c2fd85953e22f09e0365", submittedAt: Date.now() - 39_000, elapsedS: 39, lifecycle: "accepted", committed: true, tx: { status: "ACCEPTED", result: "AGREE", execution: "FINISHED_WITH_RETURN", votes: ["AGREE", "AGREE", "AGREE", "TIMEOUT", "AGREE"] } }],
    },
  });
  await seedCache(page, "recent", RECENT, 1000);
  await seedCache(page, "registryCount", 5, 1000);
  await page.goto("/");
  await page.waitForTimeout(2500);
  await page.screenshot(shot("03-accepted-original"));
});

test("retry", async ({ page }) => {
  await mockChain(page, "absent-bytes"); // stored check DEFINITELY absent -> retry authorised
  await seedAttempts(page, {
    [NORM]: {
      repoUrl: REPO,
      normalized: NORM,
      attempts: [{ attempt: 1, txId: "0x0874afba5bb8855e37734e7ed1a4ba166a12c0ab60e16b14eef3e535f59000fa", submittedAt: Date.now() - 30_000, elapsedS: 30, lifecycle: "terminal_failure", tx: { status: "LEADER_TIMEOUT", result: "IDLE", execution: "NOT_VOTED", votes: ["NOT_VOTED", "NOT_VOTED", "NOT_VOTED", "NOT_VOTED", "NOT_VOTED"] } }],
    },
  });
  await page.goto("/");
  await page.waitForTimeout(3000);
  await page.screenshot(shot("06-controlled-retry"));
});

test("outage", async ({ page }) => {
  await mockChain(page, "outage");
  await seedCache(page, "registryPage0", PROJECTS, 420_000);
  await page.goto("/registry");
  await page.waitForTimeout(2500);
  await page.screenshot(shot("07-read-outage"));
});

test("registry", async ({ page }) => {
  await mockChain(page, "outage");
  await seedCache(page, "registryPage0", PROJECTS, 60_000);
  await page.goto("/registry");
  await page.waitForTimeout(2500);
  await page.screenshot(shot("04-registry"));
});

test("about", async ({ page }) => {
  await mockChain(page, "empty");
  await page.goto("/about");
  await page.waitForTimeout(1200);
  await page.screenshot(shot("05-about"));
});
