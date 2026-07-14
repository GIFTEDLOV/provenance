/**
 * Wallet connection — MetaMask and Rabby, via EIP-1193 + EIP-3085 network addition.
 * No private key ever exists in this codebase. The user's wallet signs; we only ask.
 */

"use client";

import { CHAIN_ID, EIP3085_PARAMS } from "./genlayer";

interface Eip1193Provider {
  request(args: { method: string; params?: unknown[] }): Promise<unknown>;
  on?(event: string, handler: (...args: never[]) => void): void;
  removeListener?(event: string, handler: (...args: never[]) => void): void;
}

declare global {
  interface Window {
    ethereum?: Eip1193Provider;
  }
}

export function getProvider(): Eip1193Provider | undefined {
  return typeof window !== "undefined" ? window.ethereum : undefined;
}

export function hasWallet(): boolean {
  return Boolean(getProvider());
}

export async function connectWallet(): Promise<string> {
  const provider = getProvider();
  if (!provider) throw new Error("No wallet found. Install MetaMask or Rabby.");

  const accounts = (await provider.request({ method: "eth_requestAccounts" })) as string[];
  if (!accounts?.length) throw new Error("Wallet returned no accounts.");

  await ensureBradbury();
  return accounts[0];
}

/** Switch to Bradbury, adding it via EIP-3085 if the wallet does not know it (error 4902). */
export async function ensureBradbury(): Promise<void> {
  const provider = getProvider();
  if (!provider) throw new Error("No wallet found.");
  const hexChain = `0x${CHAIN_ID.toString(16)}`;

  try {
    await provider.request({ method: "wallet_switchEthereumChain", params: [{ chainId: hexChain }] });
  } catch (err) {
    const code = (err as { code?: number })?.code;
    if (code === 4902 || code === -32603) {
      await provider.request({ method: "wallet_addEthereumChain", params: [EIP3085_PARAMS] });
      return;
    }
    throw err;
  }
}

export async function currentAccount(): Promise<string | null> {
  const provider = getProvider();
  if (!provider) return null;
  try {
    const accounts = (await provider.request({ method: "eth_accounts" })) as string[];
    return accounts?.[0] ?? null;
  } catch {
    return null;
  }
}

export function shortAddress(a: string): string {
  return `${a.slice(0, 6)}…${a.slice(-4)}`;
}
