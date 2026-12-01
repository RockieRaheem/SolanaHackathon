'use client';

import Link from 'next/link';
import { Bell } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';

import { clientFetch as fetch } from '@/lib/api/client';

export const NOTIFICATIONS_CHANGED_EVENT = 'harambeeone:notifications-changed';

export default function NotificationIndicator({ labelled = false }: { labelled?: boolean }) {
  const [unread, setUnread] = useState(0);

  const load = useCallback(async () => {
    const response = await fetch('/api/backend/api/v1/notifications?limit=100');
    if (!response.ok) return;
    const body = await response.json();
    setUnread(Number(body.unread_count) || 0);
  }, []);

  useEffect(() => {
    void load();
    const refresh = () => void load();
    window.addEventListener(NOTIFICATIONS_CHANGED_EVENT, refresh);
    window.addEventListener('focus', refresh);
    return () => {
      window.removeEventListener(NOTIFICATIONS_CHANGED_EVENT, refresh);
      window.removeEventListener('focus', refresh);
    };
  }, [load]);

  const label = unread ? `Activity inbox, ${unread} unread` : 'Activity inbox';
  return <Link className={`notification-indicator${labelled ? ' labelled' : ''}`} href="/notifications" aria-label={label} title={label}>
    <Bell size={18}/>
    {labelled && <span>Activity</span>}
    {unread > 0 && <b aria-hidden="true">{unread > 99 ? '99+' : unread}</b>}
  </Link>;
}
