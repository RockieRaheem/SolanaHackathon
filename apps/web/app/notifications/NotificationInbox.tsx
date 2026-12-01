'use client';

import { Bell, CheckCheck, ChevronRight, CircleAlert, FileCheck2, Inbox, ReceiptText, ShieldCheck } from 'lucide-react';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useMemo, useState } from 'react';

import { NOTIFICATIONS_CHANGED_EVENT } from '@/components/NotificationIndicator';
import { clientFetch as fetch } from '@/lib/api/client';

type Notification = {
  id: string;
  event_type: string;
  title: string;
  body: string;
  href: string;
  created_at: string;
  read: boolean;
};

type Filter = 'all' | 'unread';

function safeHref(value: string) {
  return value.startsWith('/') && !value.startsWith('//') ? value : '/notifications';
}

function dateKey(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Earlier';
  const today = new Date();
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  const sameDay = (left: Date, right: Date) => left.getFullYear() === right.getFullYear() && left.getMonth() === right.getMonth() && left.getDate() === right.getDate();
  if (sameDay(date, today)) return 'Today';
  if (sameDay(date, yesterday)) return 'Yesterday';
  return new Intl.DateTimeFormat('en-UG', { dateStyle: 'medium' }).format(date);
}

function EventIcon({ eventType }: { eventType: string }) {
  if (eventType.includes('receipt') || eventType.includes('contribution')) return <ReceiptText/>;
  if (eventType.includes('review') || eventType.includes('consent')) return <ShieldCheck/>;
  if (eventType.includes('outcome') || eventType.includes('attestation')) return <FileCheck2/>;
  return <Bell/>;
}

export default function NotificationInbox() {
  const router = useRouter();
  const [items, setItems] = useState<Notification[]>([]);
  const [filter, setFilter] = useState<Filter>('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const response = await fetch('/api/backend/api/v1/notifications?limit=100', { cache: 'no-store' });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail || 'Activity could not be loaded.');
      setItems(Array.isArray(body.items) ? body.items : []);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Activity could not be loaded.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const unread = items.filter(item => !item.read).length;
  const visible = filter === 'unread' ? items.filter(item => !item.read) : items;
  const groups = useMemo(() => {
    const result = new Map<string, Notification[]>();
    visible.forEach(item => {
      const key = dateKey(item.created_at);
      result.set(key, [...(result.get(key) ?? []), item]);
    });
    return [...result.entries()];
  }, [visible]);

  function broadcastChange() {
    window.dispatchEvent(new Event(NOTIFICATIONS_CHANGED_EVENT));
  }

  async function openItem(item: Notification) {
    if (busy) return;
    setBusy(item.id);
    setError('');
    if (!item.read) {
      const response = await fetch(`/api/backend/api/v1/notifications/${item.id}/read`, { method: 'POST' });
      if (response.ok) {
        setItems(current => current.map(row => row.id === item.id ? { ...row, read: true } : row));
        broadcastChange();
      }
    }
    router.push(safeHref(item.href));
  }

  async function markAll() {
    if (!unread || busy) return;
    setBusy('all');
    setError('');
    const response = await fetch('/api/backend/api/v1/notifications/read-all', { method: 'POST' });
    if (response.ok) {
      setItems(current => current.map(item => ({ ...item, read: true })));
      broadcastChange();
    } else {
      setError('Updates could not be marked as read. Please try again.');
    }
    setBusy('');
  }

  return <section className="activity-inbox" aria-labelledby="activity-title">
    <header className="activity-hero">
      <div><span>School activity</span><h1 id="activity-title">Activity inbox</h1><p>Receipts, campaign reviews and other important events stay here instead of interrupting your daily work.</p></div>
      <div className="activity-summary"><Bell/><span><strong>{unread}</strong> unread</span><small>{items.length} recent updates</small></div>
    </header>

    <div className="activity-toolbar">
      <div className="activity-filters" aria-label="Filter activity">
        <button type="button" aria-pressed={filter === 'all'} className={filter === 'all' ? 'active' : ''} onClick={() => setFilter('all')}>All <span>{items.length}</span></button>
        <button type="button" aria-pressed={filter === 'unread'} className={filter === 'unread' ? 'active' : ''} onClick={() => setFilter('unread')}>Unread <span>{unread}</span></button>
      </div>
      {unread > 0 && <button type="button" className="activity-read-all" disabled={Boolean(busy)} onClick={markAll}><CheckCheck/> {busy === 'all' ? 'Updating...' : 'Mark all read'}</button>}
    </div>

    {error && <div className="activity-error" role="alert"><CircleAlert/><span>{error}</span><button type="button" onClick={() => void load()}>Try again</button></div>}
    {loading ? <div className="activity-state"><Bell className="spin"/><strong>Loading activity...</strong></div> : groups.length ? <div className="activity-groups">
      {groups.map(([label, rows]) => <section key={label} aria-labelledby={`activity-${label.replace(/\W+/g, '-').toLowerCase()}`}>
        <h2 id={`activity-${label.replace(/\W+/g, '-').toLowerCase()}`}>{label}</h2>
        <div>{rows.map(item => <button type="button" className={`activity-row${item.read ? ' read' : ''}`} disabled={Boolean(busy)} onClick={() => void openItem(item)} key={item.id}>
          <span className="activity-icon"><EventIcon eventType={item.event_type}/>{!item.read && <i aria-label="Unread"/>}</span>
          <span className="activity-copy"><strong>{item.title}</strong><span>{item.body}</span><time dateTime={item.created_at}>{new Intl.DateTimeFormat('en-UG', { timeStyle: 'short' }).format(new Date(item.created_at))}</time></span>
          <ChevronRight className="activity-open"/>
        </button>)}</div>
      </section>)}
    </div> : <div className="activity-state"><Inbox/><strong>{filter === 'unread' ? 'You are all caught up' : 'No activity yet'}</strong><p>{filter === 'unread' ? 'New school updates will appear here when they need your attention.' : 'Receipts and campaign activity will appear here when they occur.'}</p></div>}
  </section>;
}
