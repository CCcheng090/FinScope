import { create } from 'zustand'

export interface BriefQuota {
  total: number
  used: number
  reserved: number
  remaining: number | null
  unlimited: boolean
}

export interface UserProfile {
  user_id: string
  email: string
  display_name: string
  role: 'user' | 'admin'
  brief_quota?: BriefQuota
}

export type DeploymentMode = 'local' | 'cloud'

interface AuthState {
  authRequired: boolean
  deploymentMode: DeploymentMode
  defaultTrialBriefQuota: number
  initialized: boolean
  sessionGeneration: number
  accessToken: string | null
  user: UserProfile | null
  setAuthMode: (
    authRequired: boolean,
    deploymentMode?: DeploymentMode,
    defaultTrialBriefQuota?: number,
  ) => void
  setSession: (accessToken: string, user: UserProfile) => void
  applyRefreshedSession: (accessToken: string, user: UserProfile) => void
  setUser: (user: UserProfile) => void
  updateBriefQuota: (briefQuota: BriefQuota) => void
  clearSession: () => void
  markInitialized: () => void
  reset: () => void
}

let nextSessionGeneration = 1

export const useAuthStore = create<AuthState>((set) => ({
  authRequired: false,
  deploymentMode: 'local',
  defaultTrialBriefQuota: 5,
  initialized: false,
  sessionGeneration: 0,
  accessToken: null,
  user: null,
  setAuthMode: (authRequired, deploymentMode, defaultTrialBriefQuota) => set({
    authRequired,
    deploymentMode: deploymentMode ?? (authRequired ? 'cloud' : 'local'),
    defaultTrialBriefQuota: defaultTrialBriefQuota ?? 5,
  }),
  setSession: (accessToken, user) => set({
    accessToken,
    user,
    initialized: true,
    sessionGeneration: nextSessionGeneration++,
  }),
  applyRefreshedSession: (accessToken, user) => set({
    accessToken,
    user,
    initialized: true,
  }),
  setUser: (user) => set({ user }),
  updateBriefQuota: (briefQuota) => set((state) => (
    state.user ? { user: { ...state.user, brief_quota: briefQuota } } : state
  )),
  clearSession: () => set({
    accessToken: null,
    user: null,
    sessionGeneration: nextSessionGeneration++,
  }),
  markInitialized: () => set({ initialized: true }),
  reset: () => set({
    authRequired: false,
    deploymentMode: 'local',
    defaultTrialBriefQuota: 5,
    initialized: false,
    sessionGeneration: nextSessionGeneration++,
    accessToken: null,
    user: null,
  }),
}))
