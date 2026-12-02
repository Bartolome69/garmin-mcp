// The app is dark only (design brief): one theme, no light palette, no appearance setting.
import { createContext, useContext, type ReactNode } from 'react';

import { derived, type Derived } from './derived';
import { colors, layout, sessionType, space } from './calm';

export type Theme = {
  colors: typeof colors;
  sessionType: typeof sessionType;
  space: typeof space;
  layout: typeof layout;
  derived: Derived;
};

const THEME: Theme = { colors, sessionType, space, layout, derived: derived() };
const ThemeContext = createContext<Theme | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  return <ThemeContext.Provider value={THEME}>{children}</ThemeContext.Provider>;
}

export function useTheme(): Theme {
  const theme = useContext(ThemeContext);
  if (!theme) throw new Error('useTheme outside ThemeProvider');
  return theme;
}
