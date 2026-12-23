import type { BriefQuota, DeploymentMode, UserProfile } from '../app/authStore'
import { deleteJson, getJson, postJson, runSerializedAuthMutation } from './client'

export interface AuthMode {
  auth_required: boolean
  deployment_mode?: DeploymentMode
  default_trial_brief_quota?: number
  registration_mode: 'invite_only'
}

export interface AuthSession {
  access_token: string
  token_type: 'bearer'
  expires_in: number
  user: UserProfile
}

export interface InviteCode {
  code: string
  max_uses: number
  used_count: number
  note: string
  expires_at: string | null
  revoked_at: string | null
  created_at: string
  active: boolean
  initial_brief_quota?: number | null
}

export interface InviteCodeList {
  items: InviteCode[]
}

export interface UserAdminSummary extends UserProfile {
  brief_quota: BriefQuota
  is_active: boolean
  invited_by_code: string | null
  created_at: string
  last_login_at: string | null
}

export interface UserList {
  items: UserAdminSummary[]
}

export interface UserQuotaAdjustPayload {
  delta?: number
  set_total?: number
  note?: string
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isBriefQuota(value: unknown): value is BriefQuota {
  return isRecord(value)
    && typeof value.total === 'number'
    && typeof value.used === 'number'
    && typeof value.reserved === 'number'
    && (value.remaining === null || typeof value.remaining === 'number')
    && typeof value.unlimited === 'boolean'
}

function isUserProfile(value: unknown): value is UserProfile {
  return isRecord(value)
    && typeof value.user_id === 'string'
    && typeof value.email === 'string'
    && typeof value.display_name === 'string'
    && (value.role === 'user' || value.role === 'admin')
    && (value.brief_quota === undefined || isBriefQuota(value.brief_quota))
}

function isAuthMode(value: unknown): value is AuthMode {
  return isRecord(value)
    && typeof value.auth_required === 'boolean'
    && value.registration_mode === 'invite_only'
    && (value.deployment_mode === undefined || value.deployment_mode === 'local' || value.deployment_mode === 'cloud')
    && (value.default_trial_brief_quota === undefined || typeof value.default_trial_brief_quota === 'number')
}

function isAuthSession(value: unknown): value is AuthSession {
  return isRecord(value)
    && typeof value.access_token === 'string'
    && value.token_type === 'bearer'
    && typeof value.expires_in === 'number'
    && isUserProfile(value.user)
}

function isLogout(value: unknown): value is { logged_out: boolean } {
  return isRecord(value) && typeof value.logged_out === 'boolean'
}

function isInviteCode(value: unknown): value is InviteCode {
  return isRecord(value)
    && typeof value.code === 'string'
    && typeof value.max_uses === 'number'
    && typeof value.used_count === 'number'
    && typeof value.note === 'string'
    && (value.expires_at === null || typeof value.expires_at === 'string')
    && (value.revoked_at === null || typeof value.revoked_at === 'string')
    && typeof value.created_at === 'string'
    && typeof value.active === 'boolean'
    && (value.initial_brief_quota === undefined || value.initial_brief_quota === null || typeof value.initial_brief_quota === 'number')
}

function isInviteCodeList(value: unknown): value is InviteCodeList {
  return isRecord(value) && Array.isArray(value.items) && value.items.every(isInviteCode)
}

function isInviteRevoke(value: unknown): value is { code: string; revoked: boolean } {
  return isRecord(value) && typeof value.code === 'string' && typeof value.revoked === 'boolean'
}

function isUserAdminSummary(value: unknown): value is UserAdminSummary {
  if (!isRecord(value)) return false
  const rec: Record<string, unknown> = value
  return isUserProfile(value)
    && isBriefQuota(rec.brief_quota)
    && typeof rec.is_active === 'boolean'
    && (rec.invited_by_code === null || typeof rec.invited_by_code === 'string')
    && typeof rec.created_at === 'string'
    && (rec.last_login_at === null || typeof rec.last_login_at === 'string')
}

function isUserList(value: unknown): value is UserList {
  return isRecord(value) && Array.isArray(value.items) && value.items.every(isUserAdminSummary)
}

export function getAuthMode(signal?: AbortSignal): Promise<AuthMode> {
  return getJson('/auth/mode', isAuthMode, signal)
}

export function loginWithPassword(payload: { email: string; password: string }): Promise<AuthSession> {
  return runSerializedAuthMutation(() => postJson('/auth/login', isAuthSession, payload))
}

export function registerWithInvite(payload: {
  email: string
  password: string
  display_name: string
  invite_code: string
}): Promise<AuthSession> {
  return runSerializedAuthMutation(() => postJson('/auth/register', isAuthSession, payload))
}

export function refreshAuthSession(): Promise<AuthSession> {
  return runSerializedAuthMutation(() => postJson('/auth/refresh', isAuthSession))
}

export function logoutSession(): Promise<{ logged_out: boolean }> {
  return runSerializedAuthMutation(() => postJson('/auth/logout', isLogout))
}

export function getCurrentUser(signal?: AbortSignal): Promise<UserProfile> {
  return getJson('/auth/me', isUserProfile, signal)
}

export function listInviteCodes(signal?: AbortSignal): Promise<InviteCodeList> {
  return getJson('/auth/invites', isInviteCodeList, signal)
}

export function createInviteCode(payload: {
  max_uses: number
  expires_days: number | null
  note: string
  initial_brief_quota?: number | null
}): Promise<InviteCode> {
  return postJson('/auth/invites', isInviteCode, payload)
}

export function revokeInviteCode(code: string): Promise<{ code: string; revoked: boolean }> {
  return deleteJson(`/auth/invites/${encodeURIComponent(code)}`, isInviteRevoke)
}

export function listUsers(signal?: AbortSignal): Promise<UserList> {
  return getJson('/auth/users', isUserList, signal)
}

export function adjustUserQuota(userId: string, payload: UserQuotaAdjustPayload): Promise<UserAdminSummary> {
  return postJson(`/auth/users/${encodeURIComponent(userId)}/quota`, isUserAdminSummary, payload)
}
