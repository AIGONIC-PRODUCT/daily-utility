import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import en from '../../locales/en.json';
import ta from '../../locales/ta.json';
import hi from '../../locales/hi.json';

export type AppLanguage = 'en' | 'ta' | 'hi';

export const LANGUAGE_STORAGE_KEY = 'worker-connect.language';

export const SUPPORTED_LANGUAGES: ReadonlyArray<{
  code: AppLanguage;
  label: string;
  nativeLabel: string;
}> = [
  { code: 'en', label: 'English', nativeLabel: 'English' },
  { code: 'ta', label: 'Tamil', nativeLabel: 'தமிழ்' },
  { code: 'hi', label: 'Hindi', nativeLabel: 'हिन्दी' },
];

export function normalizeLanguage(raw: string | null | undefined): AppLanguage {
  const code = (raw || '').trim().toLowerCase().split(/[-_]/)[0];
  if (code === 'ta' || code === 'hi') return code;
  return 'en';
}

const savedLanguage =
  typeof localStorage !== 'undefined' ? localStorage.getItem(LANGUAGE_STORAGE_KEY) : null;
const initialLanguage = normalizeLanguage(savedLanguage);

void i18n.use(initReactI18next).init({
  resources: {
    en: { translation: en },
    ta: { translation: ta },
    hi: { translation: hi },
  },
  lng: initialLanguage,
  fallbackLng: 'en',
  supportedLngs: ['en', 'ta', 'hi'],
  interpolation: { escapeValue: false },
});

if (typeof document !== 'undefined') {
  document.documentElement.lang = initialLanguage;
}

export async function setAppLanguage(language: AppLanguage): Promise<AppLanguage> {
  const next = normalizeLanguage(language);
  await i18n.changeLanguage(next);
  if (typeof localStorage !== 'undefined') {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, next);
  }
  if (typeof document !== 'undefined') {
    document.documentElement.lang = next;
  }
  return next;
}

export function tx(phrase: string, values: Record<string, string | number> = {}): string {
  return String(i18n.t(phrase, { ...values, defaultValue: phrase }));
}

export default i18n;
