import NotificationInbox from './NotificationInbox';
import PortalShell from '@/components/PortalShell';

export default function NotificationsPage() {
  return <PortalShell label="Activity inbox"><NotificationInbox/></PortalShell>;
}
