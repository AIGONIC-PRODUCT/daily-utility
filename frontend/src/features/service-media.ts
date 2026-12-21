import type { Service } from './types';

const figmaPhoto = (name: string) => new URL(`../assets/figma/${name}`, import.meta.url).href;
const servicePhoto = (name: string) => new URL(`../assets/services/${name}`, import.meta.url).href;

export const SERVICE_MEDIA_POOL = [
  servicePhoto('ac-repair.jpg'),
  figmaPhoto('plumber.webp'),
  figmaPhoto('home-cleaning.webp'),
  servicePhoto('electrical-repair.jpg'),
  servicePhoto('kitchen-cleaning.jpg'),
  servicePhoto('washing-machine.jpg'),
  servicePhoto('carpentry.jpg'),
  servicePhoto('painting.jpg'),
  figmaPhoto('professional.webp'),
  figmaPhoto('service-team.webp'),
  figmaPhoto('home-hero.webp'),
] as const;

export function getServiceImage(service: Pick<Service, 'id' | 'name' | 'category' | 'subcategory' | 'worker_category'>): string {
  const haystack = `${service.name} ${service.subcategory || ''} ${service.category} ${service.worker_category || ''}`.toLowerCase();

  if (/\b(ac|air\s*cond|cooling|hvac)\b/.test(haystack)) {
    return servicePhoto('ac-repair.jpg');
  }
  if (/washing\s*machine|washer|laundry/.test(haystack)) {
    return servicePhoto('washing-machine.jpg');
  }
  if (/kitchen|sanitize|sanitiz|chimney|fridge|refrigerator/.test(haystack)) {
    return servicePhoto('kitchen-cleaning.jpg');
  }
  if (/electr|wiring|switch|mcb|fan|lighting|circuit/.test(haystack)) {
    return servicePhoto('electrical-repair.jpg');
  }
  if (/plumb|pipe|leak|tap|faucet|drain/.test(haystack)) {
    return figmaPhoto('plumber.webp');
  }
  if (/carpent|wood|door|lock|furniture|hinge/.test(haystack)) {
    return servicePhoto('carpentry.jpg');
  }
  if (/paint|wall|waterproof|polish/.test(haystack)) {
    return servicePhoto('painting.jpg');
  }
  if (/clean|sofa|deep/.test(haystack)) {
    return figmaPhoto('home-cleaning.webp');
  }
  return SERVICE_MEDIA_POOL[Math.abs(service.id || 0) % SERVICE_MEDIA_POOL.length];
}

export function getCategoryImage(categoryName: string, fallbackKey?: string): string {
  const key = categoryName.toLowerCase();
  if (/ac|appliance/.test(key)) return servicePhoto('ac-repair.jpg');
  if (/plumb/.test(key)) return figmaPhoto('plumber.webp');
  if (/clean/.test(key)) return figmaPhoto('home-cleaning.webp');
  if (/electr/.test(key)) return servicePhoto('electrical-repair.jpg');
  if (/carpent/.test(key)) return servicePhoto('carpentry.jpg');
  if (/paint/.test(key)) return servicePhoto('painting.jpg');
  if (fallbackKey) return figmaPhoto(fallbackKey);
  return figmaPhoto('service-team.webp');
}

export function assignUniqueServiceImages(services: Service[]): Map<number, string> {
  const assigned = new Map<number, string>();
  const used = new Set<string>();

  for (const service of services) {
    const preferred = getServiceImage(service);
    if (!used.has(preferred)) {
      used.add(preferred);
      assigned.set(service.id, preferred);
      continue;
    }
    const fallback =
      SERVICE_MEDIA_POOL.find((candidate) => !used.has(candidate)) ||
      SERVICE_MEDIA_POOL[Math.abs(service.id) % SERVICE_MEDIA_POOL.length];
    used.add(fallback);
    assigned.set(service.id, fallback);
  }
  return assigned;
}
