import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import en from '../../locales/en.json';
import ta from '../../locales/ta.json';
import hi from '../../locales/hi.json';

const savedLanguage = localStorage.getItem('worker-connect.language');
const initialLanguage = savedLanguage === 'ta' || savedLanguage === 'hi' ? savedLanguage : 'en';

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

export function tx(phrase: string, values: Record<string, string | number> = {}): string {
  return String(i18n.t(phrase, { ...values, defaultValue: phrase }));
}

export default i18n;
