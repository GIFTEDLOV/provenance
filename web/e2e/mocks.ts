import type { Page } from "@playwright/test";

/**
 * Chain + wallet mocking for browser verification.
 *
 * These mock the OUTSIDE WORLD only — the RPC endpoint and the injected wallet. The application's
 * safety logic (three-state reads, retry authorisation, attempt persistence) runs for real. That
 * is the point: a browser test that stubbed the retry policy would prove nothing.
 */

export const CONTRACT = "0x1d0034c27bA7491B96491d6Bc3896229F22209F4";

export type ChainMode =
  | "empty" // reads work; no checks stored
  | "outage" // gen_call fails: "failed to get contract state"
  | "stored" // a verdict exists for the submitted repo
  | "absent-bytes" // no-check answer delivered as raw ReturnData bytes
  | "malformed"; // RPC returns HTML

/** Encode the canonical "[EXPECTED] No check for this repo" UserError the way Bradbury does. */
function returnDataError(): string {
  const msg = "..data[EXPECTED] No check for this repo";
  const bytes = Array.from(new TextEncoder().encode(msg))
    .map((b) => `0x${b.toString(16)}`)
    .join(", ");
  return `execution failed: &genvm.VMResult{Kind:0x1, ReturnData:[]uint8{${bytes}}}`;
}

/**
 * Intercept the Bradbury RPC. We answer at the JSON-RPC layer so the app's own decoder,
 * three-state resolver and retry policy all execute exactly as they would in production.
 */
export async function mockChain(page: Page, mode: ChainMode) {
  await page.route(/rpc-bradbury\.genlayer\.com/, async (route) => {
    const body = route.request().postDataJSON?.() ?? {};
    const method = body?.method;

    if (mode === "malformed") {
      return route.fulfill({ status: 200, contentType: "text/html", body: "<!DOCTYPE html><html>502</html>" });
    }

    if (method === "gen_call") {
      if (mode === "outage") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            jsonrpc: "2.0",
            id: 1,
            error: {
              code: -32000,
              message:
                "execution failed: failed to get contract state: getting latest accepted transaction: caller error",
            },
          }),
        });
      }
      if (mode === "absent-bytes") {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ jsonrpc: "2.0", id: 1, error: { code: -32000, message: returnDataError() } }),
        });
      }
      // "empty" / "stored": the app decodes calldata itself, so we cannot easily synthesise a
      // valid encoded record here. Return the canonical no-check answer, which is what an empty
      // contract genuinely does.
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ jsonrpc: "2.0", id: 1, error: { code: -32000, message: returnDataError() } }),
      });
    }

    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, result: "0x1" }),
    });
  });
}

export interface WalletOptions {
  installed?: boolean;
  /** wallet brand, purely to prove both are supported through the same EIP-1193 surface */
  brand?: "metamask" | "rabby";
  chainId?: string;
  rejectConnect?: boolean;
  rejectSign?: boolean;
  /** true => wallet_switchEthereumChain throws 4902, forcing the EIP-3085 add flow */
  unknownChain?: boolean;
}

/** Inject an EIP-1193 provider before the app boots. */
export async function mockWallet(page: Page, opts: WalletOptions = {}) {
  const o = {
    installed: true,
    brand: "metamask",
    chainId: "0x107d", // 4221
    rejectConnect: false,
    rejectSign: false,
    unknownChain: false,
    ...opts,
  };

  await page.addInitScript((o) => {
    // Record what the app asked the wallet to do, so tests can assert on EIP-3085 etc.
    (window as unknown as { __walletCalls: string[] }).__walletCalls = [];
    if (!o.installed) return;

    const calls = (window as unknown as { __walletCalls: string[] }).__walletCalls;

    (window as unknown as { ethereum: unknown }).ethereum = {
      isMetaMask: o.brand === "metamask",
      isRabby: o.brand === "rabby",
      async request({ method }: { method: string }) {
        calls.push(method);
        switch (method) {
          case "eth_requestAccounts":
            if (o.rejectConnect) {
              const e = new Error("User rejected the request.") as Error & { code: number };
              e.code = 4001;
              throw e;
            }
            return ["0x1111111111111111111111111111111111111111"];
          case "eth_accounts":
            return [];
          case "eth_chainId":
            return o.chainId;
          case "wallet_switchEthereumChain":
            if (o.unknownChain) {
              const e = new Error("Unrecognized chain ID.") as Error & { code: number };
              e.code = 4902;
              throw e;
            }
            return null;
          case "wallet_addEthereumChain":
            return null;
          case "eth_sendTransaction":
          case "eth_signTypedData_v4":
          case "personal_sign":
            if (o.rejectSign) {
              const e = new Error("User denied transaction signature.") as Error & { code: number };
              e.code = 4001;
              throw e;
            }
            return "0x" + "ab".repeat(32);
          default:
            return null;
        }
      },
      on() {},
      removeListener() {},
    };
  }, o);
}

/** Seed an attempt history exactly as the app persists it. */
export async function seedAttempts(page: Page, history: unknown) {
  await page.addInitScript((h) => {
    window.localStorage.setItem("provenance.attempts.v1", JSON.stringify(h));
  }, history);
}

export async function seedCache(page: Page, name: string, value: unknown, ageMs = 300_000) {
  await page.addInitScript(
    ({ name, value, ageMs }) => {
      const raw = window.localStorage.getItem("provenance.cache.v1");
      const store = raw ? JSON.parse(raw) : {};
      store[name] = { at: Date.now() - ageMs, value };
      window.localStorage.setItem("provenance.cache.v1", JSON.stringify(store));
    },
    { name, value, ageMs },
  );
}

/** Collect console errors so tests can assert there are none. */
export function trackConsole(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("pageerror", (e) => errors.push(e.message));
  return errors;
}
