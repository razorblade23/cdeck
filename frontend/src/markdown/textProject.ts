import { createContext } from 'react'

/** The Project the rendered text belongs to, which is where a `T-42` in it is looked up. */
export const TextProject = createContext<number | null>(null)
