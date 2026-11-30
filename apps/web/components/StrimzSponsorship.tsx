'use client';

import { ExternalLink, RefreshCw, Repeat2, ShieldCheck, WalletCards } from 'lucide-react';
import { FormEvent, useEffect, useMemo, useRef, useState } from 'react';

import {
  ARC_TESTNET_EXPLORER_URL,
  CIRCLE_FAUCET_URL,
  METAMASK_INSTALL_URL,
  findLegacyMetaMask,
  formatUsdcMinor,
  isArcTestnet,
  readArcUsdcBalance,
  shortenEvmAddress,
  switchToArcTestnet,
  usdcMinorFromDecimal,
  walletError,
} from '@/lib/arc-wallet';
import type { Eip6963ProviderDetail, EthereumProvider } from '@/lib/arc-wallet';

type Destination = {
  id: string;
  channel: string;
  account_name: string;
  account_reference: string;
};

type Campaign = {
  remaining_amount: string;
  payment_destinations: Destination[];
};

type Sponsorship = {
  public_reference: string;
  status: string;
  monthly_amount_ugx: string;
  amount_usdc: string;
  quote_ugx_per_usdc: string;
  mode: 'test';
  checkout_url: string;
};

export default function StrimzSponsorship({ code }: { code: string }) {
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [amount, setAmount] = useState('');
  const [donorName, setDonorName] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [sponsorship, setSponsorship] = useState<Sponsorship | null>(null);
  const [metaMask, setMetaMask] = useState<EthereumProvider | null>(null);
  const [walletAccount, setWalletAccount] = useState('');
  const [walletChainId, setWalletChainId] = useState<string | null>(null);
  const [walletBalance, setWalletBalance] = useState<bigint | null>(null);
  const [walletBusy, setWalletBusy] = useState(false);
  const [walletMessage, setWalletMessage] = useState('');
  const checkoutKey = useRef('');

  useEffect(() => {
    let active = true;
    fetch('/api/support/campaigns/' + encodeURIComponent(code), { cache: 'no-store' })
      .then(async response => {
        const body = await response.json();
        if (!response.ok) throw new Error(body.detail || 'Campaign could not be loaded.');
        if (active) setCampaign(body);
      })
      .catch(reason => {
        if (active) setError(reason instanceof Error ? reason.message : 'Campaign could not be loaded.');
      });
    return () => { active = false; };
  }, [code]);

  useEffect(() => {
    function acceptProvider(detail: Eip6963ProviderDetail) {
      if (
        detail.info.rdns.toLowerCase().includes('metamask')
        || (detail.provider.isMetaMask && !detail.provider.isBraveWallet)
      ) {
        setMetaMask(current => current ?? detail.provider);
      }
    }
    function announced(event: Event) {
      acceptProvider((event as CustomEvent<Eip6963ProviderDetail>).detail);
    }
    window.addEventListener('eip6963:announceProvider', announced);
    window.dispatchEvent(new Event('eip6963:requestProvider'));
    const injected = (window as Window & { ethereum?: EthereumProvider }).ethereum;
    const legacy = findLegacyMetaMask(injected);
    if (legacy) setMetaMask(current => current ?? legacy);
    return () => window.removeEventListener('eip6963:announceProvider', announced);
  }, []);

  useEffect(() => {
    if (!metaMask) return;
    let active = true;

    async function syncWallet(accountsValue?: unknown, chainValue?: unknown) {
      try {
        const accounts = accountsValue ?? await metaMask!.request({ method: 'eth_accounts' });
        const chainId = chainValue ?? await metaMask!.request({ method: 'eth_chainId' });
        if (!active) return;
        const account = Array.isArray(accounts) && typeof accounts[0] === 'string' ? accounts[0] : '';
        const chain = typeof chainId === 'string' ? chainId : null;
        setWalletAccount(account);
        setWalletChainId(chain);
        setWalletBalance(account && isArcTestnet(chain) ? await readArcUsdcBalance(metaMask!, account) : null);
        setWalletMessage('');
      } catch {
        if (active) setWalletMessage('MetaMask is installed but its Arc Testnet status could not be read.');
      }
    }
    function accountsChanged(value: unknown) {
      setSponsorship(null);
      checkoutKey.current = '';
      void syncWallet(value);
    }
    function chainChanged(value: unknown) {
      setSponsorship(null);
      checkoutKey.current = '';
      void syncWallet(undefined, value);
    }

    metaMask.on?.('accountsChanged', accountsChanged);
    metaMask.on?.('chainChanged', chainChanged);
    void syncWallet();
    return () => {
      active = false;
      metaMask.removeListener?.('accountsChanged', accountsChanged);
      metaMask.removeListener?.('chainChanged', chainChanged);
    };
  }, [metaMask]);

  const destination = useMemo(
    () => campaign?.payment_destinations.find(item => item.channel === 'strimz'),
    [campaign],
  );
  const walletReady = Boolean(walletAccount && isArcTestnet(walletChainId));
  const requiredBalance = sponsorship ? usdcMinorFromDecimal(sponsorship.amount_usdc) : null;
  const hasEnoughBalance = requiredBalance !== null && walletBalance !== null && walletBalance >= requiredBalance;

  async function refreshWallet(provider: EthereumProvider, account: string) {
    const chain = await provider.request({ method: 'eth_chainId' });
    const normalizedChain = typeof chain === 'string' ? chain : null;
    setWalletChainId(normalizedChain);
    setWalletBalance(account && isArcTestnet(normalizedChain) ? await readArcUsdcBalance(provider, account) : null);
  }

  async function connectMetaMask() {
    if (!metaMask) return;
    setWalletBusy(true);
    setWalletMessage('');
    try {
      const accounts = await metaMask.request({ method: 'eth_requestAccounts' });
      const account = Array.isArray(accounts) && typeof accounts[0] === 'string' ? accounts[0] : '';
      if (!account) throw new Error('MetaMask did not return an account.');
      await switchToArcTestnet(metaMask);
      setWalletAccount(account);
      await refreshWallet(metaMask, account);
    } catch (reason) {
      setWalletMessage(walletError(reason));
    } finally {
      setWalletBusy(false);
    }
  }

  async function selectArcTestnet() {
    if (!metaMask || !walletAccount) return;
    setWalletBusy(true);
    setWalletMessage('');
    try {
      await switchToArcTestnet(metaMask);
      await refreshWallet(metaMask, walletAccount);
    } catch (reason) {
      setWalletMessage(walletError(reason));
    } finally {
      setWalletBusy(false);
    }
  }

  async function updateBalance() {
    if (!metaMask || !walletAccount || !isArcTestnet(walletChainId)) return;
    setWalletBusy(true);
    setWalletMessage('');
    try {
      setWalletBalance(await readArcUsdcBalance(metaMask, walletAccount));
    } catch (reason) {
      setWalletMessage(walletError(reason));
    } finally {
      setWalletBusy(false);
    }
  }

  function disconnectMetaMask() {
    setWalletAccount('');
    setWalletChainId(null);
    setWalletBalance(null);
    setWalletMessage('');
    setSponsorship(null);
    checkoutKey.current = '';
  }

  async function createCheckout(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!campaign || !destination) return;
    if (!walletReady) {
      setError('Connect MetaMask on Arc Testnet before creating the recurring checkout.');
      return;
    }
    const monthlyAmount = Number(amount);
    if (!Number.isSafeInteger(monthlyAmount) || monthlyAmount <= 0 || monthlyAmount > Number(campaign.remaining_amount)) {
      setError('Enter a whole UGX amount within the remaining verified obligation.');
      return;
    }
    if (!checkoutKey.current) checkoutKey.current = crypto.randomUUID();
    setBusy(true);
    setError('');
    try {
      const response = await fetch(
        '/api/support/campaigns/' + encodeURIComponent(code) + '/strimz-sponsorships',
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            monthly_amount_ugx: monthlyAmount,
            payment_destination_id: destination.id,
            donor_display_name: donorName.trim() || null,
            idempotency_key: checkoutKey.current,
          }),
        },
      );
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail || 'The Strimz checkout could not be created.');
      setSponsorship(body);
      if (metaMask && walletAccount) await refreshWallet(metaMask, walletAccount);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'The Strimz checkout could not be created.');
    } finally {
      setBusy(false);
    }
  }

  if (!destination) return null;

  return <section className="strimz-sponsorship" aria-labelledby="strimz-title">
    <header>
      <div><Repeat2/><span><small>Recurring rail · Arc testnet</small><h2 id="strimz-title">Monthly school-fee sponsorship</h2></span></div>
      <b>Powered by Strimz</b>
    </header>
    <p>Set up monthly USDC support for this verified school obligation. Strimz handles enrolment and recurring charges; HarambeeOne accepts only signed settlement events that match the exact plan, amount and institution payout wallet.</p>
    <div className="strimz-destination"><ShieldCheck/><span><small>Verified institution payout</small><strong>{destination.account_name}</strong><code>{destination.account_reference}</code></span></div>
    <section className="strimz-wallet" aria-label="Arc Testnet donor wallet">
      <div className="strimz-wallet-heading"><WalletCards/><span><small>Donor-controlled wallet</small><strong>MetaMask · Arc Testnet</strong></span></div>
      {!metaMask ? <div className="strimz-wallet-action">
        <span>Install MetaMask to connect a separate donor wallet. Never use or share the school&apos;s private key.</span>
        <a href={METAMASK_INSTALL_URL} target="_blank" rel="noreferrer">Install MetaMask <ExternalLink/></a>
      </div> : !walletAccount ? <div className="strimz-wallet-action">
        <span>HarambeeOne reads only the selected public address, network and test-USDC balance.</span>
        <button type="button" disabled={walletBusy} onClick={connectMetaMask}>{walletBusy ? 'Connecting…' : 'Connect MetaMask'}</button>
      </div> : <div className="strimz-wallet-connected">
        <div><span>Connected donor</span><code title={walletAccount}>{shortenEvmAddress(walletAccount)}</code></div>
        <div><span>Network</span><strong className={isArcTestnet(walletChainId) ? 'ready' : 'warning'}>{isArcTestnet(walletChainId) ? 'Arc Testnet' : 'Wrong network (' + (walletChainId ?? 'unknown') + ')'}</strong></div>
        <div><span>Test USDC</span><strong>{walletBalance === null ? 'Not available' : formatUsdcMinor(walletBalance)}</strong></div>
        <div className="strimz-wallet-buttons">
          {!isArcTestnet(walletChainId) && <button type="button" disabled={walletBusy} onClick={selectArcTestnet}>Switch to Arc Testnet</button>}
          {isArcTestnet(walletChainId) && <button type="button" disabled={walletBusy} onClick={updateBalance}><RefreshCw/>Refresh balance</button>}
          <button type="button" className="secondary" onClick={disconnectMetaMask}>Disconnect</button>
        </div>
      </div>}
      {walletAccount && isArcTestnet(walletChainId) && <div className="strimz-wallet-help">
        <span>Need test funds? Circle supplies Arc-testnet USDC with no real value.</span>
        <a href={CIRCLE_FAUCET_URL} target="_blank" rel="noreferrer">Open Circle faucet <ExternalLink/></a>
        <a href={ARC_TESTNET_EXPLORER_URL + '/address/' + walletAccount} target="_blank" rel="noreferrer">View wallet <ExternalLink/></a>
      </div>}
      {walletMessage && <div className="strimz-wallet-error" role="alert">{walletMessage}</div>}
    </section>
    {!sponsorship ? <form onSubmit={createCheckout}>
      <label>Monthly support (UGX)<input type="number" min="3700" step="1" max={Number(campaign?.remaining_amount || 0)} value={amount} onChange={event => setAmount(event.target.value)} required/><small>Converted once into a fixed monthly USDC plan using the server&apos;s disclosed test quote.</small></label>
      <label>Name shown to school <span>optional</span><input value={donorName} onChange={event => setDonorName(event.target.value)} placeholder="Anonymous sponsor"/></label>
      <button disabled={busy || !campaign || !walletReady}>{busy ? 'Creating protected checkout…' : walletReady ? 'Create monthly sponsorship' : 'Connect MetaMask to continue'}</button>
    </form> : <div className="strimz-ready">
      <ShieldCheck/>
      <strong>Protected test checkout ready</strong>
      <span>UGX {Number(sponsorship.monthly_amount_ugx).toLocaleString('en-UG')} · {Number(sponsorship.amount_usdc).toLocaleString('en-US', { maximumFractionDigits: 6 })} USDC monthly</span>
      <code>{sponsorship.public_reference}</code>
      {hasEnoughBalance ? <>
        <small>Select this same donor address when Strimz requests the recurring authorization.</small>
        <a href={sponsorship.checkout_url}>Continue to Strimz checkout <ExternalLink/></a>
      </> : walletBalance === null ? <div className="strimz-balance-warning">
        <strong>Balance verification is required</strong>
        <span>Return to the wallet panel and refresh the Arc Testnet balance before continuing.</span>
      </div> : <div className="strimz-balance-warning">
        <strong>More test USDC is required</strong>
        <span>This plan needs {sponsorship.amount_usdc} USDC. Fund this donor wallet from the Circle faucet, then refresh its balance.</span>
      </div>}
    </div>}
    {error && <div className="strimz-error" role="alert">{error}</div>}
    <footer>Arc testnet demonstration only: no real money is used. MetaMask keeps every private key and Strimz requests the recurring authorization on its hosted checkout. Learner identity and school balances remain private and off-chain.</footer>
  </section>;
}
