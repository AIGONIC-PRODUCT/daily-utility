import { Moon, Sun } from 'lucide-react';
import { clsx } from 'clsx';
import { resolveTheme, useThemeStore } from '../../features/theme/theme-store';
import { tx } from '../../i18n';

/** Accessible Light/Dark theme toggle with Sun and Moon icons. */
export function ThemeToggle({ className }: { className?: string }) {
  const { theme, toggleTheme } = useThemeStore();
  const isDark = resolveTheme(theme) === 'dark';
  const label = tx(isDark ? 'Switch to light theme' : 'Switch to dark theme');

  return (
    <button
      type="button"
      className={clsx('theme-toggle', isDark ? 'is-dark' : 'is-light', className)}
      aria-label={label}
      aria-pressed={isDark}
      title={label}
      onClick={toggleTheme}
    >
      <span className="theme-toggle-track" aria-hidden="true">
        <span className="theme-toggle-icon theme-toggle-sun">
          <Sun size={14} strokeWidth={2.2} />
        </span>
        <span className="theme-toggle-icon theme-toggle-moon">
          <Moon size={14} strokeWidth={2.2} />
        </span>
        <span className="theme-toggle-thumb" />
      </span>
      <span className="theme-toggle-label">{tx(isDark ? 'Dark' : 'Light')}</span>
    </button>
  );
}
