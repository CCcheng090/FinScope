import { create } from 'zustand'

export interface UserProfile {
  user_id: string
  email: string
  display_name: string
  role: 'user' | 'admin'
}

interface AuthState {
  authRequired: boolean
  initialized: boolean
  accessToken: string | null
  user: UserProfile | null
  setAuthMode: (authRequired: boolean) => void
  setSession: (accessToken: string, user: UserProfile) => void
  clearSession: () => void
  markInitialized: () => void
  reset: () => void
}

export const useAuthStore = create<AuthState>((set) => ({
  authRequired: false,
  initialized: false,
  accessToken: null,
  user: null,
  setAuthMode: (authRequired) => set({ authRequired }),
  setSession: (accessToken, user) => set({ accessToken, user, initialized: true }),
  clearSession: () => set({ accessToken: null, user: null }),
  markInitialized: () => set({ initialized: true }),
  reset: () => set({ authRequired: false, initialized: false, accessToken: null, user: null }),
}))
