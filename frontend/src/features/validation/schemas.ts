import { z } from 'zod';

export interface CountryOption {
  iso: string;
  name: string;
  dial: string;
  flag: string;
  minDigits: number;
  maxDigits: number;
  placeholder: string;
  pattern?: RegExp;
}

export const COUNTRIES: CountryOption[] = [
  { iso: 'IN', name: 'India', dial: '+91', flag: '🇮🇳', minDigits: 10, maxDigits: 10, placeholder: '98765 43210', pattern: /^[6-9]\d{9}$/ },
  { iso: 'US', name: 'United States', dial: '+1', flag: '🇺🇸', minDigits: 10, maxDigits: 10, placeholder: '415 555 0199' },
  { iso: 'GB', name: 'United Kingdom', dial: '+44', flag: '🇬🇧', minDigits: 10, maxDigits: 10, placeholder: '7700 900123' },
  { iso: 'AE', name: 'United Arab Emirates', dial: '+971', flag: '🇦🇪', minDigits: 9, maxDigits: 9, placeholder: '50 123 4567' },
  { iso: 'SG', name: 'Singapore', dial: '+65', flag: '🇸🇬', minDigits: 8, maxDigits: 8, placeholder: '8123 4567' },
  { iso: 'MY', name: 'Malaysia', dial: '+60', flag: '🇲🇾', minDigits: 9, maxDigits: 10, placeholder: '12 345 6789' },
  { iso: 'AU', name: 'Australia', dial: '+61', flag: '🇦🇺', minDigits: 9, maxDigits: 9, placeholder: '412 345 678' },
  { iso: 'CA', name: 'Canada', dial: '+1', flag: '🇨🇦', minDigits: 10, maxDigits: 10, placeholder: '416 555 0199' },
  { iso: 'SA', name: 'Saudi Arabia', dial: '+966', flag: '🇸🇦', minDigits: 9, maxDigits: 9, placeholder: '50 123 4567' },
  { iso: 'QA', name: 'Qatar', dial: '+974', flag: '🇶🇦', minDigits: 8, maxDigits: 8, placeholder: '3312 3456' },
  { iso: 'KW', name: 'Kuwait', dial: '+965', flag: '🇰🇼', minDigits: 8, maxDigits: 8, placeholder: '5001 2345' },
  { iso: 'OM', name: 'Oman', dial: '+968', flag: '🇴🇲', minDigits: 8, maxDigits: 8, placeholder: '9212 3456' },
  { iso: 'BH', name: 'Bahrain', dial: '+973', flag: '🇧🇭', minDigits: 8, maxDigits: 8, placeholder: '3600 1234' },
  { iso: 'LK', name: 'Sri Lanka', dial: '+94', flag: '🇱🇰', minDigits: 9, maxDigits: 9, placeholder: '71 234 5678' },
  { iso: 'NP', name: 'Nepal', dial: '+977', flag: '🇳🇵', minDigits: 10, maxDigits: 10, placeholder: '984 1234567' },
  { iso: 'BD', name: 'Bangladesh', dial: '+880', flag: '🇧🇩', minDigits: 10, maxDigits: 10, placeholder: '1712 345678' },
  { iso: 'PK', name: 'Pakistan', dial: '+92', flag: '🇵🇰', minDigits: 10, maxDigits: 10, placeholder: '300 1234567' },
  { iso: 'DE', name: 'Germany', dial: '+49', flag: '🇩🇪', minDigits: 10, maxDigits: 11, placeholder: '151 23456789' },
  { iso: 'FR', name: 'France', dial: '+33', flag: '🇫🇷', minDigits: 9, maxDigits: 9, placeholder: '6 12 34 56 78' },
  { iso: 'IT', name: 'Italy', dial: '+39', flag: '🇮🇹', minDigits: 9, maxDigits: 10, placeholder: '312 345 6789' },
  { iso: 'ES', name: 'Spain', dial: '+34', flag: '🇪🇸', minDigits: 9, maxDigits: 9, placeholder: '612 34 56 78' },
  { iso: 'NL', name: 'Netherlands', dial: '+31', flag: '🇳🇱', minDigits: 9, maxDigits: 9, placeholder: '6 12345678' },
  { iso: 'NZ', name: 'New Zealand', dial: '+64', flag: '🇳🇿', minDigits: 8, maxDigits: 10, placeholder: '21 123 4567' },
  { iso: 'JP', name: 'Japan', dial: '+81', flag: '🇯🇵', minDigits: 10, maxDigits: 10, placeholder: '90 1234 5678' },
  { iso: 'KR', name: 'South Korea', dial: '+82', flag: 'KR', minDigits: 9, maxDigits: 10, placeholder: '10 1234 5678' },
  { iso: 'CN', name: 'China', dial: '+86', flag: '🇨🇳', minDigits: 11, maxDigits: 11, placeholder: '131 2345 6789' },
  { iso: 'PH', name: 'Philippines', dial: '+63', flag: '🇵🇭', minDigits: 10, maxDigits: 10, placeholder: '917 123 4567' },
  { iso: 'ID', name: 'Indonesia', dial: '+62', flag: '🇮🇩', minDigits: 9, maxDigits: 12, placeholder: '812 3456 7890' },
  { iso: 'TH', name: 'Thailand', dial: '+66', flag: '🇹🇭', minDigits: 9, maxDigits: 9, placeholder: '81 234 5678' },
  { iso: 'VN', name: 'Vietnam', dial: '+84', flag: '🇻🇳', minDigits: 9, maxDigits: 10, placeholder: '91 234 56 78' },
  { iso: 'ZA', name: 'South Africa', dial: '+27', flag: '🇿🇦', minDigits: 9, maxDigits: 9, placeholder: '71 123 4567' },
  { iso: 'NG', name: 'Nigeria', dial: '+234', flag: '🇳🇬', minDigits: 10, maxDigits: 10, placeholder: '802 123 4567' },
  { iso: 'KE', name: 'Kenya', dial: '+254', flag: '🇰🇪', minDigits: 9, maxDigits: 9, placeholder: '712 123456' },
  { iso: 'BR', name: 'Brazil', dial: '+55', flag: '🇧🇷', minDigits: 10, maxDigits: 11, placeholder: '11 91234 5678' },
  { iso: 'MX', name: 'Mexico', dial: '+52', flag: '🇲🇽', minDigits: 10, maxDigits: 10, placeholder: '55 1234 5678' },
  { iso: 'IE', name: 'Ireland', dial: '+353', flag: '🇮🇪', minDigits: 9, maxDigits: 9, placeholder: '85 123 4567' },
  { iso: 'CH', name: 'Switzerland', dial: '+41', flag: '🇨🇭', minDigits: 9, maxDigits: 9, placeholder: '78 123 45 67' },
  { iso: 'SE', name: 'Sweden', dial: '+46', flag: '🇸🇪', minDigits: 9, maxDigits: 9, placeholder: '70 123 45 67' },
].map((c) => (c.iso === 'KR' ? { ...c, flag: '🇰🇷' } : c));

export const DEFAULT_COUNTRY: CountryOption = COUNTRIES[0];

const COUNTRIES_BY_DIAL_DESC = [...COUNTRIES].sort((a, b) => b.dial.length - a.dial.length);

export function getCountryByIso(iso?: string | null): CountryOption {
  return COUNTRIES.find((c) => c.iso === iso) || DEFAULT_COUNTRY;
}

export function stripDuplicateCountryPrefix(raw: string, country: CountryOption): string {
  const digits = raw.replace(/\D/g, '');
  const dialDigits = country.dial.slice(1);
  if (raw.trim().startsWith(country.dial) && digits.startsWith(dialDigits)) {
    return digits.slice(dialDigits.length);
  }
  if (digits.startsWith(dialDigits) && digits.length > country.maxDigits) {
    return digits.slice(dialDigits.length);
  }
  return digits.slice(0, country.maxDigits + 2);
}

export function splitE164(raw: string | undefined | null): { country: CountryOption; local: string } {
  const cleaned = (raw || '').replace(/[\s().-]/g, '');
  if (!cleaned) return { country: DEFAULT_COUNTRY, local: '' };
  if (cleaned.startsWith('+')) {
    const match = COUNTRIES_BY_DIAL_DESC.find((c) => cleaned.startsWith(c.dial));
    if (match) {
      return { country: match, local: cleaned.slice(match.dial.length).replace(/\D/g, '') };
    }
  }
  return { country: DEFAULT_COUNTRY, local: stripDuplicateCountryPrefix(cleaned, DEFAULT_COUNTRY) };
}

export function buildE164(country: CountryOption, localInput: string): string {
  const local = stripDuplicateCountryPrefix(localInput, country);
  return local ? `${country.dial}${local}` : '';
}

export function validatePhoneForCountry(country: CountryOption, localInput: string): string | null {
  const local = stripDuplicateCountryPrefix(localInput, country);
  if (!local) return 'Enter your mobile number.';
  if (local.length < country.minDigits || local.length > country.maxDigits) {
    if (country.minDigits === country.maxDigits) {
      return `Enter a valid ${country.minDigits}-digit ${country.name} mobile number.`;
    }
    return `Enter a valid ${country.minDigits}–${country.maxDigits}-digit ${country.name} mobile number.`;
  }
  if (country.pattern && !country.pattern.test(local)) {
    if (country.iso === 'IN') {
      return 'Indian mobile numbers must start with 6, 7, 8, or 9.';
    }
    return `Enter a valid ${country.name} mobile number.`;
  }
  const e164 = `${country.dial}${local}`;
  if (!/^\+[1-9]\d{6,14}$/.test(e164)) {
    return 'Enter a valid international mobile number.';
  }
  return null;
}

export const emailSchema = z
  .string()
  .trim()
  .min(1, 'Email address is required.')
  .max(254, 'Email address must be 254 characters or fewer.')
  .email('Enter a valid email address.');

export const optionalEmailSchema = z
  .string()
  .trim()
  .max(254, 'Email address must be 254 characters or fewer.')
  .refine((val) => !val || /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(val), 'Enter a valid email address.');

export const nameSchema = z
  .string()
  .trim()
  .min(2, 'Name must be at least 2 characters.')
  .max(160, 'Name must be 160 characters or fewer.');

export const otpSchema = z
  .string()
  .regex(/^\d{6}$/, 'Enter the 6-digit verification code sent to your mobile number.');

export const addressSchema = z
  .string()
  .trim()
  .min(4, 'Enter an address with at least 4 characters.')
  .max(1000, 'Address must be 1,000 characters or fewer.');

export const adminLoginSchema = z.object({
  email: emailSchema,
  password: z.string().min(8, 'Password must be at least 8 characters.').max(72, 'Password must be 72 characters or fewer.'),
});

export const savedAddressSchema = z
  .object({
    label: z.string().trim().min(1, 'Address label is required.').max(80, 'Label must be 80 characters or fewer.'),
    address: addressSchema,
    latitude: z.string().trim(),
    longitude: z.string().trim(),
  })
  .superRefine((data, ctx) => {
    const hasLat = Boolean(data.latitude);
    const hasLng = Boolean(data.longitude);
    if (hasLat !== hasLng) {
      ctx.addIssue({ code: z.ZodIssueCode.custom, path: [hasLat ? 'longitude' : 'latitude'], message: 'Enter both latitude and longitude, or leave both empty.' });
      return;
    }
    if (hasLat) {
      const lat = Number(data.latitude);
      if (!Number.isFinite(lat) || lat < -90 || lat > 90) {
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ['latitude'], message: 'Latitude must be between -90 and 90.' });
      }
    }
    if (hasLng) {
      const lng = Number(data.longitude);
      if (!Number.isFinite(lng) || lng < -180 || lng > 180) {
        ctx.addIssue({ code: z.ZodIssueCode.custom, path: ['longitude'], message: 'Longitude must be between -180 and 180.' });
      }
    }
  });

export const profileSchema = z.object({
  name: nameSchema,
  email: optionalEmailSchema,
  location: z.string().trim().max(240, 'Service area must be 240 characters or fewer.'),
  skills: z.string().trim().max(2000, 'Skills must be 2,000 characters or fewer.'),
  availability: z.string().trim().max(120, 'Availability must be 120 characters or fewer.'),
  daily_pay: z.string().trim().refine((v) => !v || (Number.isFinite(Number(v)) && Number(v) >= 0 && Number(v) <= 1_000_000), 'Daily pay must be between 0 and 1,000,000.'),
  service_radius_km: z.string().trim().refine((v) => !v || (Number.isInteger(Number(v)) && Number(v) >= 1 && Number(v) <= 100), 'Service radius must be a whole number from 1 to 100 km.'),
  working_hours: z.string().trim().max(120, 'Working hours must be 120 characters or fewer.'),
  bio: z.string().trim().max(2000, 'Bio must be 2,000 characters or fewer.'),
});

export function zodFieldErrors(error: z.ZodError): Record<string, string> {
  const out: Record<string, string> = {};
  for (const issue of error.issues) {
    const key = String(issue.path[0] || '_form');
    if (!out[key]) out[key] = issue.message;
  }
  return out;
}
