import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { MapPin, Search, Star } from 'lucide-react';
import { api } from '../../services/api';
import { tx } from '../../i18n';

type Availability = 'Available' | 'Busy' | 'Unavailable';
interface SampleProvider {
  id: string;
  name: string;
  category: string;
  address_sample: string;
  region: string;
  district: string;
  estimated_price_min: number;
  estimated_price_max: number;
  rating: number;
  review_count: number;
  experience_years: number;
  availability: Availability;
  is_sample: true;
}
interface SampleProviderResponse {
  notice: string;
  currency: string;
  total: number;
  providers: SampleProvider[];
}

const money = (value: number) => `₹${value.toLocaleString('en-IN')}`;

/** Presents workbook listings as non-bookable demo records, separate from verified worker accounts. */
export function ProviderDirectory({ compact = false }: { compact?: boolean }) {
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('All');
  const [region, setRegion] = useState('All');
  const [availability, setAvailability] = useState('Available');
  const [pageSize, setPageSize] = useState(12);
  const { data, isLoading, isError } = useQuery({
    queryKey: ['sample-providers'],
    queryFn: () => api<SampleProviderResponse>('/sample-providers?availability=All&limit=250'),
    staleTime: 5 * 60 * 1000,
  });

  const categories = useMemo(() => [...new Set((data?.providers || []).map((item) => item.category))].sort(), [data?.providers]);
  const regions = useMemo(() => [...new Set((data?.providers || []).map((item) => item.region))].sort(), [data?.providers]);
  const matches = useMemo(() => (data?.providers || []).filter((item) => {
    const text = `${item.name} ${item.category} ${item.address_sample} ${item.region} ${item.district}`.toLowerCase();
    return (!query || text.includes(query.toLowerCase()))
      && (category === 'All' || item.category === category)
      && (region === 'All' || item.region === region)
      && (availability === 'All' || item.availability === availability);
  }), [data?.providers, query, category, region, availability]);
  const visible = compact ? matches.slice(0, 3) : matches.slice(0, pageSize);

  return <section className={`provider-directory ${compact ? 'compact' : ''}`} id="providers">
    <div className="section-header provider-directory-heading">
      <div><span className="eyebrow">{tx('COIMBATORE')}</span><h2>{tx('Local provider samples')}</h2></div>
      {compact && <Link to="/services?directory=coimbatore#providers">{tx('Explore directory')}</Link>}
    </div>
    <p className="provider-notice">{tx('Illustrative listings from the supplied sample dataset. These profiles are not verified or bookable.')}</p>
    {!compact && <div className="provider-filters">
      <label className="provider-search"><Search size={16}/><span className="sr-only">{tx('Search sample providers')}</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder={tx('Search provider, service or area')}/></label>
      <label><span className="sr-only">{tx('Filter by service category')}</span><select value={category} onChange={(event) => setCategory(event.target.value)}><option value="All">{tx('All services')}</option>{categories.map((item) => <option key={item}>{item}</option>)}</select></label>
      <label><span className="sr-only">{tx('Filter by region')}</span><select value={region} onChange={(event) => setRegion(event.target.value)}><option value="All">{tx('All regions')}</option>{regions.map((item) => <option key={item}>{item}</option>)}</select></label>
      <label><span className="sr-only">{tx('Filter by sample availability')}</span><select value={availability} onChange={(event) => setAvailability(event.target.value)}><option value="Available">{tx('Available')}</option><option value="Busy">{tx('Busy')}</option><option value="Unavailable">{tx('Unavailable')}</option><option value="All">{tx('All')}</option></select></label>
    </div>}
    {isLoading && <div className="provider-empty" role="status">{tx('Loading local sample listings…')}</div>}
    {isError && <div className="provider-empty" role="status">{tx('Sample listings are unavailable right now.')}</div>}
    {!isLoading && !isError && visible.length === 0 && <div className="provider-empty">{tx('No sample listings match those filters.')}</div>}
    <div className="provider-grid">
      {visible.map((provider) => <article className="provider-card" key={provider.id}>
        <div className="provider-card-top"><span className="provider-avatar" aria-hidden="true">{provider.name.slice(0, 1)}</span><span className="sample-label">{tx('Sample listing')}</span></div>
        <span className="provider-category">{provider.category}</span>
        <h3>{provider.name}</h3>
        <p className="provider-location"><MapPin size={14}/>{provider.region} · {provider.address_sample}</p>
        <div className="provider-metrics"><span><Star size={14} fill="currentColor"/>{provider.rating.toFixed(1)} <small>({tx('{{count}} sample reviews', { count: provider.review_count })})</small></span><span>{tx('{{years}} yrs experience', { years: provider.experience_years })}</span></div>
        <div className="provider-card-bottom"><b>{money(provider.estimated_price_min)}–{money(provider.estimated_price_max)}</b><span className={`availability ${provider.availability.toLowerCase()}`}>{provider.availability}</span></div>
      </article>)}
    </div>
    {!compact && !isLoading && data && <>
      <p className="provider-count">{tx('Showing {{visible}} of {{matches}} matching sample listings from {{total}} total records.', { visible: visible.length, matches: matches.length, total: data.total })}</p>
      {visible.length < matches.length && <button className="provider-show-more" onClick={() => setPageSize((current) => Math.min(current + 12, matches.length))}>{tx('Show more providers')}</button>}
    </>}
  </section>;
}
