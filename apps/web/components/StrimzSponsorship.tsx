'use client';

import { ExternalLink, Repeat2, ShieldCheck } from 'lucide-react';
import { FormEvent, useEffect, useMemo, useRef, useState } from 'react';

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
  const checkoutKey = useRef('');

  useEffect(() => {
    let active = true;
    fetch(`/api/support/campaigns/${encodeURIComponent(code)}`, { cache: 'no-store' })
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

  const destination = useMemo(
    () => campaign?.payment_destinations.find(item => item.channel === 'strimz'),
    [campaign],
  );

  async function createCheckout(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!campaign || !destination) return;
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
        `/api/support/campaigns/${encodeURIComponent(code)}/strimz-sponsorships`,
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
    {!sponsorship ? <form onSubmit={createCheckout}>
      <label>Monthly support (UGX)<input type="number" min="3700" step="1" max={Number(campaign?.remaining_amount || 0)} value={amount} onChange={event => setAmount(event.target.value)} required/><small>Converted once into a fixed monthly USDC plan using the server&apos;s disclosed test quote.</small></label>
      <label>Name shown to school <span>optional</span><input value={donorName} onChange={event => setDonorName(event.target.value)} placeholder="Anonymous sponsor"/></label>
      <button disabled={busy || !campaign}>{busy ? 'Creating protected checkout…' : 'Create monthly sponsorship'}</button>
    </form> : <div className="strimz-ready">
      <ShieldCheck/>
      <strong>Protected test checkout ready</strong>
      <span>UGX {Number(sponsorship.monthly_amount_ugx).toLocaleString('en-UG')} · {Number(sponsorship.amount_usdc).toLocaleString('en-US', { maximumFractionDigits: 6 })} USDC monthly</span>
      <code>{sponsorship.public_reference}</code>
      <a href={sponsorship.checkout_url}>Continue to Strimz checkout <ExternalLink/></a>
    </div>}
    {error && <div className="strimz-error" role="alert">{error}</div>}
    <footer>Arc testnet demonstration only: no real money is used. Learner identity and school balances remain private and off-chain.</footer>
  </section>;
}
