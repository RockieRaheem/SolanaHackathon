import { clientFetch as fetch } from '@/lib/api/client';

export type PilotFeature =
  | 'ai'
  | 'bulk_export'
  | 'external_integration'
  | 'outbound_message'
  | 'public_campaign'
  | 'non_devnet_settlement';

export type PilotStatus = {
  restricted: boolean;
  school_id: string;
  blocked_features: PilotFeature[];
};

export async function getPilotStatus(): Promise<PilotStatus> {
  const response = await fetch('/api/backend/api/v1/pilot/status');
  const body = await response.json().catch(() => null) as PilotStatus | { detail?: string } | null;
  if (!response.ok) {
    throw new Error(body && 'detail' in body ? body.detail : 'Pilot safeguards could not be loaded.');
  }
  return body as PilotStatus;
}

export function pilotBlocks(status: PilotStatus | null, feature: PilotFeature): boolean {
  return Boolean(status?.restricted && status.blocked_features.includes(feature));
}
