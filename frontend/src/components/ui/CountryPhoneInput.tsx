import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { ChevronDown, Search } from 'lucide-react';
import {
  COUNTRIES,
  DEFAULT_COUNTRY,
  buildE164,
  stripDuplicateCountryPrefix,
  type CountryOption,
} from '../../features/validation/schemas';
import { tx } from '../../i18n';

export interface CountryPhoneInputProps {
  label: string;
  country: CountryOption;
  localNumber: string;
  onCountryChange: (country: CountryOption) => void;
  onLocalNumberChange: (local: string, e164: string) => void;
  error?: string;
  disabled?: boolean;
  required?: boolean;
  autoComplete?: string;
  id?: string;
}

export function CountryPhoneInput({
  label,
  country = DEFAULT_COUNTRY,
  localNumber,
  onCountryChange,
  onLocalNumberChange,
  error,
  disabled = false,
  required = false,
  autoComplete = 'tel-national',
  id,
}: CountryPhoneInputProps) {
  const generatedId = useId();
  const inputId = id || generatedId;
  const errorId = `${inputId}-error`;
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [highlightIndex, setHighlightIndex] = useState(0);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return COUNTRIES;
    return COUNTRIES.filter(
      (c) =>
        c.name.toLowerCase().includes(q)
        || c.iso.toLowerCase().includes(q)
        || c.dial.includes(q),
    );
  }, [search]);

  useEffect(() => {
    if (!open) return undefined;
    const onPointerDown = (event: MouseEvent | TouchEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
        setSearch('');
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
        setSearch('');
        inputRef.current?.focus();
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('touchstart', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    const timer = window.setTimeout(() => searchRef.current?.focus(), 0);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('touchstart', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const selectCountry = (next: CountryOption) => {
    onCountryChange(next);
    const clean = stripDuplicateCountryPrefix(localNumber, next);
    onLocalNumberChange(clean, buildE164(next, clean));
    setOpen(false);
    setSearch('');
    inputRef.current?.focus();
  };

  const handleNumberInput = (raw: string) => {
    const trimmed = raw.trim();
    if (trimmed.startsWith('+')) {
      const match = [...COUNTRIES]
        .sort((a, b) => b.dial.length - a.dial.length)
        .find((c) => trimmed.replace(/[\s()-]/g, '').startsWith(c.dial));
      if (match) {
        const local = trimmed.replace(/[\s()-]/g, '').slice(match.dial.length).replace(/\D/g, '');
        onCountryChange(match);
        onLocalNumberChange(local, buildE164(match, local));
        return;
      }
    }
    const clean = stripDuplicateCountryPrefix(raw, country);
    onLocalNumberChange(clean, buildE164(country, clean));
  };

  return (
    <div className="field country-phone-field" ref={rootRef}>
      <label htmlFor={inputId}>{label}{required ? ' *' : ''}</label>
      <div className={`country-phone-control ${error ? 'has-error' : ''} ${disabled ? 'is-disabled' : ''}`}>
        <button
          type="button"
          className="country-code-trigger"
          aria-label={tx('Selected country: {{name}} {{dial}}. Change country code.', { name: country.name, dial: country.dial })}
          aria-haspopup="listbox"
          aria-expanded={open}
          disabled={disabled}
          onClick={() => {
            setOpen((prev) => !prev);
            setHighlightIndex(0);
          }}
        >
          <span className="country-flag" aria-hidden="true">{country.flag}</span>
          <span className="country-dial">{country.dial}</span>
          <ChevronDown size={14} aria-hidden="true" />
        </button>
        <input
          ref={inputRef}
          id={inputId}
          type="tel"
          inputMode="numeric"
          autoComplete={autoComplete}
          required={required}
          disabled={disabled}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? errorId : undefined}
          placeholder={country.placeholder}
          value={localNumber}
          onChange={(event) => handleNumberInput(event.target.value)}
        />
      </div>
      {open && (
        <div className="country-dropdown" role="dialog" aria-label={tx('Choose country dialing code')}>
          <div className="country-dropdown-search">
            <Search size={14} aria-hidden="true" />
            <input
              ref={searchRef}
              type="search"
              value={search}
              aria-label={tx('Search country or dialing code')}
              placeholder={tx('Search country or code (+91, US…)')}
              onChange={(event) => {
                setSearch(event.target.value);
                setHighlightIndex(0);
              }}
              onKeyDown={(event) => {
                if (event.key === 'ArrowDown') {
                  event.preventDefault();
                  setHighlightIndex((i) => Math.min(filtered.length - 1, i + 1));
                } else if (event.key === 'ArrowUp') {
                  event.preventDefault();
                  setHighlightIndex((i) => Math.max(0, i - 1));
                } else if (event.key === 'Enter' && filtered[highlightIndex]) {
                  event.preventDefault();
                  selectCountry(filtered[highlightIndex]);
                }
              }}
            />
          </div>
          <ul className="country-dropdown-list" role="listbox">
            {filtered.length === 0 ? (
              <li className="country-dropdown-empty">{tx('No matching countries')}</li>
            ) : (
              filtered.map((item, idx) => (
                <li key={item.iso} role="option" aria-selected={item.iso === country.iso}>
                  <button
                    type="button"
                    className={`country-option ${item.iso === country.iso ? 'is-selected' : ''} ${idx === highlightIndex ? 'is-highlighted' : ''}`}
                    onClick={() => selectCountry(item)}
                  >
                    <span className="country-flag" aria-hidden="true">{item.flag}</span>
                    <span className="country-name">{item.name}</span>
                    <span className="country-dial-badge">{item.dial}</span>
                  </button>
                </li>
              ))
            )}
          </ul>
        </div>
      )}
      {error && (
        <p id={errorId} className="form-error field-inline-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
