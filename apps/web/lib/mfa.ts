import type { SupabaseClient } from '@supabase/supabase-js';

export function safeMfaNext(value: string | null, fallback = '/workspace') {
  if (!value || !value.startsWith('/') || value.startsWith('//')) return fallback;
  if (value.includes(String.fromCharCode(92))) return fallback;
  if ([...value].some(character => {
    const code = character.charCodeAt(0);
    return code < 32 || code === 127;
  })) return fallback;
  if (value.startsWith('/login') || value.startsWith('/signup') || value.startsWith('/mfa')) return fallback;
  return value;
}

export async function mfaDestination(client: SupabaseClient, nextPath: string) {
  const { data, error } = await client.auth.mfa.getAuthenticatorAssuranceLevel();
  if (error) throw error;
  return data.currentLevel === 'aal1' && data.nextLevel === 'aal2'
    ? `/mfa/challenge?next=${encodeURIComponent(safeMfaNext(nextPath))}`
    : safeMfaNext(nextPath);
}
