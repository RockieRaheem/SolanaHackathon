'use client';

import { useEffect, useState } from 'react';
import { ShieldAlert, ShieldCheck } from 'lucide-react';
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

export default function LearnerRetentionReview({ studentId }: { studentId: string }) {
  const [review, setReview] = useState<Review | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    void fetch(`${API}/api/v1/data-governance/learners/${studentId}/retention-review`)
      .then(async (response) => response.ok ? setReview(await response.json()) : setError('Retention review could not be loaded.'));
  }, [studentId]);
  return <section className="panel">
    <div className="section-heading"><div><h2>Retention eligibility</h2><p>Decision support only. No record is deleted or anonymised automatically.</p></div>{review?.eligible_for_anonymisation_review ? <ShieldCheck size={20} /> : <ShieldAlert size={20} />}</div>
    {error ? <div className="form-error">{error}</div> : review === null ? <p>Checking lifecycle controls…</p> : review.eligible_for_anonymisation_review ? <div className="notice"><strong>Eligible for owner review</strong><br />All configured preconditions currently pass. A separate reasoned anonymisation decision is still required.</div> : <div className="attention-list">{review.blockers.map((blocker) => <div className="attention-item" key={blocker}><div><strong>{blocker}</strong></div></div>)}</div>}
    {review?.review_after && <p className="form-hint">Policy review date: {new Date(review.review_after).toLocaleString()} · Policy version {review.policy.version}</p>}
  </section>;
}
