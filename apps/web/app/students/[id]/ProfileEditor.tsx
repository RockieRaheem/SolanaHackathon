'use client';

import { FormEvent, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Pencil, X } from 'lucide-react';
import { clientFetch as fetch } from '@/lib/api/client';

const API = '/api/backend';

type Profile = {
  first_name: string;
  middle_name: string | null;
  last_name: string;
  date_of_birth: string | null;
  gender: string;
  learner_identification_number: string | null;
  boarding_status: string;
  nationality: string;
  previous_school: string | null;
  special_needs: string | null;
  guardians: {
    id: string;
    first_name: string;
    last_name: string;
    relationship: string;
    phone: string | null;
    email: string | null;
    is_primary: boolean;
  }[];
};

export default function ProfileEditor({ studentId, profile }: { studentId: string; profile: Profile }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const guardian = profile.guardians.find((item) => item.is_primary);

  if (!guardian) return null;
  const guardianId = guardian.id;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError('');
    const form = new FormData(event.currentTarget);
    const value = (key: string) => String(form.get(key) || '') || null;
    const body = {
      correction_reason: value('correction_reason'),
      first_name: value('first_name'),
      middle_name: value('middle_name'),
      last_name: value('last_name'),
      date_of_birth: value('date_of_birth'),
      gender: value('gender'),
      learner_identification_number: value('lin'),
      boarding_status: value('boarding_status'),
      nationality: value('nationality'),
      previous_school: value('previous_school'),
      special_needs: value('special_needs'),
      guardian_id: guardianId,
      guardian_first_name: value('guardian_first_name'),
      guardian_last_name: value('guardian_last_name'),
      guardian_relationship: value('guardian_relationship'),
      guardian_phone: value('guardian_phone'),
      guardian_email: value('guardian_email'),
    };
    const response = await fetch(`${API}/api/v1/students/${studentId}/profile`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (response.ok) {
      setOpen(false);
      router.refresh();
    } else {
      const result = await response.json();
      setError(result.detail ?? 'Profile correction failed.');
    }
    setSaving(false);
  }

  return <>
    <button className="btn" onClick={() => setOpen(true)}><Pencil size={15} />Correct profile</button>
    {open && <div className="modal-backdrop">
      <section className="modal registration-modal">
        <header>
          <div>
            <h2>Correct learner profile</h2>
            <p>Identity changes require recent two-step verification and leave permanent evidence. Financial history is never changed here.</p>
          </div>
          <button onClick={() => setOpen(false)} aria-label="Close"><X size={20} /></button>
        </header>
        <form className="modal-form" onSubmit={submit}>
          <div className="form-section">
            <h3>Learner</h3>
            <div className="form-grid">
              <label>First name<input name="first_name" required defaultValue={profile.first_name} /></label>
              <label>Middle name<input name="middle_name" defaultValue={profile.middle_name ?? ''} /></label>
              <label>Last name<input name="last_name" required defaultValue={profile.last_name} /></label>
              <label>Date of birth<input name="date_of_birth" type="date" defaultValue={profile.date_of_birth ?? ''} /></label>
              <label>Gender<select name="gender" defaultValue={profile.gender}><option value="female">Female</option><option value="male">Male</option><option value="other">Other</option></select></label>
              <label>LIN<input name="lin" defaultValue={profile.learner_identification_number ?? ''} /></label>
              <label>Residence<select name="boarding_status" defaultValue={profile.boarding_status}><option value="day">Day</option><option value="boarding">Boarding</option><option value="half_boarding">Half boarding</option></select></label>
              <label>Nationality<input name="nationality" required defaultValue={profile.nationality} /></label>
              <label>Previous school<input name="previous_school" defaultValue={profile.previous_school ?? ''} /></label>
              <label>Special needs<input name="special_needs" defaultValue={profile.special_needs ?? ''} /></label>
            </div>
          </div>
          <div className="form-section">
            <h3>Primary guardian</h3>
            <div className="form-grid">
              <label>First name<input name="guardian_first_name" required defaultValue={guardian.first_name} /></label>
              <label>Last name<input name="guardian_last_name" required defaultValue={guardian.last_name} /></label>
              <label>Relationship<select name="guardian_relationship" defaultValue={guardian.relationship}><option value="mother">Mother</option><option value="father">Father</option><option value="guardian">Guardian</option><option value="other">Other</option></select></label>
              <label>Phone<input name="guardian_phone" required defaultValue={guardian.phone ?? ''} /></label>
              <label>Email<input name="guardian_email" type="email" defaultValue={guardian.email ?? ''} /></label>
            </div>
          </div>
          <div className="form-section">
            <h3>Correction evidence</h3>
            <label>Reason for correction<textarea name="correction_reason" required minLength={10} maxLength={500} placeholder="Explain what was incorrect and how the school verified the correct information." /></label>
            <p className="form-hint">The reason, changed field names, previous values and corrected values are retained in the restricted audit record.</p>
          </div>
          {error && <div className="form-error" role="alert">{error}</div>}
          <footer>
            <button type="button" className="btn" onClick={() => setOpen(false)}>Cancel</button>
            <button className="btn primary" disabled={saving}>{saving ? 'Saving…' : 'Record correction'}</button>
          </footer>
        </form>
      </section>
    </div>}
  </>;
}
