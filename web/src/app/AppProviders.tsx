import type { PropsWithChildren } from 'react'
import { ConfigProvider } from 'antd'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import { finScopeTheme } from './theme'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})

export function AppProviders({ children }: PropsWithChildren) {
  return <ConfigProvider theme={finScopeTheme}><QueryClientProvider client={queryClient}>{children}</QueryClientProvider></ConfigProvider>
}
