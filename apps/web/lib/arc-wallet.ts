export const ARC_TESTNET_CHAIN_ID = '0x4cef52';
export const ARC_TESTNET_CHAIN_ID_DECIMAL = 5_042_002;
export const ARC_TESTNET_RPC_URL = 'https://rpc.testnet.arc.io';
export const ARC_TESTNET_EXPLORER_URL = 'https://testnet.arcscan.app';
export const ARC_TESTNET_USDC_ADDRESS = '0x3600000000000000000000000000000000000000';
export const CIRCLE_FAUCET_URL = 'https://faucet.circle.com/';
export const METAMASK_INSTALL_URL = 'https://metamask.io/download/';

export type EthereumRequest = {
  method: string;
  params?: unknown[] | Record<string, unknown>;
};

export type EthereumProvider = {
  isMetaMask?: boolean;
  isBraveWallet?: boolean;
  providers?: EthereumProvider[];
  request: (request: EthereumRequest) => Promise<unknown>;
  on?: (event: string, listener: (...args: unknown[]) => void) => void;
  removeListener?: (event: string, listener: (...args: unknown[]) => void) => void;
};

export type Eip6963ProviderDetail = {
  info: {
    uuid: string;
    name: string;
    icon: string;
    rdns: string;
  };
  provider: EthereumProvider;
};

function providerErrorCode(reason: unknown) {
  if (!reason || typeof reason !== 'object' || !('code' in reason)) return null;
  const value = (reason as { code?: unknown }).code;
  return typeof value === 'number' ? value : null;
}

export function walletError(reason: unknown) {
  const code = providerErrorCode(reason);
  if (code === 4001) return 'The wallet request was cancelled.';
  if (code === -32002) return 'MetaMask already has a request waiting. Open the extension to finish it.';
  if (reason instanceof Error && reason.message) return reason.message;
  return 'MetaMask could not complete the request.';
}

export function isArcTestnet(chainId: string | null) {
  return chainId?.toLowerCase() === ARC_TESTNET_CHAIN_ID;
}

export function shortenEvmAddress(address: string) {
  return address.length > 14 ? address.slice(0, 8) + '…' + address.slice(-6) : address;
}

export function usdcMinorFromDecimal(value: string) {
  if (!/^\d+(?:\.\d{1,6})?$/.test(value)) return null;
  const [whole, fraction = ''] = value.split('.');
  return (BigInt(whole) * 1_000_000n) + BigInt(fraction.padEnd(6, '0'));
}

export function formatUsdcMinor(value: bigint) {
  const whole = value / 1_000_000n;
  const fraction = (value % 1_000_000n).toString().padStart(6, '0').replace(/0+$/, '');
  return fraction ? whole.toString() + '.' + fraction : whole.toString();
}

export function findLegacyMetaMask(injected: EthereumProvider | undefined) {
  if (!injected) return null;
  const candidates = injected.providers?.length ? injected.providers : [injected];
  return candidates.find(provider => provider.isMetaMask && !provider.isBraveWallet) ?? null;
}

export async function switchToArcTestnet(provider: EthereumProvider) {
  try {
    await provider.request({
      method: 'wallet_switchEthereumChain',
      params: [{ chainId: ARC_TESTNET_CHAIN_ID }],
    });
  } catch (reason) {
    if (providerErrorCode(reason) !== 4902) throw reason;
    await provider.request({
      method: 'wallet_addEthereumChain',
      params: [{
        chainId: ARC_TESTNET_CHAIN_ID,
        chainName: 'Arc Testnet',
        nativeCurrency: { name: 'USDC', symbol: 'USDC', decimals: 18 },
        rpcUrls: [ARC_TESTNET_RPC_URL],
        blockExplorerUrls: [ARC_TESTNET_EXPLORER_URL],
      }],
    });
  }
}

export async function readArcUsdcBalance(provider: EthereumProvider, account: string) {
  if (!/^0x[0-9a-fA-F]{40}$/.test(account)) throw new Error('MetaMask returned an invalid account.');
  const data = '0x70a08231' + account.slice(2).toLowerCase().padStart(64, '0');
  const result = await provider.request({
    method: 'eth_call',
    params: [{ to: ARC_TESTNET_USDC_ADDRESS, data }, 'latest'],
  });
  if (typeof result !== 'string' || !/^0x[0-9a-fA-F]+$/.test(result)) {
    throw new Error('Arc Testnet returned an invalid USDC balance.');
  }
  return BigInt(result);
}
