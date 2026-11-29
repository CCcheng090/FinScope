import { getJson, postJson } from './client'
import { isNotificationRead, isNotifications } from './parsers'
import type { NotificationList, NotificationRead } from '../types/api'

export function getNotifications(signal?: AbortSignal): Promise<NotificationList> { return getJson('/notifications', isNotifications, signal) }
export function markNotificationRead(notificationId: string): Promise<NotificationRead> { return postJson(`/notifications/${encodeURIComponent(notificationId)}/read`, isNotificationRead) }
export function markResearchCompletionNotificationRead(runId: string): Promise<NotificationRead> { return postJson(`/research-runs/${encodeURIComponent(runId)}/notification/read`, isNotificationRead) }
