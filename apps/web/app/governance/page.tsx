'use client';

import { FormEvent, useEffect, useState } from 'react';
import { History, Scale, ShieldCheck } from 'lucide-react';
import { PageHeader, Status } from '@/components/ui';
import { clientFetch as fetch } from '@/lib/api/client';

const API = '/api/backend';

type RetentionPolicy = {
  configured: boolean;
  version?: number;
  inactive_learner_months?: number;
  policy_reference?: string;
  lawful_basis?: string;
  approved_by?: string;
  approved_at?: string;
};

export default function Governance() {
  const [policy, setPolicy] = useState<RetentionPolicy | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function load() {
    const response = await fetch(`${API}/api/v1/data-governance/retention-policy`);
    if (response.ok) setPolicy(await response.json());
    else setError('The retention policy could not be loaded.');
  }

  useEffect(() => { void load(); }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError('');
    setNotice('');
    const form = new FormData(event.currentTarget);
    const response = await fetch(`${API}/api/v1/data-governance/retention-policy`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        inactive_learner_months: Number(form.get('inactive_learner_months')),
        policy_reference: String(form.get('policy_reference') || ''),
        lawful_basis: String(form.get('lawful_basis') || ''),
      }),
    });
    if (response.ok) {
      setPolicy(await response.json());
      setNotice('A new retention policy version is now active.');
    } else {
      const result = await response.json();
      setError(result.detail ?? 'The retention policy could not be activated.');
    }
    setSaving(false);
  }

  return <>
    <PageHeader
      eyebrow="Data governance · Institutional authority"
      title="Retention policy"
      description="Record the school-approved review period. HarambeeOne never invents a legal period and never deletes learner data automatically."
    />
    <div className="content-grid">
      <section className="panel">
        <div className="section-heading"><div><h2>Active policy</h2><p>Each change creates a new permanent version and requires recent two-step verification.</p></div>{policy?.configured ? <Status tone="success">Version {policy.version}</Status> : <Status tone="warning">Not configured</Status>}</div>
        {policy === null ? <p>Loading policy…</p> : policy.configured ? <div className="policy-box">
          <div className="policy-row"><span>Inactive learner review</span><strong>After {policy.inactive_learner_months} months</strong></div>
          <div className="policy-row"><span>Approved reference</span><strong>{policy.policy_reference}</strong></div>
          <div className="policy-row"><span>Lawful basis</span><strong>{policy.lawful_basis}</strong></div>
          <div className="policy-row"><span>Activated</span><strong>{policy.approved_at ? new Date(policy.approved_at).toLocaleString() : '—'}</strong></div>
        </div> : <div className="notice"><strong>Fail-closed</strong><br />No learner can pass a retention eligibility review until the school activates an approved policy.</div>}
      </section>
      <section className="panel">
        <div className="section-heading"><div><h2>{policy?.configured ? 'Activate revised policy' : 'Activate policy'}</h2><p>Use the reference and basis approved by the school or its legal adviser.</p></div><Scale size={20} /></div>
        <form className="modal-form" onSubmit={submit}>
          <label>Inactive period before review (months)<input name="inactive_learner_months" type="number" min={1} max={240} required defaultValue={policy?.inactive_learner_months ?? ''} placeholder="Use the approved period" /></label>
          <label>Approved policy or authority reference<input name="policy_reference" required minLength={3} maxLength={160} defaultValue={policy?.policy_reference ?? ''} placeholder="Board minute, policy code, or legal advice reference" /></label>
          <label>Documented lawful basis<textarea name="lawful_basis" required minLength={20} maxLength={500} defaultValue={policy?.lawful_basis ?? ''} placeholder="Explain why this period is necessary and who approved it." /></label>
          {error && <div className="form-error" role="alert">{error}</div>}
          {notice && <div className="success-banner" role="status">{notice}</div>}
          <button className="btn primary" disabled={saving}><ShieldCheck size={15} />{saving ? 'Activating…' : 'Activate new version'}</button>
        </form>
      </section>
    </div>
    <section className="panel">
      <div className="section-heading"><div><h2>What the policy does</h2><p>It opens a human review only after every safety condition passes.</p></div><History size={20} /></div>
      <div className="attention-list">
        <div className="attention-item"><div><strong>Blocks active learners</strong><small>Active enrolment is never eligible.</small></div></div>
        <div className="attention-item"><div><strong>Honours legal holds</strong><small>Any active hold suspends lifecycle action regardless of age.</small></div></div>
        <div className="attention-item"><div><strong>Checks financial and portal state</strong><small>Non-zero balances and active guardian access must be resolved first.</small></div></div>
        <div className="attention-item"><div><strong>Preserves accountability evidence</strong><small>Financial ledgers, receipts, audits and policy versions are outside automatic disposal.</small></div></div>
      </div>
    </section>
  </>;
}
