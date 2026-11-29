import { beforeEach, describe, expect, it } from 'vitest'

import { useUiStore } from './uiStore'

describe('local research interface state', () => {
  beforeEach(() => useUiStore.getState().reset())

  it('stores only user interface selections and leaves research facts outside the browser store', () => {
    useUiStore.getState().setCurrentStock('000001.SZ')
    useUiStore.getState().setScoreMode('balanced')
    useUiStore.getState().setNotificationFilter('unread')

    expect(useUiStore.getState()).toMatchObject({
      currentStock: '000001.SZ',
      scoreMode: 'balanced',
      notificationFilter: 'unread',
    })
    expect(useUiStore.getState()).not.toHaveProperty('score')
    expect(useUiStore.getState()).not.toHaveProperty('coverageRate')
    expect(useUiStore.getState()).not.toHaveProperty('hardRiskTriggered')
  })
})
