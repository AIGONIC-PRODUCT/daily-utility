import { create } from 'zustand';
import { persist } from 'zustand/middleware';

type Theme = 'light' | 'dark' | 'system';
interface ThemeState { theme: Theme; setTheme: (theme: Theme) => void; }

export const useThemeStore = create<ThemeState>()(persist((set) => ({
  theme: 'system',
  setTheme: (theme) => set({ theme }),
}), { name: 'worker-connect.theme' }));

export function resolveTheme(theme: Theme): 'light' | 'dark' {
  if (theme !== 'system') return theme;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}
