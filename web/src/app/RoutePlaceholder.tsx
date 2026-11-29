import { Empty } from 'antd'

import { AppShell } from '../components/layout/AppShell'

export function RoutePlaceholder({ title, detail }: { title: string; detail: string }) {
  return <AppShell title={title}><section className="route-placeholder"><Empty description={detail} /></section></AppShell>
}
