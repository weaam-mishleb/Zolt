import { createContext, useContext } from 'react'

/** Opens the window with a product's other flavors and its rivals. App provides it. */
export const FamilyContext = createContext(() => {})
export const useOpenFamily = () => useContext(FamilyContext)
