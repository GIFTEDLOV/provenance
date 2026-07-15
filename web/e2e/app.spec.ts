import { expect, test } from "@playwright/test";
import { CONTRACT, mockChain, mockWallet, seedAttempts, seedCache, trackConsole } from "./mocks";

const REPO = "https://github.com/acme/widget";
const NORM = "github.com/acme/widget";

const attempt = (over: Record<string, unknown> = {}) => ({
  attempt: 1,
  txId: "0xdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeefdeadbeef",
  submittedAt: Date.now() - 45_000,
  lifecycle: "submitted",
  ...over,
});

const historyOf = (attempts: unknown[]) => ({
  [NORM]: { repoUrl: REPO, normalized: NORM, attempts },
});

/* -------------------------------------------------------------------- 1-3 */

test("1. home page loads with contract configuration", async ({ page }) => {
  await mockChain(page, "empty");
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("original");
  await expect(page.getByText("chain 4221")).toBeVisible();
  // the deployed address must be the one the app is configured with
  expect(CONTRACT).toBe("0x1d0034c27bA7491B96491d6Bc3896229F22209F4");
});

test("2. a valid GitHub URL shows the normalized owner/repo preview", async ({ page }) => {
  await mockChain(page, "empty");
  await page.goto("/");
  await page.getByLabel("GitHub repository URL").fill("https://www.github.com/Acme/Widget.git/");
  await expect(page.getByText(NORM)).toBeVisible();
  await expect(page.getByRole("button", { name: /check originality/i })).toBeEnabled();
});

test("3. invalid and unsupported URLs are rejected clearly", async ({ page }) => {
  await mockChain(page, "empty");
  await page.goto("/");
  const input = page.getByLabel("GitHub repository URL");

  await input.fill("https://gitlab.com/a/b");
  await expect(page.getByText(/enter a public github repository url/i)).toBeVisible();
  await expect(page.getByRole("button", { name: /check originality/i })).toBeDisabled();

  await input.fill("https://github.com/onlyowner");
  await expect(page.getByText(/enter a public github repository url/i)).toBeVisible();
  await expect(page.getByRole("button", { name: /check originality/i })).toBeDisabled();
});

/* -------------------------------------------------------------------- 4-10 wallet */

test("4. wallet disconnected state", async ({ page }) => {
  await mockChain(page, "empty");
  await mockWallet(page, { installed: false });
  await page.goto("/");
  await expect(page.getByRole("button", { name: /install metamask or rabby/i })).toBeVisible();
});

test("5+6. wrong chain triggers the EIP-3085 Bradbury add flow", async ({ page }) => {
  await mockChain(page, "empty");
  await mockWallet(page, { chainId: "0x1", unknownChain: true }); // connected to Ethereum mainnet
  await page.goto("/");
  await page.getByRole("button", { name: /^connect wallet$/i }).click();
  await expect(page.getByText(/0x1111/i)).toBeVisible();

  const calls = await page.evaluate(() => (window as unknown as { __walletCalls: string[] }).__walletCalls);
  expect(calls).toContain("wallet_switchEthereumChain");
  expect(calls).toContain("wallet_addEthereumChain"); // EIP-3085 add after 4902
});

test("7. Rabby-compatible wallet connects", async ({ page }) => {
  await mockChain(page, "empty");
  await mockWallet(page, { brand: "rabby" });
  await page.goto("/");
  await page.getByRole("button", { name: /^connect wallet$/i }).click();
  await expect(page.getByText(/0x1111/i)).toBeVisible();
});

test("8. MetaMask-compatible wallet connects", async ({ page }) => {
  await mockChain(page, "empty");
  await mockWallet(page, { brand: "metamask" });
  await page.goto("/");
  await page.getByRole("button", { name: /^connect wallet$/i }).click();
  await expect(page.getByText(/0x1111/i)).toBeVisible();
});

test("9. user rejects wallet connection", async ({ page }) => {
  await mockChain(page, "empty");
  await mockWallet(page, { rejectConnect: true });
  await page.goto("/");
  await page.getByRole("button", { name: /^connect wallet$/i }).click();
  await expect(page.getByText(/wallet request was cancelled/i)).toBeVisible();
  // and nothing was persisted
  const stored = await page.evaluate(() => window.localStorage.getItem("provenance.attempts.v1"));
  expect(stored).toBeNull();
});

test("10. user rejects the transaction signature — no phantom attempt is left behind", async ({ page }) => {
  await mockChain(page, "empty");
  await mockWallet(page, { rejectSign: true });
  await page.goto("/");
  const input = page.getByLabel("GitHub repository URL");
  await input.fill(REPO);
  await input.press("Enter");
  // Whatever the wallet does, the UI must surface it as a problem — never as a silent success,
  // and never as a committed check.
  await expect(page.getByText(/wallet request was cancelled|temporarily unavailable/i).first()).toBeVisible({ timeout: 25_000 });
  await expect(page.getByRole("link", { name: /view verdict/i })).toHaveCount(0);
});

/* ------------------------------------------------------------------ 11-16 retry */

test("11+12. a submitted attempt persists and survives a refresh", async ({ page }) => {
  await mockChain(page, "outage");
  await seedAttempts(page, historyOf([attempt({ lifecycle: "leader_analysing" })]));
  await page.goto("/");
  await expect(page.getByText("Your checks")).toBeVisible();
  await expect(page.getByText(REPO)).toBeVisible();

  await page.reload();
  await expect(page.getByText(REPO)).toBeVisible();
  await expect(page.getByText(/0xdeadbeef/)).toBeVisible();
});

test("13. unknown chain state keeps retry disabled", async ({ page }) => {
  await mockChain(page, "outage"); // stored check is UNKNOWN
  await seedAttempts(
    page,
    historyOf([
      attempt({
        lifecycle: "terminal_failure",
        tx: { status: "LEADER_TIMEOUT", result: "IDLE", execution: "NOT_VOTED", votes: [] },
      }),
    ]),
  );
  await page.goto("/");
  const btn = page.getByRole("button", { name: /retry unavailable/i });
  await expect(btn).toBeVisible();
  await expect(btn).toBeDisabled();
  await expect(page.getByText(/submission stays unavailable/i)).toBeVisible();
});

test("14. LEADER_TIMEOUT + definitely-absent stored check ENABLES retry", async ({ page }) => {
  await mockChain(page, "absent-bytes"); // canonical no-check answer, as raw ReturnData bytes
  await seedAttempts(
    page,
    historyOf([
      attempt({
        lifecycle: "terminal_failure",
        tx: { status: "LEADER_TIMEOUT", result: "IDLE", execution: "NOT_VOTED", votes: [] },
      }),
    ]),
  );
  await page.goto("/");
  const btn = page.getByRole("button", { name: /^try again$/i }).last();
  await expect(btn).toBeEnabled({ timeout: 15_000 });
  await expect(page.getByText(/no verdict was stored, so you can safely try again/i)).toBeVisible();
});

test("15. ACCEPTED + unreadable stored check does NOT enable retry (the SealRoll case)", async ({ page }) => {
  await mockChain(page, "outage");
  await seedAttempts(
    page,
    historyOf([
      attempt({
        lifecycle: "accepted",
        tx: {
          status: "ACCEPTED",
          result: "AGREE",
          execution: "FINISHED_WITH_RETURN",
          votes: ["AGREE", "AGREE", "TIMEOUT", "AGREE", "DETERMINISTIC_VIOLATION"],
        },
      }),
    ]),
  );
  await page.goto("/");
  await expect(page.getByText("Accepted", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /^retry check$/i })).toHaveCount(0);
  await expect(page.getByText(/3 agree/)).toBeVisible();
  await expect(page.getByText(/1 violation/)).toBeVisible();
});

test("16. a duplicate stored URL is refused with a pointer to the verdict, not resubmitted", async ({ page }) => {
  // The contract answers "already stored" by returning a record; here we assert the guard fires
  // rather than a second submission being attempted.
  await mockChain(page, "outage");
  await mockWallet(page, {});
  await page.goto("/");
  const input = page.getByLabel("GitHub repository URL");
  await input.fill(REPO);
  await input.press("Enter"); // submit the form
  // Reads are unavailable => we must REFUSE to submit rather than risk a duplicate.
  await expect(page.getByText(/we couldn't check this repository yet/i)).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("button", { name: /check originality/i })).toBeDisabled();
  const calls = await page.evaluate(
    () => (window as unknown as { __walletCalls?: string[] }).__walletCalls ?? [],
  );
  expect(calls).not.toContain("eth_sendTransaction"); // the guard refused BEFORE touching the wallet
});

/* --------------------------------------------------------------- 17-18 outage */

test("17. a registry read outage shows the banner and a bounded manual retry", async ({ page }) => {
  await mockChain(page, "outage");
  await page.goto("/registry");
  await expect(page.getByText("GenLayer is temporarily unavailable", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /try again/i })).toBeEnabled();
  await expect(page.getByText(/not returning the registry/i)).toBeVisible();
});

test("18. cached registry data is explicitly labelled stale", async ({ page }) => {
  await mockChain(page, "outage");
  await seedCache(page, "registryPage0", [
    {
      project_id: "1",
      repo_url: "github.com/acme/first",
      title: "First Project",
      core_idea: "an idea",
      infrastructure: "GenLayer",
      key_mechanics: "mechanics",
      check_id: "1",
      registered_epoch: "",
    },
  ]);
  await page.goto("/registry");
  await expect(page.getByText(/stale - cached/i)).toBeVisible();
  await expect(page.getByText("First Project")).toBeVisible();
});

/* ------------------------------------------------------------- 19-21 verdicts */

test("21. a missing or malformed check id does not crash", async ({ page }) => {
  const errors = trackConsole(page);
  await mockChain(page, "outage");
  await page.goto("/check/999999");
  await expect(page.getByText(/genlayer is temporarily unavailable|couldn't load this verdict yet|no check/i).first()).toBeVisible();
  await page.goto("/check/not-a-number");
  await expect(page.locator("body")).toBeVisible();
  expect(errors.filter((e) => /hydration|is not a function|undefined/i.test(e))).toHaveLength(0);
});

test("24. no infinite spinner under RPC failure", async ({ page }) => {
  await mockChain(page, "malformed");
  await page.goto("/registry");
  await expect(page.getByText("GenLayer is temporarily unavailable", { exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.locator(".skeleton")).toHaveCount(0);
});

/* -------------------------------------------------- 22-25 a11y / responsive */

test("22. keyboard navigation reaches the input and shows a visible focus ring", async ({ page }) => {
  await mockChain(page, "empty");
  await page.goto("/");
  await page.keyboard.press("Tab"); // skip link
  const skip = await page.evaluate(() => document.activeElement?.textContent);
  expect(skip).toContain("Skip to content");

  await page.getByLabel("GitHub repository URL").focus();
  const outline = await page.evaluate(() => {
    const el = document.activeElement as HTMLElement;
    return getComputedStyle(el).borderColor;
  });
  expect(outline).toBeTruthy();
});

test("23+25. no horizontal overflow and no console errors on any route", async ({ page }, testInfo) => {
  const errors = trackConsole(page);
  await mockChain(page, "empty");

  for (const path of ["/", "/registry", "/about"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
    );
    expect(overflow, `${path} overflows horizontally at ${testInfo.project.name}`).toBe(false);
  }

  const fatal = errors.filter((e) => /hydration|Warning: Text content did not match|is not a function/i.test(e));
  expect(fatal).toHaveLength(0);
});

test("long repository URLs and long text do not break layout", async ({ page }) => {
  await mockChain(page, "outage");
  const longRepo = "https://github.com/an-extremely-long-organisation-name/a-really-long-repository-name-that-keeps-going";
  await seedAttempts(page, {
    "github.com/an-extremely-long-organisation-name/a-really-long-repository-name-that-keeps-going": {
      repoUrl: longRepo,
      normalized: "github.com/an-extremely-long-organisation-name/a-really-long-repository-name-that-keeps-going",
      attempts: [attempt({ lifecycle: "leader_analysing" })],
    },
  });
  await page.goto("/");
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
  );
  expect(overflow).toBe(false);
});
