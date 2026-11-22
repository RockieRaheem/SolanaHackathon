'use client';

import { FormEvent, useCallback, useEffect, useState } from 'react';
import { LockKeyhole, Plus, UnlockKeyhole, X } from 'lucide-react';
import { clientFetch as fetch } from '@/lib/api/client';

const API = '/api/backend';

type LegalHold = {
  id: string;
  category: string;
  reference: string | null;
  reason: string;
  placed_by: string;
  placed_at: string;
  released_by: string | null;
  release_reason: string | null;
  released_at: string | null;
  status: 'active' | 'released';
};

const categoryLabel: Record<string, string> = {
  legal_proceeding: 'Legal proceeding',
  financial_dispute: 'Financial dispute',
  safeguarding: 'Safeguarding',
  regulatory: 'Regulatory request',
  other: 'Other documented basis',
};

export default function LearnerLegalHolds({ studentId }: { studentId: string }) {
  const [holds, setHolds] = useState<LegalHold[]>([]);
  const [loading, setLoading] = useState(true);
  const [mode, setMode] = useState<'place' | 'release' | null>(null);
  const [selected, setSelected] = useState<LegalHold | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    const response = await fetch(`${API}/api/v1/data-governance/learners/${studentId}/legal-holds`);
    if (response.ok) setHolds(await response.json());
    setLoading(false);
  }, [studentId]);

  useEffect(() => { void load(); }, [load]);
  const active = holds.find((hold) => hold.status === 'active');

  function close() {
    setMode(null);
    setSelected(null);
    setError('');
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError('');
    const form = new FormData(event.currentTarget);
    const response = mode === 'place'
      ? await fetch(`${API}/api/v1/data-governance/learners/${studentId}/legal-holds`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            category: String(form.get('category')),
            reference: String(form.get('reference') || '') || null,
            reason: String(form.get('reason') || ''),
          }),
        })
      : await fetch(`${API}/api/v1/data-governance/legal-holds/${selected?.id}/release`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ reason: String(form.get('reason') || '') }),
        });
    if (response.ok) {
      close();
      await load();
    } else {
      const result = await response.json();
      setError(result.detail ?? 'The legal hold could not be updated.');
    }
    setSaving(false);
  }

  return <section className="panel">
    <div className="section-heading">
      <div><h2>Data retention hold</h2><p>A hold blocks anonymisation and scheduled disposal until an owner records its release.</p></div>
      {!loading && (active
        ? <button className="btn" onClick={() => { setSelected(active); setMode('release'); }}><UnlockKeyhole size={15} />Release hold</button>
        : <button className="btn" onClick={() => setMode('place')}><Plus size={15} />Place hold</button>)}
    </div>
    {loading ? <p>Loading legal holds…</p> : active ? <div className="notice">
      <strong><LockKeyhole size={15} /> Active · {categoryLabel[active.category] ?? active.category}</strong><br />
      {active.reason}<br />
      <small>{active.reference ? `Reference: ${active.reference} · ` : ''}Placed {new Date(active.placed_at).toLocaleString()}</small>
    </div> : <div className="empty-state"><strong>No active legal hold</strong><p>Normal retention review rules apply. No data is automatically deleted from this screen.</p></div>}
    {holds.some((hold) => hold.status === 'released') && <details><summary>Released holds ({holds.filter((hold) => hold.status === 'released').length})</summary><div className="attention-list">{holds.filter((hold) => hold.status === 'released').map((hold) => <div className="attention-item" key={hold.id}><div><strong>{categoryLabel[hold.category] ?? hold.category}</strong><small>{hold.reason}<br />Released {hold.released_at ? new Date(hold.released_at).toLocaleString() : ''} · {hold.release_reason}</small></div></div>)}</div></details>}
    {mode && <div className="modal-backdrop"><section className="modal"><header><div><h2>{mode === 'place' ? 'Place legal hold' : 'Release legal hold'}</h2><p>{mode === 'place' ? 'Suspend anonymisation and disposal for this learner.' : 'Release only when the documented basis has ended.'}</p></div><button onClick={close} aria-label="Close"><X size={20} /></button></header><form className="modal-form" onSubmit={submit}>{mode === 'place' && <><label>Basis<select name="category" required><option value="legal_proceeding">Legal proceeding</option><option value="financial_dispute">Financial dispute</option><option value="safeguarding">Safeguarding</option><option value="regulatory">Regulatory request</option><option value="other">Other documented basis</option></select></label><label>Case or authority reference<input name="reference" maxLength={120} /></label></>}<label>{mode === 'place' ? 'Reason and scope' : 'Reason for release'}<textarea name="reason" required minLength={10} maxLength={500} /></label>{error && <div className="form-error" role="alert">{error}</div>}<footer><button type="button" className="btn" onClick={close}>Cancel</button><button className="btn primary" disabled={saving}>{saving ? 'Saving…' : mode === 'place' ? 'Place hold' : 'Release hold'}</button></footer></form></section></div>}
  </section>;
}
