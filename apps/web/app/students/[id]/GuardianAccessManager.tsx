'use client';

import { FormEvent, useState } from 'react';
import { useRouter } from 'next/navigation';
import { ShieldX, X } from 'lucide-react';
import { clientFetch as fetch } from '@/lib/api/client';

const API = '/api/backend';

type GuardianAccess = {
  link_id: string;
  name: string;
  portal_access_active: boolean;
  can_receive_statements: boolean;
};

export default function GuardianAccessManager({
  studentId,
  guardian,
}: {
  studentId: string;
  guardian: GuardianAccess;
}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const noAccess = !guardian.portal_access_active && !guardian.can_receive_statements;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError('');
    const form = new FormData(event.currentTarget);
    const response = await fetch(
      `${API}/api/v1/students/${studentId}/guardians/${guardian.link_id}/access-revocations`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          scope: String(form.get('scope')),
          reason: String(form.get('reason') || ''),
        }),
      },
    );
    if (response.ok) {
      setOpen(false);
      router.refresh();
    } else {
      const result = await response.json();
      setError(result.detail ?? 'Guardian access could not be revoked.');
    }
    setSaving(false);
  }

  return <>
    <button className="btn" disabled={noAccess} onClick={() => setOpen(true)}>
      <ShieldX size={15} />{noAccess ? 'Access withdrawn' : 'Revoke access'}
    </button>
    {open && <div className="modal-backdrop">
      <section className="modal">
        <header>
          <div>
            <h2>Revoke guardian access</h2>
            <p>Withdraw access for {guardian.name}. This takes effect immediately and leaves permanent evidence.</p>
          </div>
          <button onClick={() => setOpen(false)} aria-label="Close"><X size={20} /></button>
        </header>
        <form className="modal-form" onSubmit={submit}>
          <label>Access to withdraw
            <select name="scope" defaultValue={guardian.portal_access_active && guardian.can_receive_statements ? 'both' : guardian.portal_access_active ? 'portal' : 'statements'}>
              {guardian.portal_access_active && <option value="portal">Guardian portal only</option>}
              {guardian.can_receive_statements && <option value="statements">Statements only</option>}
              {guardian.portal_access_active && guardian.can_receive_statements && <option value="both">Portal and statements</option>}
            </select>
          </label>
          <label>Reason for revocation
            <textarea name="reason" required minLength={10} maxLength={500} placeholder="Record the request, safeguarding decision, or authority used to withdraw access." />
          </label>
          <div className="form-hint">Portal sessions lose their learner link immediately. Restoring portal access requires a fresh verified invitation.</div>
          {error && <div className="form-error" role="alert">{error}</div>}
          <footer>
            <button type="button" className="btn" onClick={() => setOpen(false)}>Cancel</button>
            <button className="btn danger" disabled={saving}>{saving ? 'Revoking…' : 'Revoke access'}</button>
          </footer>
        </form>
      </section>
    </div>}
  </>;
}
