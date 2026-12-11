import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { SLOW_POLL_MS } from './polling'
import { Root } from './Root.tsx'
import { handleShownNotifications } from './webPush/shownNotifications'
import { renewSubscription } from './webPush/subscription'

const queryClient = new QueryClient({
  defaultOptions: { queries: { refetchInterval: SLOW_POLL_MS } },
})

// Before anything is shown, so that a tapped Notification finds the page listening.
handleShownNotifications()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <Root />
    </QueryClientProvider>
  </StrictMode>,
)

// An enabled browser registers its push subscription again on each load.
renewSubscription()
