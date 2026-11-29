import { create } from 'zustand'

export type ScoreMode = 'balanced' | 'quality' | 'momentum'
export type NotificationFilter = 'all' | 'unread' | 'risk'

interface UiState {
  currentStock: string | null
  scoreMode: ScoreMode
  notificationFilter: NotificationFilter
  unreadNotificationCount: number
  setCurrentStock: (tsCode: string | null) => void
  setScoreMode: (mode: ScoreMode) => void
  setNotificationFilter: (filter: NotificationFilter) => void
  setUnreadNotificationCount: (count: number) => void
  reset: () => void
}

const initialState = {
  currentStock: null,
  scoreMode: 'balanced' as ScoreMode,
  notificationFilter: 'all' as NotificationFilter,
  unreadNotificationCount: 0,
}

/** Local presentation choices only. Research facts remain server-owned. */
export const useUiStore = create<UiState>((set) => ({
  ...initialState,
  setCurrentStock: (currentStock) => set({ currentStock }),
  setScoreMode: (scoreMode) => set({ scoreMode }),
  setNotificationFilter: (notificationFilter) => set({ notificationFilter }),
  setUnreadNotificationCount: (unreadNotificationCount) => set({ unreadNotificationCount: Math.max(0, unreadNotificationCount) }),
  reset: () => set(initialState),
}))
