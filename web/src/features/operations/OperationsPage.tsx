import { useQuery, useQueryClient } from '@tanstack/react-query'
import { markAllNotificationsRead, recomputeCacheScores, runCacheScan, triggerWarmup } from '../../api/actions'
import { useAuthStore } from '../../app/authStore'
import { dataAdapter } from '../../app/dataBoundary'
import { AppShell } from '../../components/layout/AppShell'
import { ActionButton } from '../../components/ui/ActionButton'
import { DataState } from '../../components/ui/DataState'
import { StatusBadge } from '../../components/ui/StatusBadge'

export function OperationsPage() {
  const queryClient = useQueryClient()
  const authRequired = useAuthStore((state) => state.authRequired)
  const user = useAuthStore((state) => state.user)
  const isAdmin = !authRequired || user?.role === 'admin'
  const health = useQuery({ queryKey: ['health'], queryFn: ({ signal }) => dataAdapter.getHealth(signal), staleTime: 30_000, enabled: isAdmin })
  const scan = useQuery({ queryKey: ['latest-scan'], queryFn: ({ signal }) => dataAdapter.getLatestScan(signal), staleTime: 30_000, enabled: isAdmin })
  const notifications = useQuery({ queryKey: ['notifications'], queryFn: ({ signal }) => dataAdapter.getNotifications(signal), staleTime: 30_000, enabled: isAdmin })
  const invalidateNotifications = () => { void queryClient.invalidateQueries({ queryKey: ['overview'] }); void queryClient.invalidateQueries({ queryKey: ['notifications'] }) }
  const invalidateScan = () => { invalidateNotifications(); void queryClient.invalidateQueries({ queryKey: ['latest-scan'] }); void queryClient.invalidateQueries({ queryKey: ['health'] }); void queryClient.invalidateQueries({ queryKey: ['workbench'] }); void queryClient.invalidateQueries({ queryKey: ['screener'] }) }
  const invalidateWarmup = () => { void queryClient.invalidateQueries({ queryKey: ['warmup-status'] }); void queryClient.invalidateQueries({ queryKey: ['screener'] }); void queryClient.invalidateQueries({ queryKey: ['hot-stocks'] }) }
  const unread = notifications.data?.items.filter((item) => item.read_at === null) ?? []

  if (!isAdmin) {
    return (
      <AppShell title="系统与任务">
        <DataState
          title="运维台账仅限管理员或本地工作台访问"
          detail="云端版全市场行情预热、缓存重算与定时扫描由平台维护者统一运维，普通用户无需手动触发。"
        />
      </AppShell>
    )
  }

  return <AppShell title="系统与任务"><section className="overview-metrics"><article className="metric-card"><span>本地日线缓存</span><strong>{health.data?.daily_bar_count ?? '—'}</strong><small>{health.data?.state ?? '读取中'}</small></article><article className="metric-card"><span>缓存扫描范围</span><strong>已启用自选股真实缓存</strong><small>沪深 300 自动扫描：尚未接通</small></article><article className="metric-card"><span>未读提醒</span><strong>{unread.length}</strong><small>数据缺失不代表无风险。</small></article></section>
    <section className="content-panel"><div className="panel-heading"><div><p className="eyebrow">MARKET WARMUP</p><h2>全市场极速预热与重算</h2></div><div className="action-row"><ActionButton label="强制同步全市场数据" pendingLabel="提交中" action={() => triggerWarmup(true)} onSuccess={invalidateWarmup} /><ActionButton label="根据当前缓存重新计算" pendingLabel="重算中" action={recomputeCacheScores} onSuccess={invalidateScan} /></div></div><div className="panel-body"><p className="qualified-copy">服务启动时会自动执行横截面增量预热；仅当需要手动强制刷新全市场行情、估值与人气榜，或仅基于本地缓存重算评分时使用此处操作。均不调用 LLM。</p></div></section>
    <section className="content-panel"><div className="panel-heading"><div><p className="eyebrow">CACHE TASK</p><h2>手动缓存扫描</h2></div><ActionButton label="手动运行缓存扫描" pendingLabel="扫描中" action={runCacheScan} onSuccess={invalidateScan} /></div><div className="panel-body"><p className="qualified-copy">扫描仅使用 SQLite 缓存，不访问 Provider，也不调用 LLM。</p><p className="muted">最近任务：{scan.data?.latest_scheduled_scan ? '已有本地任务记录' : '尚无任务记录'}</p></div></section>
    <section className="content-panel"><div className="panel-heading"><div><p className="eyebrow">NOTIFICATIONS</p><h2>站内提醒</h2></div><ActionButton label="全部标为已读" pendingLabel="处理中" action={markAllNotificationsRead} onSuccess={invalidateNotifications} /></div><div className="panel-body">{notifications.isLoading ? <p className="muted">正在读取本地提醒…</p> : notifications.isError ? <DataState tone="error" title="提醒暂时无法加载" detail="没有修改提醒状态。" /> : unread.length ? <ul className="evidence-list">{unread.map((item) => <li key={item.notification_id}><strong>{item.title}</strong><p>{item.body}</p><small>{item.ts_code} · {item.category}</small></li>)}</ul> : <p className="muted">暂无未读提醒；这不代表风险已被完整核查。</p>}</div></section>
    {health.isError && <DataState tone="error" title="系统状态暂时无法加载" detail="请稍后重试；未触发数据 Provider 或模型。" />}{!health.isError && health.data && <p className="operation-health"><StatusBadge tone="info">SQLite {health.data.schema_ready ? '可用' : '未就绪'}</StatusBadge> 版本 {health.data.app_version}</p>}
  </AppShell>
}
