'use client';

import Link from 'next/link';
import { KeyRound, LoaderCircle, ShieldCheck } from 'lucide-react';
import { FormEvent, Suspense, useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { createClient } from '@/lib/supabase/client';
import { safeMfaNext } from '@/lib/mfa';

type Factor = { id:string; friendly_name?:string };

export default function MfaChallengePage() {
  return <Suspense fallback={<main className="mfa-page"><section className="mfa-card"><div className="mfa-loading"><LoaderCircle className="spin"/>Loading secure verification…</div></section></main>}><MfaChallengeContent/></Suspense>;
}

function MfaChallengeContent() {
  const params = useSearchParams();
  const nextPath = safeMfaNext(params.get('next'));
  const [factors,setFactors] = useState<Factor[]>([]);
  const [factorId,setFactorId] = useState('');
  const [loading,setLoading] = useState(true);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');

  useEffect(() => {
    const supabase = createClient();
    supabase.auth.mfa.listFactors().then(({data,error:loadError}) => {
      if(loadError) setError(loadError.message);
      else {
        const verified = data.totp.filter(item => item.status === 'verified');
        setFactors(verified);
        setFactorId(verified[0]?.id ?? '');
      }
      setLoading(false);
    });
  },[]);

  async function verify(event:FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setError('');
    const code = String(new FormData(event.currentTarget).get('code') ?? '').replaceAll(' ','');
    try {
      const supabase = createClient();
      const challenge = await supabase.auth.mfa.challenge({factorId});
      if(challenge.error) throw challenge.error;
      const verified = await supabase.auth.mfa.verify({factorId,challengeId:challenge.data.id,code});
      if(verified.error) throw verified.error;
      window.location.replace(nextPath);
    } catch(reason) {
      setError(reason instanceof Error ? reason.message : 'The verification code could not be confirmed.');
    } finally { setBusy(false); }
  }

  return <main className="mfa-page"><section className="mfa-card">
    <div className="mfa-icon"><ShieldCheck/></div>
    <span className="eyebrow">Protected action</span>
    <h1>Confirm it is really you</h1>
    <p>Enter the current six-digit code from your authenticator app. This protects staff access and irreversible financial controls.</p>
    {error&&<div className="auth-message error" role="alert">{error}</div>}
    {loading?<div className="mfa-loading"><LoaderCircle className="spin"/>Loading your security factors…</div>:factors.length?<form onSubmit={verify}>
      {factors.length>1&&<label>Authenticator<select value={factorId} onChange={event=>setFactorId(event.target.value)}>{factors.map(item=><option key={item.id} value={item.id}>{item.friendly_name||'Authenticator app'}</option>)}</select></label>}
      <label>Verification code<input name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" minLength={6} maxLength={6} required autoFocus placeholder="000000"/></label>
      <button className="btn primary" disabled={busy||!factorId}>{busy?<LoaderCircle className="spin"/>:<KeyRound/>}{busy?'Verifying…':'Verify and continue'}</button>
    </form>:<div className="mfa-empty"><strong>No verified authenticator is enrolled.</strong><span>Set one up before using protected controls.</span><Link className="btn primary" href={`/security?next=${encodeURIComponent(nextPath)}`}>Set up authenticator</Link></div>}
    <Link className="mfa-cancel" href={nextPath}>Cancel and return</Link>
  </section></main>;
}
