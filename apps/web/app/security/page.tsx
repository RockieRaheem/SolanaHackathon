'use client';

import Image from 'next/image';
import { KeyRound, LoaderCircle, Plus, ShieldCheck, Trash2 } from 'lucide-react';
import { FormEvent, Suspense, useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { PageHeader, SectionHeader, Status } from '@/components/ui';
import { createClient } from '@/lib/supabase/client';
import { safeMfaNext } from '@/lib/mfa';

type Factor = {id:string;friendly_name?:string;status:string;created_at:string};
type Enrollment = {id:string;qrCode:string;secret:string};

export default function SecurityPage(){
  return <Suspense fallback={<div className="mfa-loading"><LoaderCircle className="spin"/>Loading account security…</div>}><SecurityContent/></Suspense>;
}

function SecurityContent(){
  const params=useSearchParams(),nextPath=safeMfaNext(params.get('next'));
  const [factors,setFactors]=useState<Factor[]>([]),[enrollment,setEnrollment]=useState<Enrollment|null>(null);
  const [loading,setLoading]=useState(true),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const load=useCallback(async()=>{setLoading(true);const {data,error:loadError}=await createClient().auth.mfa.listFactors();if(loadError)setError(loadError.message);else setFactors(data.totp);setLoading(false);},[]);
  useEffect(()=>{void load();},[load]);
  async function enroll(){setBusy(true);setError('');setNotice('');const result=await createClient().auth.mfa.enroll({factorType:'totp',friendlyName:`HarambeeOne ${new Date().toLocaleDateString('en-UG')}`});if(result.error)setError(result.error.message);else setEnrollment({id:result.data.id,qrCode:result.data.totp.qr_code,secret:result.data.totp.secret});setBusy(false);}
  async function cancelEnrollment(){if(!enrollment)return;setBusy(true);setError('');const result=await createClient().auth.mfa.unenroll({factorId:enrollment.id});if(result.error)setError(result.error.message);else setEnrollment(null);setBusy(false);}
  async function verify(event:FormEvent<HTMLFormElement>){event.preventDefault();if(!enrollment)return;setBusy(true);setError('');const code=String(new FormData(event.currentTarget).get('code')??'').replaceAll(' ','');try{const client=createClient(),challenge=await client.auth.mfa.challenge({factorId:enrollment.id});if(challenge.error)throw challenge.error;const result=await client.auth.mfa.verify({factorId:enrollment.id,challengeId:challenge.data.id,code});if(result.error)throw result.error;setEnrollment(null);setNotice('Authenticator verified. Protected controls now require this second factor.');await load();if(params.get('next'))window.location.replace(nextPath);}catch(reason){setError(reason instanceof Error?reason.message:'The authenticator could not be verified.');}finally{setBusy(false);}}
  async function remove(item:Factor){if(!window.confirm(item.status==='verified'?'Remove this authenticator? Keep at least one verified factor available for protected controls.':'Remove this unfinished authenticator setup?'))return;setBusy(true);setError('');const client=createClient(),aal=await client.auth.mfa.getAuthenticatorAssuranceLevel();if(aal.error){setError(aal.error.message);setBusy(false);return;}if(item.status==='verified'&&aal.data.currentLevel!=='aal2'){window.location.assign(`/mfa/challenge?next=${encodeURIComponent('/security')}`);return;}const result=await client.auth.mfa.unenroll({factorId:item.id});if(result.error)setError(result.error.message);else{setNotice('Authenticator removed.');await load();}setBusy(false);}
  return <><PageHeader eyebrow="Account · Security" title="Multi-factor authentication" description="Protect staff access, period closing, reversals and other high-impact controls with an authenticator app." actions={!enrollment?<button className="btn primary" disabled={busy} onClick={enroll}><Plus size={16}/>Add authenticator</button>:undefined}/>
    {error&&<div className="form-error page-error" role="alert">{error}</div>}{notice&&<div className="success-banner">{notice}</div>}
    {enrollment&&<section className="panel mfa-enrollment"><SectionHeader title="Verify your authenticator" subtitle="Scan the code, then enter one current six-digit code to finish enrollment."/><div className="mfa-enrollment-body"><Image src={enrollment.qrCode} width={220} height={220} unoptimized alt="Authenticator enrollment QR code"/><div><p>Scan with Google Authenticator, Microsoft Authenticator, Authy, 1Password or another TOTP app.</p><details><summary>Cannot scan the code?</summary><code>{enrollment.secret}</code></details><form onSubmit={verify}><label>Verification code<input name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" minLength={6} maxLength={6} required autoFocus placeholder="000000"/></label><button className="btn primary" disabled={busy}>{busy?<LoaderCircle className="spin"/>:<KeyRound/>}{busy?'Verifying…':'Verify authenticator'}</button><button className="btn" type="button" disabled={busy} onClick={cancelEnrollment}>Cancel setup</button></form></div></div></section>}
    <section className="panel mfa-register"><SectionHeader title="Your authenticators" subtitle="Only verified factors can authorize protected operations."/><div>{factors.map(item=><article key={item.id}><ShieldCheck/><div><strong>{item.friendly_name||'Authenticator app'}</strong><small>Added {new Date(item.created_at).toLocaleString('en-UG')}</small></div><Status tone={item.status==='verified'?'green':'amber'}>{item.status}</Status><button className="text-button danger-link" disabled={busy} onClick={()=>remove(item)}><Trash2 size={14}/>Remove</button></article>)}{!loading&&!factors.length&&<div className="empty-register"><ShieldCheck/><strong>No authenticator enrolled</strong><span>Add one before using protected school and financial controls.</span></div>}{loading&&<div className="mfa-loading"><LoaderCircle className="spin"/>Loading account security…</div>}</div></section>
  </>;
}
