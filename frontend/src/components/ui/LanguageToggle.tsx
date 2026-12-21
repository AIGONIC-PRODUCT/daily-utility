import { Globe } from 'lucide-react';
import { clsx } from 'clsx';
import { useTranslation } from 'react-i18next';
import { toast } from 'sonner';
import {
  normalizeLanguage,
  setAppLanguage,
  SUPPORTED_LANGUAGES,
  tx,
  type AppLanguage,
} from '../../i18n';

/** Accessible compact language selector for English (default), Tamil, and Hindi. */
export function LanguageToggle({ className, showToast = false }: { className?: string; showToast?: boolean }) {
  const { i18n } = useTranslation();
  const current = normalizeLanguage(i18n.resolvedLanguage || i18n.language);

  const handleChange = async (value: string) => {
    const next = await setAppLanguage(value as AppLanguage);
    if (showToast) {
      const langMeta = SUPPORTED_LANGUAGES.find((item) => item.code === next);
      toast.success(tx('Language changed to {{language}}.', { language: tx(langMeta?.label || 'English') }));
    }
  };

  return (
    <label className={clsx('language-toggle', className)} title={tx('Language')}>
      <Globe size={15} strokeWidth={2} aria-hidden="true" />
      <select
        aria-label={tx('Language')}
        value={current}
        onChange={(event) => void handleChange(event.target.value)}
      >
        {SUPPORTED_LANGUAGES.map((lang) => (
          <option key={lang.code} value={lang.code}>
            {lang.nativeLabel}
          </option>
        ))}
      </select>
    </label>
  );
}
