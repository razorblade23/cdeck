/** What the two tabs of a Run's page in the phone layout and the panels they show agree on. */
import { createContext } from 'react'

export type PhoneTab = 'waiting' | 'run'

export const PHONE_TABS: PhoneTab[] = ['waiting', 'run']

/** The ids of a tab and its panel, from the page's own `id`. */
export const phoneTabId = (id: string, tab: PhoneTab) => `${id}-${tab}-tab`
export const phonePanelId = (id: string, tab: PhoneTab) => `${id}-${tab}`

/** For what is in the **Run** tab: whether it is out of sight, and how to bring it into view. */
export const RunTabContext = createContext<{ hidden: boolean; show: () => void }>({
  hidden: false,
  show: () => {},
})
