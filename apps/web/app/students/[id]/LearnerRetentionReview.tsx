'use client';

import { FormEvent, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { ShieldAlert, ShieldCheck, UserRoundX, X } from 'lucide-react';
import { clientFetch as fetch } from '@/lib/api/client';

const API = '/api/backend';

type Review = {
  status: string;
  review_after: string | null;
  account_balance: string;
  eligible_for_anonymisation_review: boolean;
  blockers: string[];
  automatic_action: boolean;
  policy: { configured: boolean; version?: number };
};

export default function LearnerRetentionReview({
  studentId,
  admissionNo,
  anonymizedAt,
}: {
  studentId: string;
  admissionNo: string;
  anonymizedAt: string | null;
}) {
  const router = useRouter();
  const [review, setReview] = useState<Review | null>(null);
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [completed, setCompleted] = useState(false);

  useEffect(() => {
    void fetch(`${API}/api/v1/data-governance/learners/${studentId}/retention-review`)
      .then(async (response) => response.ok
        ? setReview(await response.json())
        : setError('Retention review could not be loaded.'));
  }, [studentId]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError('');
    const form = new FormData(event.currentTarget);
    const response = await fetch(
      `${API}/api/v1/data-governance/learners/${studentId}/anonymise`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          reason: String(form.get('reason') || ''),
          confirmation_admission_no: String(form.get('admission_no') || ''),
          confirmation_phrase: String(form.get('confirmation_phrase') || ''),
        }),
      },
    );
    if (response.ok) {
      setOpen(false);
      setCompleted(true);
      router.refresh();
    } else {
      const result = await response.json();
      const detail = result.detail;
      setError(typeof detail === 'string' ? detail : detail?.message ?? 'Anonymisation could not be completed.');
    }
    setSaving(false);
  }

  if (anonymizedAt) return <section className="panel"><div className="section-heading"><div><h2>Retention eligibility</h2><p>Live identity was pseudonymised on {new Date(anonymizedAt).toLocaleString()}.</p></div><ShieldCheck size={20} /></div><div className="notice"><strong>Identity sealed</strong><br />Financial ledgers, receipts, audit history and restricted lifecycle evidence remain preserved.</div></section>;

  return <section className="panel">
    <div className="section-heading">
      <div><h2>Retention eligibility</h2><p>Decision support only. No record is deleted or anonymised automatically.</p></div>
      {review?.eligible_for_anonymisation_review ? <ShieldCheck size={20} /> : <ShieldAlert size={20} />}
    </div>
    {completed ? <div className="success-banner">Live identity was pseudonymised. Financial and audit evidence remains preserved.</div> : error && !open ? <div className="form-error">{error}</div> : review === null ? <p>Checking lifecycle controls…</p> : review.eligible_for_anonymisation_review ? <div className="notice"><strong>Eligible for owner review</strong><br />All configured preconditions currently pass. Execution still requires recent two-step verification and exact confirmation.<br /><button className="btn danger" onClick={() => { setError(''); setOpen(true); }}><UserRoundX size={15} />Review anonymisation</button></div> : <div className="attention-list">{review.blockers.map((blocker) => <div className="attention-item" key={blocker}><div><strong>{blocker}</strong></div></div>)}</div>}
    {review?.review_after && <p className="form-hint">Policy review date: {new Date(review.review_after).toLocaleString()} · Policy version {review.policy.version}</p>}
    {open && <div className="modal-backdrop"><section className="modal"><header><div><h2>Pseudonymise learner identity</h2><p>This is irreversible. Live identity and guardian contacts are minimised; financial ledgers, receipts, audit history and restricted correction evidence remain.</p></div><button onClick={() => setOpen(false)} aria-label="Close"><X size={20} /></button></header><form className="modal-form" onSubmit={submit}><label>Decision reason<textarea name="reason" required minLength={20} maxLength={500} placeholder="Record the approved request and why pseudonymisation is now lawful." /></label><label>Type admission number <strong>{admissionNo}</strong><input name="admission_no" required autoComplete="off" /></label><label>Type <strong>ANONYMISE</strong><input name="confirmation_phrase" required pattern="ANONYMISE" autoComplete="off" /></label><div className="notice"><strong>Support history blocks this action.</strong><br />Campaign stories, photos and consent evidence require a separate safeguarding review and are never silently changed here.</div>{error && <div className="form-error" role="alert">{error}</div>}<footer><button type="button" className="btn" onClick={() => setOpen(false)}>Cancel</button><button className="btn danger" disabled={saving}>{saving ? 'Pseudonymising…' : 'Pseudonymise identity'}</button></footer></form></section></div>}
  </section>;
}
