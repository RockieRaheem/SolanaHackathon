import Link from 'next/link';
import { ArrowLeft, ShieldCheck } from 'lucide-react';
import { PageHeader, SectionHeader } from '@/components/ui';
import { authorizedBackendFetch } from '@/lib/api/server';
import GuardianAccessManager from './GuardianAccessManager';
import LearnerAccount from './LearnerAccount';
import LearnerLegalHolds from './LearnerLegalHolds';
import LearnerRetentionReview from './LearnerRetentionReview';
import ProfileActions from './ProfileActions';
import ProfileEditor from './ProfileEditor';

type Guardian = {
  id: string;
  link_id: string;
  name: string;
  is_primary: boolean;
  relationship: string;
  phone: string | null;
  email: string | null;
  portal_access_active: boolean;
  can_receive_statements: boolean;
};

export default async function StudentProfilePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const response = await authorizedBackendFetch(`/api/v1/students/${id}`).catch(() => null);
  if (!response?.ok) {
    return <div className="page-state">
      <h1>Learner unavailable</h1>
      <p>The finance service could not load this learner account.</p>
      <Link className="btn" href="/students">Back to registry</Link>
    </div>;
  }
  const profile = await response.json();
  const name = [profile.first_name, profile.middle_name, profile.last_name].filter(Boolean).join(' ');
  return <>
    <PageHeader
      eyebrow="Bursar · Learner account"
      title={name}
      description={`${profile.admission_no} · ${profile.status} · ${profile.boarding_status.replace('_', ' ')} learner`}
      actions={<>
        <Link className="btn" href="/students"><ArrowLeft size={15} />Registry</Link>
        {!profile.anonymized_at && <ProfileEditor studentId={id} profile={profile} />}
        {!profile.anonymized_at && <ProfileActions studentId={id} schoolId={profile.school_id} currentStatus={profile.status} />}
      </>}
    />
    <LearnerAccount studentId={id} />
    <LearnerLegalHolds studentId={id} />
    <LearnerRetentionReview studentId={id} admissionNo={profile.admission_no} anonymizedAt={profile.anonymized_at} />
    <section className="panel guardian-register">
      <SectionHeader title="Guardians" subtitle="Authorized family contacts; access can be withdrawn immediately with permanent evidence." />
      <div className="attention-list">
        {profile.guardians.map((guardian: Guardian) => <div className="attention-item" key={guardian.id}>
          <div className="attention-icon blue"><ShieldCheck size={15} /></div>
          <div>
            <strong>{guardian.name}{guardian.is_primary ? ' · Primary' : ''}</strong>
            <small>
              {guardian.relationship} · {guardian.phone || 'No phone'}<br />
              {guardian.email || 'No email'}<br />
              Portal: {guardian.portal_access_active ? 'active' : 'not linked'} · Statements: {guardian.can_receive_statements ? 'allowed' : 'withdrawn'}
            </small>
          </div>
          {!profile.anonymized_at && <GuardianAccessManager studentId={id} guardian={guardian} />}
        </div>)}
      </div>
    </section>
  </>;
}
