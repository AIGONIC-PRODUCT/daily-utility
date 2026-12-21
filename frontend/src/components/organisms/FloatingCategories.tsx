import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Sparkles } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { Service, ServiceCategory } from '../../features/types';
import { getCategoryImage } from '../../features/service-media';
import { tx } from '../../i18n';

const FALLBACK_CATEGORIES: ServiceCategory[] = [
  { id: 'cat-1', name: 'Plumbing', slug: 'plumbing', description: 'Leaks, taps & pipes', image_key: 'plumber.webp', sort_order: 1, service_count: 2, subcategories: [{ id: 's1', name: 'Pipe Leakage', slug: 'pipe-leakage', description: '' }, { id: 's2', name: 'Tap & Faucet', slug: 'tap-faucet', description: '' }] },
  { id: 'cat-2', name: 'Home cleaning', slug: 'home-cleaning', description: 'Deep home & kitchen', image_key: 'home-cleaning.webp', sort_order: 2, service_count: 2, subcategories: [{ id: 's3', name: 'Deep Cleaning', slug: 'deep-cleaning', description: '' }, { id: 's4', name: 'Kitchen & Bath', slug: 'kitchen-bath', description: '' }] },
  { id: 'cat-3', name: 'Electrical', slug: 'electrical', description: 'Switches, fans & MCB', image_key: 'professional.webp', sort_order: 3, service_count: 1, subcategories: [{ id: 's5', name: 'Wiring & Switches', slug: 'wiring-switches', description: '' }] },
  { id: 'cat-4', name: 'AC & Appliances', slug: 'ac-appliances', description: 'AC & appliance service', image_key: 'service-team.webp', sort_order: 4, service_count: 2, subcategories: [{ id: 's6', name: 'AC Service & Repair', slug: 'ac-service', description: '' }, { id: 's7', name: 'Washing Machine', slug: 'washing-machine', description: '' }] },
  { id: 'cat-5', name: 'Carpentry', slug: 'carpentry', description: 'Doors, locks & wood', image_key: 'onboarding.webp', sort_order: 5, service_count: 1, subcategories: [{ id: 's8', name: 'Door & Locks', slug: 'door-locks', description: '' }] },
  { id: 'cat-6', name: 'Painting', slug: 'painting', description: 'Walls & waterproofing', image_key: 'home-hero.webp', sort_order: 6, service_count: 1, subcategories: [{ id: 's9', name: 'Room Painting', slug: 'room-painting', description: '' }] },
];

const BUBBLE_LAYOUT = [
  { size: 'lg', slot: 'slot-1', anim: 'float-a', img: 'plumber.webp' },
  { size: 'md', slot: 'slot-2', anim: 'float-b', img: 'home-cleaning.webp' },
  { size: 'lg', slot: 'slot-3', anim: 'float-c', img: 'professional.webp' },
  { size: 'sm', slot: 'slot-4', anim: 'float-b', img: 'service-team.webp' },
  { size: 'md', slot: 'slot-5', anim: 'float-a', img: 'onboarding.webp' },
  { size: 'sm', slot: 'slot-6', anim: 'float-c', img: 'home-hero.webp' },
];

export function FloatingCategories({
  categories,
  services,
}: {
  categories?: ServiceCategory[];
  services?: Service[];
}) {
  useTranslation();
  const navigate = useNavigate();
  const stageRef = useRef<HTMLElement>(null);
  const [scrollOffset, setScrollOffset] = useState(0);
  const [activeCategory, setActiveCategory] = useState<ServiceCategory | null>(null);

  const list = categories && categories.length ? categories : (() => {
    const names = [...new Set((services || []).map((s) => s.category))];
    if (!names.length) return FALLBACK_CATEGORIES;
    return FALLBACK_CATEGORIES.filter((fc) => names.some((n) => n.toLowerCase() === fc.name.toLowerCase())).concat(
      names
        .filter((n) => !FALLBACK_CATEGORIES.some((fc) => fc.name.toLowerCase() === n.toLowerCase()))
        .map((n, i) => ({
          id: `dyn-${i}`,
          name: n,
          slug: n.toLowerCase().replace(/[^a-z0-9]+/g, '-'),
          description: 'Verified local professionals',
          image_key: 'service-team.webp',
          sort_order: 10 + i,
          service_count: (services || []).filter((s) => s.category === n).length,
          subcategories: [],
        })),
    );
  })();

  const displayed = list.slice(0, 6);
  const selected = activeCategory || displayed[0] || null;

  useEffect(() => {
    const onScroll = () => {
      if (!stageRef.current) return;
      const rect = stageRef.current.getBoundingClientRect();
      const progress = Math.max(-1, Math.min(1, (window.innerHeight * 0.5 - rect.top) / window.innerHeight));
      setScrollOffset(progress);
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  return (
    <section className="floating-categories-band" ref={stageRef} aria-label={tx('Service categories')}>
      <div className="floating-categories-aura" aria-hidden="true" />
      <div className="floating-categories-inner">
        <div className="floating-categories-copy">
          <span className="floating-eyebrow">
            <Sparkles size={14} /> {tx('EXPLORE CATEGORIES')}
          </span>
          <h2>{tx('What do you need today?')}</h2>
          <p>{tx('Select a floating service bubble to browse verified professionals and subcategories.')}</p>
          {selected && selected.subcategories.length > 0 && (
            <div className="floating-subcategories" role="group" aria-label={tx('Subcategories')}>
              <span className="floating-sub-label">{tx(selected.name)}:</span>
              {selected.subcategories.map((sub) => (
                <button
                  key={sub.id}
                  type="button"
                  className="floating-sub-pill"
                  onClick={() => navigate(`/services?category=${encodeURIComponent(selected.name)}&subcategory=${encodeURIComponent(sub.name)}`)}
                >
                  {tx(sub.name)}
                </button>
              ))}
            </div>
          )}
          <button type="button" className="floating-view-all" onClick={() => navigate('/services')}>
            {tx('View all services')} <ArrowRight size={15} />
          </button>
        </div>

        <div className="floating-orbit" style={{ '--parallax-shift': `${(scrollOffset * 14).toFixed(1)}px` } as React.CSSProperties}>
          <span className="orbit-ambient-ring ring-1" aria-hidden="true" />
          <span className="orbit-ambient-ring ring-2" aria-hidden="true" />
          <span className="orbit-partial-circle partial-top" aria-hidden="true" />
          <span className="orbit-partial-circle partial-bottom" aria-hidden="true" />

          {displayed.map((cat, idx) => {
            const layout = BUBBLE_LAYOUT[idx % BUBBLE_LAYOUT.length];
            const isSelected = selected?.id === cat.id;
            return (
              <button
                key={cat.id}
                type="button"
                className={`category-circle size-${layout.size} ${layout.slot} ${layout.anim} ${isSelected ? 'is-selected' : ''}`}
                onMouseEnter={() => setActiveCategory(cat)}
                onFocus={() => setActiveCategory(cat)}
                onClick={() => navigate(`/services?category=${encodeURIComponent(cat.name)}`)}
              >
                <span className="category-circle-photo">
                  <img src={getCategoryImage(cat.name, cat.image_key || layout.img)} alt="" loading="lazy" />
                </span>
                <b>{tx(cat.name)}</b>
                <small>{cat.service_count || 1}+ {tx('services')}</small>
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}
