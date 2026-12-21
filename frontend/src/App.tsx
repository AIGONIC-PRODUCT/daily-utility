import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useForm } from 'react-hook-form';
import { z } from 'zod';
import { zodResolver } from '@hookform/resolvers/zod';
import { AnimatePresence, LazyMotion, domAnimation, m, useReducedMotion } from 'framer-motion';
import { NavLink, Route, Routes, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Activity, ArrowDown, ArrowLeft, ArrowRight, Bell, BriefcaseBusiness, CalendarDays, Check, ChevronRight, Clock3, CreditCard, Headphones, Home, LogOut, MapPin, Mic, Moon, MoreHorizontal, Plus, Search, Send, Settings, Share2, ShieldCheck, Sparkles, Star, Sun, UserRound, Users, Volume2, Wallet, Wrench, X } from 'lucide-react';
import { toast } from 'sonner';
import { useTranslation } from 'react-i18next';
import { API_URL, api, download, getAccessToken, getCurrentCoordinates, setAccessToken } from './services/api';
import type { Booking, NotificationItem, Service, User } from './features/types';
import { useAuthStore } from './features/auth/auth-store';
import { useThemeStore, resolveTheme } from './features/theme/theme-store';
import i18n from './i18n';
import { tx } from './i18n';
import { useUiStore } from './features/ui/ui-store';
import { useOnlineStatus } from './hooks/useOnlineStatus';
import { useCountUp } from './hooks/useCountUp';
import { itemVariants, listVariants, pageVariants } from './motion/presets';
import { useMotionEffects } from './hooks/useMotionEffects';
import { Button, IconButton, Input, Surface, Status, type IconButtonProps } from './components/ui/primitives';
import { BottomSheet } from './components/ui/BottomSheet';
import { SplashScreen } from './screens/SplashScreen';
import type { SavedAddress } from './components/organisms/ProfileAddresses';

const ProviderDirectory = lazy(() => import('./components/organisms/ProviderDirectory').then((module) => ({ default: module.ProviderDirectory })));
const BookingLocationMap = lazy(() => import('./components/organisms/BookingLocationMap').then((module) => ({ default: module.BookingLocationMap })));
const BookingLocationShare = lazy(() => import('./components/organisms/BookingLocationShare').then((module) => ({ default: module.BookingLocationShare })));
const ServiceAdmin = lazy(() => import('./components/organisms/ServiceAdmin').then((module) => ({ default: module.ServiceAdmin })));
const AdminUserManagement = lazy(() => import('./components/organisms/AdminUserManagement').then((module) => ({ default: module.AdminUserManagement })));
const WorkerDocuments = lazy(() => import('./components/organisms/WorkerDocuments').then((module) => ({ default: module.WorkerDocuments })));
const ProfileEditor = lazy(() => import('./components/organisms/ProfileEditor').then((module) => ({ default: module.ProfileEditor })));
const ProfileAddresses = lazy(() => import('./components/organisms/ProfileAddresses').then((module) => ({ default: module.ProfileAddresses })));
const RefundManager = lazy(() => import('./components/organisms/RefundManager').then((module) => ({ default: module.RefundManager })));
const AdminLogin = lazy(() => import('./components/organisms/AdminLogin').then((module) => ({ default: module.AdminLogin })));

const loginSchema = z.object({ email: z.string().email('Enter a valid email address.'), password: z.string().min(8, 'Password must be at least 8 characters.') });
type LoginCredentials = z.infer<typeof loginSchema>;
const photo = (name: string) => new URL(`./assets/figma/${name}`, import.meta.url).href;
const money = (amount: number) => `₹${amount.toLocaleString('en-IN')}`;
const titleCase = (value = '') => value.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());

type RazorpayResponse = { razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string };
type InvoiceDetail = {
  invoice_number: string;
  total_amount: number;
  payment_status: string;
  payment_method?: string | null;
  base_amount?: number;
  platform_fee_amount?: number;
  approved_addons?: Array<{ description: string; amount: number }>;
};
type RazorpayOptions = {
  key: string;
  amount: number;
  currency: string;
  order_id: string;
  name: string;
  description: string;
  prefill: { name: string; email: string; contact: string };
  handler: (response: RazorpayResponse) => void;
  modal: { ondismiss: () => void };
};

declare global {
  interface Window {
    Razorpay?: new (options: RazorpayOptions) => { open: () => void };
  }
}

function loadRazorpayCheckout(): Promise<void> {
  if (window.Razorpay) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://checkout.razorpay.com/v1/checkout.js';
    script.async = true;
    script.onload = () => window.Razorpay ? resolve() : reject(new Error('Payment checkout did not load.'));
    script.onerror = () => {
      script.remove();
      reject(new Error('Could not load payment checkout. Check your connection and retry.'));
    };
    document.head.appendChild(script);
  });
}

const customerLinks = [{ to: '/', label: 'Home', icon: Home }, { to: '/services', label: 'Services', icon: Wrench }, { to: '/bookings', label: 'Bookings', icon: CalendarDays }, { to: '/notifications', label: 'Alerts', icon: Bell }, { to: '/profile', label: 'Profile', icon: UserRound }];
const workerLinks = [{ to: '/', label: 'Home', icon: Home }, { to: '/jobs', label: 'Requests', icon: BriefcaseBusiness }, { to: '/bookings', label: 'History', icon: CalendarDays }, { to: '/notifications', label: 'Alerts', icon: Bell }, { to: '/profile', label: 'Profile', icon: UserRound }];
const agencyLinks = [{ to: '/', label: 'Overview', icon: Activity }, { to: '/bookings', label: 'Bookings', icon: CalendarDays }, { to: '/workers', label: 'Worker approval', icon: Users }, { to: '/admin/users', label: 'Users', icon: Users }, { to: '/admin/services', label: 'Services', icon: Wrench }, { to: '/analytics', label: 'Analytics', icon: Activity }, { to: '/profile', label: 'Profile', icon: UserRound }];

function App() {
  useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const { user, setUser, clearUser } = useAuthStore();
  const reduced = useReducedMotion();
  const [checking, setChecking] = useState(Boolean(getAccessToken()));
  const role = user?.role === 'worker' ? 'worker' : 'customer';
  const links = user?.role === 'agency' ? agencyLinks : role === 'worker' ? workerLinks : customerLinks;
  const [supportOpen, setSupportOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const { theme } = useThemeStore();
  const online = useOnlineStatus();
  const notificationQuery = useQuery({
    queryKey: ['notifications', user?.id],
    queryFn: () => api<NotificationItem[]>('/notifications'),
    enabled: Boolean(user),
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
  });
  const unreadNotificationCount = notificationQuery.data?.filter((item) => !item.read).length ?? 0;
  useMotionEffects();

  useEffect(() => {
    const apply = () => {
      document.documentElement.dataset.theme = resolveTheme(theme);
      const meta = document.querySelector<HTMLMetaElement>('meta[name="color-scheme"]');
      if (meta) meta.content = theme === 'system' ? 'light dark' : theme;
    };
    apply();
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const onStorage = (event: StorageEvent) => {
      if (event.key === 'worker-connect.theme') void useThemeStore.persist.rehydrate();
    };
    media.addEventListener('change', apply);
    window.addEventListener('storage', onStorage);
    return () => {
      media.removeEventListener('change', apply);
      window.removeEventListener('storage', onStorage);
    };
  }, [theme]);
  useEffect(() => {
    document.documentElement.lang = i18n.language;
  }, [i18n.language]);
  useEffect(() => {
    const segment = location.pathname.split('/')[1];
    document.title = segment ? `${titleCase(segment)} | Daily Utility` : 'Daily Utility';
  }, [location.pathname]);
  useEffect(() => {
    if (!getAccessToken()) return;
    api<User>('/auth/me').then(setUser).catch(() => { setAccessToken(''); clearUser(); }).finally(() => setChecking(false));
    // Session restoration runs once at app startup.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const logout = () => { setAccessToken(''); clearUser(); toast.success('You’re signed out.'); navigate('/login'); };
  const goBack = () => {
    const fallbacks: Array<[RegExp, string]> = [
      [/^\/service\/[^/]+$/, '/services'],
      [/^\/booking\/[^/]+$/, '/bookings'],
      [/^\/admin\/(?:users|services)$/, '/'],
      [/^\/(?:services|bookings|jobs|notifications|profile|workers|analytics|settings)$/, '/'],
    ];
    const fallback = fallbacks.find(([pattern]) => pattern.test(location.pathname))?.[1] || '/';
    if (location.key === 'default') navigate(fallback);
    else navigate(-1);
  };
  if (checking) return <div className="boot"><img src={photo('logo.webp')} alt="" /><span>Daily Utility</span></div>;
  const isAuth = ['/login', '/register', '/onboarding', '/forgot-password', '/admin/login'].includes(location.pathname);
  return <LazyMotion features={domAnimation} strict><div className="app-frame" inert={chatOpen || undefined}>
    {!online && <div className="offline-banner" role="status">{tx('You’re offline. Showing saved service information.')}</div>}
    {!isAuth && <>
      <aside className="sidebar" aria-label="Main navigation">
        <div className="brand"><img src={photo('logo.webp')} alt="" /><span>daily<span>utility</span></span></div>
        <p className="nav-caption">{tx('WORKSPACE')}</p>{links.map(({ to, label, icon: Icon }) => <NavLink end={to === '/'} to={to} className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`} key={to}><Icon size={19} strokeWidth={1.8} /><span>{tx(label)}</span>{to === '/notifications' && unreadNotificationCount > 0 && <i className="nav-dot" />}</NavLink>)}
        <div className="side-help"><span className="help-icon"><Headphones size={19} /></span><b>{tx('Need a hand?')}</b><small>{tx('We’re here to help.')}</small><button onClick={() => setSupportOpen(true)}>{tx('Visit help centre')} <ArrowRight size={14} /></button></div>
        <button className="profile-mini" onClick={() => navigate('/profile')}><span className="avatar">{initials(user?.name)}</span><span><b>{user?.name || 'Guest'}</b><small>{titleCase(user?.role || 'visitor')}</small></span><ChevronRight size={16} /></button>
      </aside>
      <header className="topbar"><div className="topbar-left"><IconButton className="page-back-button" label="Go back" onClick={goBack}><ArrowLeft/></IconButton><span className="breadcrumb">{tx(titleCase(location.pathname.split('/')[1] || 'Home'))}</span></div><div className="topbar-actions"><button className="location-chip" aria-label="Coimbatore, Tamil Nadu provider directory" onClick={() => navigate('/services?directory=coimbatore#providers')}><MapPin size={16} /><span>Coimbatore, Tamil Nadu</span><ChevronRight size={14} /></button><ThemeSwitch /><IconButton label={unreadNotificationCount ? `Open notifications, ${unreadNotificationCount} unread` : 'Open notifications'} onClick={() => navigate('/notifications')}><Bell />{unreadNotificationCount > 0 && <i className="badge-dot" />}</IconButton><button className="top-avatar" onClick={() => navigate('/profile')}><span aria-hidden="true">{initials(user?.name)}</span><span className="sr-only">Open profile</span></button></div></header>
    </>}
    <main className={`${isAuth ? 'auth-main' : 'main-content'}`}>
      <AnimatePresence mode="wait"><m.div key={location.pathname} variants={pageVariants} initial={reduced ? 'reducedInitial' : 'initial'} animate={reduced ? 'reducedAnimate' : 'animate'} exit={reduced ? 'reducedExit' : 'exit'}>
        <Suspense fallback={<div className="screen-stack" role="status" aria-live="polite">{tx('Loading section…')}</div>}>
        <Routes>
          <Route path="/login" element={<Login onLogin={setUser} />} /><Route path="/admin/login" element={<AdminLogin />} /><Route path="/register" element={<Register onLogin={setUser} />} />
          <Route path="/splash" element={<SplashScreen logo={photo('logo.webp')} />} /><Route path="/onboarding" element={<Onboarding />} /><Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/" element={user?.role === 'agency' ? <AgencyDashboard /> : user?.role === 'worker' ? <WorkerDashboard user={user} /> : <HomeScreen user={user} onSupport={() => setChatOpen(true)} />} />
          <Route path="/services" element={<Services />} /><Route path="/service/:id" element={<ServiceDetail />} /><Route path="/jobs" element={<WorkerDashboard user={user} />} />
          <Route path="/bookings" element={<Bookings />} /><Route path="/booking/:id" element={<BookingDetail />} />
          <Route path="/notifications" element={<Notifications user={user} />} /><Route path="/profile" element={<Profile user={user} onLogout={logout} />} />
          <Route path="/workers" element={<WorkerApproval />} /><Route path="/analytics" element={<AgencyAnalytics />} />
          <Route path="/admin/users" element={<AdminUserManagement user={user} />} />
          <Route path="/admin/services" element={<ServiceAdmin />} />
          <Route path="/settings" element={<SettingsScreen onLogout={logout} />} /><Route path="*" element={<HomeScreen user={user} onSupport={() => setChatOpen(true)} />} />
        </Routes>
        </Suspense>
      </m.div></AnimatePresence>
    </main>
    {!isAuth && <nav className="bottom-nav" aria-label={tx('Mobile navigation')}>{links.map(({ to, label, icon: Icon }) => <NavLink end={to === '/'} to={to} key={to} className={({ isActive }) => `bottom-link ${isActive ? 'active' : ''}`}><span><Icon size={20} /></span><small>{tx(label)}</small></NavLink>)}</nav>}
    {!isAuth && <button className="support-fab" aria-label={tx('Help')} title={tx('Open voice assistant')} onClick={() => setChatOpen(true)}><Headphones size={20} /><span>{tx('Help')}</span></button>}
    <BottomSheet open={supportOpen} onOpenChange={setSupportOpen} title={tx('Help centre')}><div className="sheet-help"><Headphones /><h3>{tx('Here when you need us')}</h3><p>{tx('Browse booking help, call our support team, or talk to the Daily Utility assistant.')}</p><Button onClick={() => { setSupportOpen(false); setChatOpen(true); }}>{tx('Ask the assistant')}</Button></div></BottomSheet>
  </div>
  {chatOpen && <Assistant user={user} onNavigate={() => setChatOpen(false)} onClose={() => setChatOpen(false)} />}
  </LazyMotion>;
}

function initials(name?: string) { return (name || 'Guest').split(' ').map((part) => part[0]).slice(0, 2).join('').toUpperCase(); }
function ThemeSwitch() { const { theme, setTheme } = useThemeStore(); return <IconButton label={tx(`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`)} onClick={() => setTheme(resolveTheme(theme) === 'dark' ? 'light' : 'dark')}>{resolveTheme(theme) === 'dark' ? <Sun /> : <Moon />}</IconButton>; }
function Greeting({ user, eyebrow }: { user?: User | null; eyebrow: string }) { return <div><p className="eyebrow">{tx(eyebrow)}</p><h1 className="page-heading">{tx('Good morning, {{name}}', { name: user?.name?.split(' ')[0] || 'there' })} <span>☀</span></h1><p className="subheading">{tx('Your home, our responsibility.')}</p></div>; }
function HomeScreen({ user, onSupport }: { user?: User | null; onSupport: () => void }) {
  const [query, setQuery] = useState(''); const navigate = useNavigate(); const [suggestions, setSuggestions] = useState<string[]>([]);
  const { data: services, error: serviceError } = useServices();
  const search = (value: string) => { setQuery(value); setSuggestions(value ? (services || []).filter((service) => `${service.name} ${service.category}`.toLowerCase().includes(value.toLowerCase())).slice(0, 4).map((service) => service.name) : []); };
  return <div className="screen-stack">
    <section className="search-wrap home-search"><Search size={19} /><input aria-label={tx('Search services')} value={query} onChange={(event) => search(event.target.value)} onKeyDown={(event) => event.key === 'Enter' && navigate(`/services?q=${encodeURIComponent(query)}`)} placeholder={tx('What service do you need today?')} /><button className="search-submit" aria-label={tx('Search')} onClick={() => navigate(`/services?q=${encodeURIComponent(query)}`)}><ArrowRight size={18} /></button>{suggestions.length > 0 && <div className="autocomplete" role="listbox">{suggestions.map((item) => <button role="option" key={item} onClick={() => { setQuery(item); setSuggestions([]); navigate(`/services?q=${encodeURIComponent(item)}`); }}><Search size={15} />{item}<ArrowRight size={15} /></button>)}</div>}</section>
    <section className="welcome-row"><Greeting user={user} eyebrow="YOUR LOCAL HELP, MADE SIMPLE" /><button className="address-link" onClick={() => navigate('/services?directory=coimbatore#providers')}><MapPin size={17} /><span><small>{tx('LOCAL SAMPLE DIRECTORY')}</small><b>Coimbatore, Tamil Nadu</b></span><ChevronRight size={17} /></button></section>
    <section className="hero-card"><div className="hero-copy"><span className="hero-label"><Sparkles size={14} /> {tx('DAILY UTILITY SERVICES')}</span><h2>{tx('Make home feel')}<br />{tx('like home again.')}</h2><p>{tx('Find the right professional for your home.')}</p><Button onClick={() => navigate('/services')}>{tx('Explore services')} <ArrowRight size={16} /></Button></div><img src={photo('home-hero.webp')} alt={tx('A bright, welcoming living room')} fetchPriority="high" /></section>
    <section><SectionHeader title="What do you need today?" action="View all" onAction={() => navigate('/services')} /><div className="category-grid">{[...new Set((services||[]).map((service)=>service.category))].slice(0,4).map((name,index)=><button className="category-item" key={name} onClick={()=>navigate(`/services?category=${encodeURIComponent(name)}`)}><span>{['✦','◉','⌁','◌'][index]}</span><b>{name}</b></button>)}</div></section>
    <section><SectionHeader title="Popular around you" action="See all" onAction={() => navigate('/services')} />{serviceError?<p role="alert" className="form-error">{serviceError.message}</p>:services?.length ? <div className="service-grid">{services.slice(0, 3).map((service, index) => <ServiceCard key={service.id} service={service} image={index === 0 ? 'home-cleaning.webp' : index === 1 ? 'plumber.webp' : 'professional.webp'} />)}</div> : <p role="status">Services will appear here when the catalogue is available.</p>}</section>
    <ProviderDirectory compact />
    <section className="trust-strip"><span><ShieldCheck size={20} /></span><div><b>{tx('People you can trust')}</b><small>{tx('Every professional is verified and community rated.')}</small></div><button onClick={onSupport}>{tx('Learn more')} <ArrowRight size={15} /></button></section>
  </div>;
}
function SectionHeader({ title, action, onAction }: { title: string; action: string; onAction: () => void }) { return <div className="section-header"><h2>{tx(title)}</h2><button onClick={onAction}>{tx(action)}<ArrowRight size={15} /></button></div>; }
function useServices() { return useQuery<Service[]>({ queryKey: ['services'], queryFn: () => api<Service[]>('/services') }); }
function ServiceCard({ service, image }: { service: Service; image: string }) { const navigate = useNavigate(); return <button className="service-card" onClick={() => navigate(`/service/${service.id}`)}><img src={photo(image)} alt="" loading="lazy" /><span className="service-card-body"><small>{service.category}</small><b>{service.name}</b><span className="rating"><Star size={14} fill="currentColor" /> {service.review_count ? service.rating : tx('New')} <i>({tx('{{count}} reviews', { count: service.review_count || 0 })})</i></span><strong>{service.is_free ? tx('Free') : `${tx('From')} ${money(service.base_price)}`}</strong></span></button>; }
function Services() {
  const reduced = useReducedMotion();
 const [params]=useSearchParams();
 const [filter,setFilter]=useState(params.get('category')||'All');
 const [q,setQ]=useState(params.get('q')||'');
 const [locationText,setLocationText]=useState(params.get('location')||'');
 const [locationQuery,setLocationQuery]=useState(params.get('location')||'');
 const [coordinates,setCoordinates]=useState<{latitude:number;longitude:number}|null>(null);
 const [locationError,setLocationError]=useState('');
 const locationParams=new URLSearchParams();
 if(locationQuery)locationParams.set('location',locationQuery);
 if(coordinates){locationParams.set('latitude',String(coordinates.latitude));locationParams.set('longitude',String(coordinates.longitude));}
 const serviceQuery=useQuery({
   queryKey:['services','location-filter',locationQuery,coordinates?.latitude,coordinates?.longitude],
   queryFn:()=>api<Service[]>(`/services${locationParams.size?`?${locationParams.toString()}`:''}`),
 });
 const catalogServices=serviceQuery.data||[];
 const categories=['All',...new Set(catalogServices.map((service)=>service.category))];
 const [aiResults,setAiResults]=useState<Service[]|null>(null);
 const [summary,setSummary]=useState('');
 const [searching,setSearching]=useState(false);
 const [locating,setLocating]=useState(false);
 const runSearch=async()=>{
  if(!q.trim())return;
  setSearching(true);
  try{const result=await api<{results:Service[];summary:string;ai_used:boolean}>('/ai/search',{method:'POST',body:{query:q,limit:8}});setAiResults(result.results);setSummary(result.summary);}
  catch(cause){setAiResults(catalogServices.filter((service)=>`${service.name} ${service.category} ${service.description}`.toLowerCase().includes(q.toLowerCase())));setSummary('AI search is unavailable. Showing matching services from the current catalogue.');toast.error(cause instanceof Error?cause.message:'AI search could not connect.');}
  finally{setSearching(false);}
 };
 const useGps=async()=>{
   setLocationError('');
   setLocating(true);
   try{
     setCoordinates(await getCurrentCoordinates({
       unavailable:'GPS location is not available in this browser. Enter your area manually.',
       denied:'Location permission was denied. Allow it in your browser settings or enter your area manually.',
       failed:'Could not get GPS location. Enter your area manually or try again.',
     }));
     setLocationQuery('');
     setLocationText('');
     setAiResults(null);
   }catch(cause){
     setLocationError(cause instanceof Error?cause.message:'Could not get GPS location.');
   }finally{
     setLocating(false);
   }
 };
 useEffect(()=>{if(params.get('q'))void runSearch();if(window.location.hash==='#providers')requestAnimationFrame(()=>document.getElementById('providers')?.scrollIntoView({block:'start'}));},[]);
 const availableAiIds=new Set(catalogServices.map((service)=>service.id));
 const services=(aiResults||catalogServices).filter((service)=>(aiResults===null||availableAiIds.has(service.id))&&(filter==='All'||service.category===filter)&&(aiResults!==null||!q||`${service.name} ${service.category}`.toLowerCase().includes(q.toLowerCase())));
 return <div className="screen-stack">
   <div className="search-wrap catalog-search"><Search size={18}/><input aria-label={tx('Search all services')} value={q} onChange={(event)=>{setQ(event.target.value);setAiResults(null);setSummary('');}} onKeyDown={(event)=>event.key==='Enter'&&void runSearch()} placeholder={tx('Search plumbing, cleaning...')}/><IconButton label={tx(searching?'Searching':'Search with AI')} onClick={()=>void runSearch()} disabled={searching}><Sparkles size={17}/></IconButton></div>
   <PageTitle eyebrow="FIND YOUR PROFESSIONAL" title="All services" description="Skilled local help for the things that make a house a home."/>
   <section className="service-location-filter" aria-label="Service location filter">
     <label className="field"><span>{tx('Find services near you')}</span><input aria-label={tx('Filter services by location')} placeholder={tx('Enter your area, city, or district')} value={locationText} onChange={(event)=>setLocationText(event.target.value)} onKeyDown={(event)=>event.key==='Enter'&&(setLocationQuery(locationText.trim()),setCoordinates(null),setAiResults(null))}/></label>
     <Button kind="secondary" disabled={locating} onClick={()=>{setLocationQuery(locationText.trim());setCoordinates(null);setAiResults(null);}}>{locationQuery?'Update area':'Filter by area'}</Button>
     <Button kind="secondary" disabled={locating} onClick={()=>void useGps()}><MapPin size={16}/>{locating?'Finding you…':'Use GPS location'}</Button>
   </section>
   {locationError&&<p role="alert" className="form-error">{locationError}</p>}
   {serviceQuery.error&&<p role="alert" className="form-error">{serviceQuery.error instanceof Error?serviceQuery.error.message:'Could not filter by this location.'}</p>}
   {summary&&<p className="search-summary" role="status">{summary}</p>}
   <div className="filter-row" role="tablist" aria-label={tx('Service categories')}>{categories.map((category)=><button role="tab" aria-selected={filter===category} className={filter===category?'selected':''} key={category} onClick={()=>setFilter(category)}>{tx(category)}</button>)}</div>
   {serviceQuery.isFetching&&<p role="status">{tx('Finding nearby services…')}</p>}
   <m.div className="service-grid catalog-grid" variants={listVariants} initial={reduced ? false : 'hidden'} animate="visible">{services.map((service,i)=><m.div key={service.id} variants={itemVariants}><ServiceCard service={service} image={i%2?'plumber.webp':'home-cleaning.webp'} /></m.div>)}</m.div>
   {services.length===0&&!serviceQuery.isFetching&&<EmptyState title="No services match" detail={locationQuery||coordinates?'No approved professionals were found near this location. Try another area or use GPS.':'Try a different search or category.'}/>}
   <ProviderDirectory />
 </div>;
}
function ServiceDetail() {
  const navigate = useNavigate();
  const { id } = useParams();
  const { data: services, isPending, error } = useServices();
  const service = services?.find((item) => item.id === Number(id));
  const [sheet, setSheet] = useState(false);
  if (isPending) return <div className="screen-stack"><PageTitle eyebrow="SERVICE DETAILS" title="Loading service…" description="Checking the current service catalogue."/><SkeletonList/></div>;
  if (error) return <div className="screen-stack"><PageTitle eyebrow="SERVICE DETAILS" title="Service unavailable" description={error.message}/><Button onClick={() => navigate('/services')}>{tx('Browse services')}</Button></div>;
  if (!service) return <EmptyState title="Service not found" detail="This service may have been removed from the catalogue." action={<Button onClick={() => navigate('/services')}>{tx('Browse services')}</Button>} />;
  return <div className="screen-stack"><button className="back-link" onClick={() => navigate('/services')}><ArrowLeft size={17}/> {tx('All services')}</button><div className="detail-hero"><img src={photo('service-team.webp')} alt={tx('Daily Utility professional ready to help')} fetchPriority="high"/><div><span className="eyebrow">{tx(service.category.toUpperCase())}</span><h1>{service.name}</h1><p>{service.description}</p><span className="rating"><Star size={15} fill="currentColor"/>{service.rating || tx('New')} <i>({tx('{{count}} reviews', { count: service.review_count || 0 })})</i></span></div></div><div className="two-column"><Surface><h2>What’s included</h2><ul className="included-list"><li><Check/> Skilled, verified professional</li><li><Check/> Upfront pricing before work begins</li><li><Check/> Support throughout your booking</li></ul></Surface><Surface><span className="eyebrow">{tx(service.is_free?'NO CHARGE':'STARTING FROM')}</span><h2>{service.is_free?tx('Free'):`${money(service.base_price)} / ${tx('visit')}`}</h2><p>{tx(service.is_free?'This service is offered at no charge.':'Final price depends on the work required. Your professional confirms any changes first.')}</p><Button onClick={() => setSheet(true)}>{tx('Book this service')} <ArrowRight size={16}/></Button></Surface></div><BottomSheet open={sheet} onOpenChange={setSheet} title={tx('Choose a time')}><BookingRequest service={service} onDone={() => setSheet(false)}/></BottomSheet></div>;
}
function PageTitle({eyebrow,title,description}:{eyebrow:string;title:string;description:string}) { return <header className="page-title"><span className="eyebrow">{tx(eyebrow)}</span><h1>{tx(title)}</h1><p>{tx(description)}</p></header>; }
function BookingRequest({service,onDone}:{service:Service;onDone:()=>void}) {
  const { user } = useAuthStore();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [date,setDate]=useState('');
  const [bookingType,setBookingType]=useState<'scheduled'|'instant'>('scheduled');
  const [address,setAddress]=useState('');
  const [selectedAddress,setSelectedAddress]=useState('');
  const [savedAddresses,setSavedAddresses]=useState<SavedAddress[]>([]);
  const [coordinates,setCoordinates]=useState<{latitude:number|null;longitude:number|null}>({latitude:null,longitude:null});
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [locating,setLocating]=useState(false);
  useEffect(()=>{
    if(user?.role!=='customer')return;
    api<SavedAddress[]>('/addresses').then(setSavedAddresses).catch((cause:unknown)=>toast.error(cause instanceof Error?cause.message:'Saved addresses are unavailable.'));
  },[user?.id,user?.role]);
  const submit=async(e:React.FormEvent)=>{
    e.preventDefault();
    setBusy(true);
    setError('');
    try{
      if((coordinates.latitude===null)!==(coordinates.longitude===null))throw new Error(tx('Enter both coordinates, or clear both fields.'));
      const created = await api<Booking>('/bookings',{method:'POST',body:{
        service_id:service.id,
        booking_type:bookingType,
        ...(bookingType==='scheduled'?{scheduled_at:new Date(date).toISOString()}:{}),
        address,
        latitude:coordinates.latitude,
        longitude:coordinates.longitude,
      }});
      await queryClient.invalidateQueries({queryKey:['notifications',user?.id]});
      toast.success(tx(bookingType==='instant'?'Your instant service request is on its way.':'Your scheduled service request is on its way.'));
      onDone();
      navigate('/bookings', { state: { bookingId: created.id } });
    }catch(cause){const message=cause instanceof Error?cause.message:'Could not submit the booking.';setError(message);toast.error(message);}
    finally{setBusy(false);}
  };
  const captureLocation=async()=>{
    setError('');
    setLocating(true);
    try{
      setCoordinates(await getCurrentCoordinates({
        unavailable:'GPS location is not available in this browser. Enter coordinates manually.',
        denied:'Location permission was denied. Allow it in browser settings or enter coordinates manually.',
        failed:'Could not get GPS location. Enter coordinates manually or try again.',
      }));
      toast.success('GPS coordinates added to this booking.');
    }catch(cause){
      setError(cause instanceof Error?cause.message:'Could not get GPS location.');
    }finally{
      setLocating(false);
    }
  };
  return <form className="sheet-form" onSubmit={submit}>
    <p>{tx('Book')} <b>{service.name}</b>{service.is_free?` — ${tx('this service is free.')}`:'.'} {tx('Choose a time and confirm the service address.')}</p>
    <div className="booking-mode-toggle" role="group" aria-label={tx('Booking time')}>
      <button type="button" className={bookingType==='scheduled'?'selected':''} aria-pressed={bookingType==='scheduled'} onClick={()=>setBookingType('scheduled')}><CalendarDays size={16}/> {tx('Schedule')}</button>
      <button type="button" className={bookingType==='instant'?'selected':''} aria-pressed={bookingType==='instant'} onClick={()=>setBookingType('instant')}><Clock3 size={16}/> {tx('Book now')}</button>
    </div>
    {bookingType==='scheduled'&&<Input label="Preferred date and time" type="datetime-local" required value={date} onChange={(event)=>setDate(event.target.value)}/>}
    {savedAddresses.length>0&&<label className="field"><span>{tx('Choose a saved address')}</span><select aria-label={tx('Choose a saved address')} value={selectedAddress} onChange={(event)=>{const selected=savedAddresses.find((item)=>item.id===event.target.value);setSelectedAddress(event.target.value);if(selected){setAddress(selected.address);setCoordinates({latitude:selected.latitude??null,longitude:selected.longitude??null});}}}><option value="">{tx('Enter another address')}</option>{savedAddresses.map((item)=><option value={item.id} key={item.id}>{item.label} · {item.address}</option>)}</select></label>}
    <Input label="Service address (required)" required placeholder="Street, area, city" value={address} onChange={(event)=>{setSelectedAddress('');setAddress(event.target.value);}}/>
    <div className="booking-location-tools"><Button kind="secondary" type="button" disabled={locating} onClick={() => void captureLocation()}><MapPin size={16}/>{tx(locating?'Getting GPS…':'Use current location')}</Button><small>{tx('Location is only attached to this booking when you request it. Your address can still be entered manually.')}</small></div>
    <div className="booking-coordinate-grid"><Input label="Latitude (optional)" type="number" min="-90" max="90" step="any" value={coordinates.latitude??''} onChange={(event)=>setCoordinates((current)=>({...current,latitude:event.target.value.trim()?Number(event.target.value):null}))}/><Input label="Longitude (optional)" type="number" min="-180" max="180" step="any" value={coordinates.longitude??''} onChange={(event)=>setCoordinates((current)=>({...current,longitude:event.target.value.trim()?Number(event.target.value):null}))}/></div>
    {error&&<p role="alert" className="form-error">{error}</p>}
    <Button type="submit" disabled={busy}>{tx(busy?'Sending request…':bookingType==='instant'?'Request instant service':'Schedule service')} <ArrowRight size={16}/></Button>
  </form>;
}
function Bookings() {
  const [rows, setRows] = useState<Booking[]>([]);
  const [workers, setWorkers] = useState<AgencyWorker[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [filter, setFilter] = useState<'all' | 'upcoming' | 'completed'>('all');
  const [assignments, setAssignments] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState('');
  const { user } = useAuthStore();
  const navigate = useNavigate();

  useEffect(() => {
    let active = true;
    const loadBookings = () => api<Booking[]>('/bookings').then((items) => {
      if (active) {
        setRows(items);
        setLoadError('');
      }
    }).catch((cause: unknown) => {
      if (active) setLoadError(cause instanceof Error ? cause.message : 'Could not load bookings.');
    }).finally(() => {
      if (active) setLoading(false);
    });
    void loadBookings();
    const refreshTimer = window.setInterval(() => void loadBookings(), 10000);
    if (user?.role === 'agency') {
      api<AgencyWorker[]>('/agency/workers').then(setWorkers).catch((cause: unknown) => toast.error(cause instanceof Error ? cause.message : 'Could not load workers.'));
    }
    return () => {
      active = false;
      window.clearInterval(refreshTimer);
    };
  }, [user?.role]);

  const assign = async (booking: Booking) => {
    const workerId = assignments[booking.id];
    if (!workerId) return;
    setBusy(booking.id);
    try {
      const updated = await api<Booking>(`/bookings/${booking.id}/assign`, { method: 'POST', body: { worker_id: workerId } });
      setRows((current) => current.map((item) => item.id === booking.id ? updated : item));
      toast.success('Professional assigned.');
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not assign this booking.');
    } finally {
      setBusy('');
    }
  };

  const visible = rows.filter((row) => filter === 'all' || (filter === 'completed' ? ['completed', 'closed'].includes(row.status) : !['completed', 'closed', 'cancelled'].includes(row.status)));
  return <div className="screen-stack">
    <PageTitle eyebrow="YOUR HOME, IN GOOD HANDS" title={user?.role === 'agency' ? 'Bookings to manage' : 'My bookings'} description="Follow service requests from assignment through completion."/>
    <div className="booking-tabs">{(['all', 'upcoming', 'completed'] as const).map((item) => <button key={item} className={filter === item ? 'selected' : ''} aria-pressed={filter === item} onClick={() => setFilter(item)}>{tx(item === 'all' ? 'All bookings' : titleCase(item))}</button>)}</div>
    {loading ? <SkeletonList/> : loadError ? <p role="alert" className="form-error">{loadError}</p> : visible.length ? <div className="booking-list">{visible.map((booking) => <article className="booking-list-item" key={booking.id}>
      <button className="booking-card" onClick={() => navigate(`/booking/${booking.id}`)}><span className="booking-icon"><Wrench/></span><span className="booking-main"><b>{booking.service}</b><small>{booking.code} · {new Date(booking.date).toLocaleDateString('en-IN', { dateStyle: 'medium' })}</small><span><MapPin size={14}/>{booking.address}</span></span><Status value={booking.status}/><strong>{money(booking.amount)}</strong><ChevronRight/></button>
      {user?.role === 'agency' && booking.status === 'pending' && <div className="booking-assign">
        <label>{tx('Assign approved worker')}
          <select aria-label={tx('Assign worker to {{booking}}', { booking: booking.code })} value={assignments[booking.id] || ''} onChange={(event) => setAssignments({ ...assignments, [booking.id]: event.target.value })}>
            <option value="">{tx('Select an online worker for {{service}}', { service: booking.worker_category || booking.service })}</option>{workers.filter((worker) => worker.is_active && worker.worker_profile?.is_available && worker.worker_profile?.verification_status === 'Approved' && (!booking.worker_category || (worker.worker_profile?.categories || [worker.worker_profile?.category || '']).some((category) => category.toLowerCase() === booking.worker_category?.toLowerCase()))).map((worker) => <option value={worker.id} key={worker.id}>{worker.name} · {worker.worker_profile?.category} · {tx('Online')}</option>)}
          </select>
        </label>
        <Button disabled={!assignments[booking.id] || busy === booking.id} onClick={() => void assign(booking)}>{tx(busy === booking.id ? 'Assigning…' : 'Assign')}</Button>
      </div>}
    </article>)}</div> : <EmptyState title="No bookings found" detail="Browse the service catalogue to get started." action={<Button onClick={() => navigate('/services')}>Explore services</Button>}/>}
  </div>;
}
function BookingDetail() {
  const navigate = useNavigate();
  const { id = '' } = useParams();
  const { user } = useAuthStore();
  const [booking, setBooking] = useState<Booking | null>(null);
  const [invoice, setInvoice] = useState<InvoiceDetail | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [paymentBusy, setPaymentBusy] = useState(false);
  const [paymentStarted, setPaymentStarted] = useState(false);
  const [paymentError, setPaymentError] = useState('');
  const [paymentMethod, setPaymentMethod] = useState<'cash' | 'online'>('online');
  const [showLocationMap, setShowLocationMap] = useState(true);
  const [liveLocation, setLiveLocation] = useState<Booking['location'] | null>(null);
  const [review, setReview] = useState<{ rating: number; comment: string } | null>(null);
  const [reviewRating, setReviewRating] = useState(5);
  const [reviewComment, setReviewComment] = useState('');
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewLoaded, setReviewLoaded] = useState(false);
  const [reviewError, setReviewError] = useState('');
  const [chargeBusy, setChargeBusy] = useState('');
  const [chargeDecisionNote, setChargeDecisionNote] = useState('');
  const paymentStatusQuery = useQuery({
    queryKey: ['payment-status', id],
    queryFn: () => api<{ status: string; payment_status: string; payment_method?: string | null }>(`/payments/${encodeURIComponent(id)}`),
    enabled: paymentStarted && Boolean(id),
    refetchInterval: (query) => ['paid', 'partially_refunded', 'refunded', 'failed'].includes(query.state.data?.status || '') ? false : 2000,
  });

  const refresh = async () => {
    const result = await api<Booking>(`/bookings/${encodeURIComponent(id)}`);
    setBooking(result);
    if (result.location) setLiveLocation(result.location);
    if (['completed', 'closed'].includes(result.status)) {
      try {
        setInvoice(await api<InvoiceDetail>(`/invoices/${encodeURIComponent(id)}`));
      } catch (cause) {
        setInvoice(null);
        setError(cause instanceof Error ? `Could not load the invoice: ${cause.message}` : 'Could not load the invoice.');
      }
    }
  };

  useEffect(() => {
    if (!paymentStatusQuery.data) return;
    setInvoice((current) => current
      ? { ...current, payment_status: paymentStatusQuery.data.payment_status }
      : current);
    if (paymentStatusQuery.data.status !== 'created') setPaymentError('');
    if (paymentStatusQuery.data.payment_method === 'cash') setPaymentMethod('cash');
  }, [paymentStatusQuery.data?.status, paymentStatusQuery.data?.payment_status, paymentStatusQuery.data?.payment_method]);

  useEffect(() => {
    refresh().catch((cause: unknown) => setError(cause instanceof Error ? cause.message : 'Could not load this booking.'));
  }, [id]);

  useEffect(() => {
    if (user?.role !== 'customer' || !booking || !['completed', 'closed'].includes(booking.status)) return;
    setReviewLoaded(false);
    api<{ rating: number; comment: string } | null>(`/bookings/${encodeURIComponent(booking.id)}/review`)
      .then((existing) => {
        setReview(existing);
        if (existing) {
          setReviewRating(existing.rating);
          setReviewComment(existing.comment);
        }
        setReviewLoaded(true);
      })
      .catch((cause: unknown) => {
        setReviewError(cause instanceof Error ? cause.message : 'Could not load your review.');
        setReviewLoaded(true);
      });
  }, [booking?.id, booking?.status, user?.role]);

  useEffect(() => {
    if (!getAccessToken()) return;
    let socket: WebSocket | undefined;
    let retryTimer = 0;
    let stopped = false;
    const connect = () => {
      if (stopped) return;
      const apiUrl = new URL(API_URL);
      const socketUrl = new URL(`${apiUrl.pathname}/ws/bookings/${encodeURIComponent(id)}/location`, apiUrl);
      socketUrl.protocol = apiUrl.protocol === 'https:' ? 'wss:' : 'ws:';
      socketUrl.searchParams.set('token', getAccessToken());
      socket = new WebSocket(socketUrl);
      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data) as { type?: string; data?: Booking['location'] };
          if (message.type === 'booking_update') {
            void refresh().catch((cause: unknown) => setError(cause instanceof Error ? cause.message : 'Could not refresh booking status.'));
          } else if (message.type === 'location' && message.data && Number.isFinite(message.data.latitude) && Number.isFinite(message.data.longitude)) {
            setLiveLocation(message.data);
          }
        } catch {
          setError('Received an unreadable live booking update. Reconnecting…');
        }
      };
      socket.onclose = () => {
        if (!stopped) retryTimer = window.setTimeout(connect, 2000);
      };
      socket.onerror = () => socket?.close();
    };
    connect();
    return () => {
      stopped = true;
      window.clearTimeout(retryTimer);
      socket?.close();
    };
  }, [id]);

  const updateStatus = async (status: string, method = 'PATCH') => {
    if (!booking) return;
    setBusy(true);
    setError('');
    try {
      await api(`/bookings/${booking.id}/${method === 'POST' ? status : 'status'}`, {
        method,
        ...(method === 'PATCH' ? { body: { status } } : {}),
      });
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not update this booking.');
    } finally {
      setBusy(false);
    }
  };
  const cancelAcceptedBooking = async () => {
    if (!booking) return;
    setBusy(true);
    setError('');
    try {
      await api(`/bookings/${encodeURIComponent(booking.id)}/cancel`, { method: 'POST' });
      await refresh();
      toast.success(tx('Booking cancelled. The customer was notified and another professional will be requested.'));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not cancel this booking.');
    } finally {
      setBusy(false);
    }
  };

  const decideCharge = async (chargeId: string, decision: 'approved' | 'rejected') => {
    setChargeBusy(chargeId);
    setError('');
    try {
      await api(`/charges/${encodeURIComponent(chargeId)}/decision`, {
        method: 'PATCH',
        body: { decision, note: chargeDecisionNote.trim() },
      });
      setChargeDecisionNote('');
      await refresh();
      toast.success(tx(decision === 'approved' ? 'Additional charge approved.' : 'Additional charge rejected.'));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not decide this additional charge.');
    } finally {
      setChargeBusy('');
    }
  };

  const shareBooking = async () => {
    if (!booking) return;
    const details = [
      `Daily Utility booking ${booking.code}`,
      `${tx('Service')}: ${booking.service}`,
      `${tx('Status')}: ${tx(booking.status.replaceAll('_', ' '))}`,
      booking.worker ? `${tx('Professional')}: ${booking.worker}` : '',
      `${tx('Scheduled')}: ${new Date(booking.date).toLocaleString(i18n.language, { dateStyle: 'medium', timeStyle: 'short' })}`,
      `${tx('Address')}: ${booking.address}`,
    ].filter(Boolean).join('\n');
    try {
      if (navigator.share) {
        await navigator.share({ title: tx('Daily Utility booking'), text: details });
      } else if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(details);
        toast.success(tx('Booking details copied to clipboard.'));
      } else {
        throw new Error('Sharing is not available in this browser.');
      }
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === 'AbortError') return;
      toast.error(cause instanceof Error ? cause.message : tx('Could not share booking details.'));
    }
  };

  const confirmCashPayment = async () => {
    if (!booking) return;
    setPaymentBusy(true);
    setPaymentError('');
    try {
      const result = await api<{ payment_status: string; payment_method: string }>(`/payments/${encodeURIComponent(booking.id)}/cash/confirm`, { method: 'POST' });
      setInvoice((current) => current ? { ...current, payment_status: result.payment_status, payment_method: result.payment_method } : current);
      toast.success('Cash payment confirmed and recorded.');
    } catch (cause) {
      setPaymentError(cause instanceof Error ? cause.message : 'Could not confirm cash payment.');
    } finally {
      setPaymentBusy(false);
    }
  };

  const submitReview = async () => {
    if (!booking) return;
    setReviewBusy(true);
    setReviewError('');
    try {
      const saved = await api<{ rating: number; comment: string }>(`/bookings/${encodeURIComponent(booking.id)}/review`, {
        method: 'POST',
        body: { rating: reviewRating, comment: reviewComment.trim() },
      });
      setReview(saved);
      setReviewLoaded(true);
      toast.success(tx('Thank you for sharing your review.'));
    } catch (cause) {
      setReviewError(cause instanceof Error ? cause.message : 'Could not submit your review.');
    } finally {
      setReviewBusy(false);
    }
  };

  const startPayment = async () => {
    if (!booking || !invoice) return;
    setPaymentBusy(true);
    setPaymentError('');
    try {
      const order = await api<{
        key_id: string;
        order_id: string;
        amount: number;
        currency: string;
        invoice_number: string;
        prefill: { name: string; email: string; contact: string };
      }>(`/payments/orders/${encodeURIComponent(booking.id)}`, { method: 'POST' });
      await loadRazorpayCheckout();
      if (!window.Razorpay) throw new Error('Payment checkout is unavailable. Please retry.');
      const checkout = new window.Razorpay({
        key: order.key_id,
        amount: order.amount,
        currency: order.currency,
        order_id: order.order_id,
        name: 'Daily Utility',
        description: `Invoice ${order.invoice_number}`,
        prefill: order.prefill,
        handler: (response) => {
          void (async () => {
            try {
              await api('/payments/verify', {
                method: 'POST',
                body: {
                  booking_id: booking.id,
                  razorpay_order_id: response.razorpay_order_id,
                  razorpay_payment_id: response.razorpay_payment_id,
                  razorpay_signature: response.razorpay_signature,
                },
              });
            } catch (cause) {
              setPaymentError(cause instanceof Error ? cause.message : 'Payment verification is still pending.');
            } finally {
              setPaymentStarted(true);
            }
          })();
        },
        modal: { ondismiss: () => undefined },
      });
      checkout.open();
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not start payment.';
      setPaymentError(message);
      toast.error(message);
    } finally {
      setPaymentBusy(false);
    }
  };

  if (!booking) return <div className="screen-stack"><PageTitle eyebrow="BOOKING DETAILS" title="Booking details" description={error || 'Loading booking…'} />{error && <p role="alert">{error}</p>}</div>;
  const statusAction: Record<string, string> = { accepted: 'on_the_way', on_the_way: 'arrived', arrived: 'in_progress', in_progress: 'completed', completed: 'closed' };
  const nextStatus = statusAction[booking.status];
  const active = ['accepted', 'on_the_way', 'arrived', 'in_progress'].includes(booking.status);
  const workStarted = booking.events?.find((event) => event.to_status === 'in_progress');
  const workFinished = booking.events?.find((event) => event.to_status === 'completed' || event.to_status === 'closed');
  const workEnd = workFinished ? new Date(workFinished.created_at) : new Date();
  const workMinutes = workStarted ? Math.max(0, Math.floor((workEnd.getTime() - new Date(workStarted.created_at).getTime()) / 60000)) : 0;
  return <div className="screen-stack">
    <button className="back-link" onClick={() => navigate('/bookings')}><ArrowLeft size={17}/> My bookings</button>
    <PageTitle eyebrow={booking.code} title={booking.service} description={`${new Date(booking.date).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })} · ${booking.address}`} />
    <Surface className="tracking-card">
      <div className="tracking-head"><span className="avatar large-avatar">{initials(booking.worker || 'Worker')}</span><div><b>{booking.worker || 'Professional being assigned'}</b><small>{booking.category || 'Daily Utility professional'}</small>{booking.worker_verification_status === 'Approved' && <Status value="Verified"/>}</div><Status value={booking.status}/></div>
      {booking.instructions && <div className="booking-customer-notes"><b>{tx('Customer notes')}</b><p>{booking.instructions}</p><small>{tx('Access or safety instructions shared for this booking.')}</small></div>}
      <ol className="booking-timeline">{(booking.events || []).map((event, index) => <li key={`${event.event_type}-${index}`}><b>{titleCase(event.to_status || event.event_type)}</b><small>{new Date(event.created_at).toLocaleString()}</small>{event.note && <small>{event.note}</small>}</li>)}</ol>
      {workStarted && <div className="booking-work-time"><b>{tx('Work time')}</b><p>{tx('Started')}: {new Date(workStarted.created_at).toLocaleString()}</p>{workFinished && <p>{tx('Finished')}: {new Date(workFinished.created_at).toLocaleString()}</p>}<small>{tx('Elapsed')}: {Math.floor(workMinutes / 60)}h {workMinutes % 60}m</small></div>}
      <div className="booking-detail-actions">
        {user?.role === 'customer' && <Button kind="secondary" onClick={() => void shareBooking()}><Share2 size={16}/>{tx('Share booking')}</Button>}
        {user?.role === 'worker' && booking.status === 'assigned' && <Button disabled={busy} onClick={() => void updateStatus('accept', 'POST')}>Accept job</Button>}
        {user?.role === 'worker' && booking.status === 'accepted' && <Button kind="secondary" disabled={busy} onClick={() => void cancelAcceptedBooking()}>Cancel booking</Button>}
        {user?.role === 'worker' && nextStatus && <Button disabled={busy} onClick={() => void updateStatus(nextStatus)}>{titleCase(nextStatus.replace('_', ' '))}</Button>}
        {user?.role === 'worker' && active && <BookingLocationShare bookingId={booking.id} onSharingChange={setShowLocationMap}/>}
      </div>
    </Surface>
    {active && showLocationMap && <BookingLocationMap bookingId={booking.id} status={booking.status} initialLocation={liveLocation ?? booking.location ?? null} destinationAddress={booking.address} managed={Boolean(getAccessToken())} />}
    {user?.role === 'customer' && <CustomerBookingControls booking={booking} onUpdated={refresh}/>}
    {user?.role === 'worker' && booking.status === 'in_progress' && <WorkerChargeRequest bookingId={booking.id} onCreated={refresh} />}
    {Boolean(booking.charges?.length) && <Surface className="charge-list">
      <h2>{tx('Additional charges')}</h2>
      {booking.charges?.map((charge) => <article className="charge-entry" key={charge.id}>
        <div className="charge-entry-heading"><b>{charge.description}</b><Status value={charge.status}/></div>
        {charge.items.map((item, index) => <p key={`${item.name}-${index}`}>{item.name} · {item.quantity} × {money(item.unit_price)} <span>{money(item.quantity * item.unit_price)}</span></p>)}
        {charge.labour_amount > 0 && <p>{tx('Additional labour')} <span>{money(charge.labour_amount)}</span></p>}
        <p className="charge-total"><b>{tx('Total requested')}</b><b>{money(charge.requested_amount)}</b></p>
        {charge.decision_note && <small>{tx('Decision note')}: {charge.decision_note}</small>}
        {user?.role === 'customer' && charge.status === 'pending' && <>
          <Input label="Decision note (optional)" value={chargeDecisionNote} onChange={(event) => setChargeDecisionNote(event.target.value)} maxLength={1000}/>
          <div className="charge-actions">
            <Button disabled={chargeBusy === charge.id} onClick={() => void decideCharge(charge.id, 'approved')}>{tx('Approve charge')}</Button>
            <Button kind="secondary" disabled={chargeBusy === charge.id} onClick={() => void decideCharge(charge.id, 'rejected')}>{tx('Reject charge')}</Button>
          </div>
        </>}
      </article>)}
    </Surface>}
    {user?.role === 'customer' && ['completed', 'closed'].includes(booking.status) && <Surface className="review-card">
      <h2>{tx(review ? 'Your review' : 'Rate your experience')}</h2>
      {review ? <p>{'★'.repeat(review.rating)}{'☆'.repeat(5 - review.rating)} {review.comment}</p> : !reviewLoaded ? <p role="status">{tx('Loading review…')}</p> : <>
        <label>{tx('Rating')}
          <select aria-label={tx('Rating')} value={reviewRating} onChange={(event) => setReviewRating(Number(event.target.value))}>
            {[5, 4, 3, 2, 1].map((rating) => <option key={rating} value={rating}>{rating} / 5</option>)}
          </select>
        </label>
        <label>{tx('Review (optional)')}
          <textarea aria-label={tx('Review (optional)')} rows={3} maxLength={1000} value={reviewComment} onChange={(event) => setReviewComment(event.target.value)} />
        </label>
        <Button disabled={reviewBusy} onClick={() => void submitReview()}>{reviewBusy ? tx('Submitting…') : tx('Submit review')}</Button>
      </>}
      {reviewLoaded && reviewError && <p role="alert" className="form-error">{reviewError}</p>}
      {booking.service_id && <Button kind="secondary" onClick={() => navigate(`/service/${booking.service_id}`)}>{tx('Book this service again')}</Button>}
    </Surface>}
    {invoice && <Surface className="invoice-summary">
      <h2>Invoice {invoice.invoice_number}</h2>
      <div className="invoice-breakdown">
        <p><span>{tx('Service amount')}</span><b>{money(invoice.base_amount ?? invoice.total_amount)}</b></p>
        {invoice.approved_addons?.map((addon, index) => <p key={`${addon.description}-${index}`}><span>{addon.description}</span><b>{money(addon.amount)}</b></p>)}
        <p><span>{tx('Platform fee')}</span><b>{money(invoice.platform_fee_amount ?? 0)}</b></p>
        <p className="invoice-total"><span>{tx('Total')}</span><b>{money(invoice.total_amount)}</b></p>
      </div>
      <p>{tx('Payment status')}: <Status value={invoice.payment_status}/></p>
      <p>{tx('Refund status')}: {['partially_refunded', 'refunded'].includes(invoice.payment_status) ? <Status value={invoice.payment_status}/> : tx('No refunds recorded')}</p>
      {user?.role === 'customer' && !['paid','free'].includes(invoice.payment_status) && <div className="payment-choice">
        <div className="payment-choice-options" role="group" aria-label="Payment method">
          <button type="button" aria-pressed={paymentMethod === 'cash'} className={paymentMethod === 'cash' ? 'selected' : ''} onClick={() => setPaymentMethod('cash')}>Cash</button>
          <button type="button" aria-pressed={paymentMethod === 'online'} className={paymentMethod === 'online' ? 'selected' : ''} onClick={() => setPaymentMethod('online')}>Pay securely</button>
        </div>
        {paymentMethod === 'cash'
          ? <><p className="payment-choice-note">Confirm only after you have handed the cash to your professional.</p><Button disabled={paymentBusy} onClick={() => void confirmCashPayment()}>{paymentBusy ? 'Confirming…' : 'I have paid cash'}</Button></>
          : <Button disabled={paymentBusy} onClick={() => void startPayment()}><CreditCard size={16}/>{paymentBusy ? 'Opening secure checkout…' : `Pay ${money(invoice.total_amount)} securely`}</Button>}
      </div>}
      {paymentStarted && paymentStatusQuery.data?.status !== 'paid' && <p role="status">Waiting for secure payment confirmation…</p>}
      {paymentError && <p role="alert" className="form-error">{paymentError}</p>}
      {paymentStatusQuery.error && <p role="alert" className="form-error">{paymentStatusQuery.error instanceof Error ? paymentStatusQuery.error.message : 'Could not check payment status.'}</p>}
      {user?.role === 'agency' && invoice.payment_status !== 'unpaid' && <RefundManager bookingId={booking.id} invoiceTotal={invoice.total_amount} onRefundChange={refresh}/>}
      <Button kind="secondary" onClick={() => void download(`/invoices/${booking.id}/pdf`, `${invoice.invoice_number}.pdf`).catch((cause: unknown) => toast.error(cause instanceof Error ? cause.message : 'Could not download invoice.'))}>Download invoice PDF</Button>
    </Surface>}
    {error && <p role="alert" className="form-error">{error}</p>}
  </div>;
}

function CustomerBookingControls({ booking, onUpdated }: { booking: Booking; onUpdated: () => Promise<void> }) {
  const [cancelReason, setCancelReason] = useState('');
  const [rescheduleReason, setRescheduleReason] = useState('');
  const [scheduledAt, setScheduledAt] = useState(() => {
    const suggested = new Date(Date.now() + 60 * 60 * 1000);
    return new Date(suggested.getTime() - suggested.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  });
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const canCancel = ['pending', 'assigned', 'accepted'].includes(booking.status);
  const canReschedule = ['pending', 'assigned'].includes(booking.status);
  if (!canCancel && !canReschedule) return null;

  const reschedule = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy('reschedule');
    setError('');
    try {
      await api(`/bookings/${encodeURIComponent(booking.id)}/reschedule`, {
        method: 'PATCH',
        body: { scheduled_at: new Date(scheduledAt).toISOString(), reason: rescheduleReason.trim() },
      });
      await onUpdated();
      toast.success(tx('Booking rescheduled. Rescheduling fee: ₹0.'));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not reschedule this booking.');
    } finally {
      setBusy('');
    }
  };

  const cancel = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy('cancel');
    setError('');
    try {
      await api(`/bookings/${encodeURIComponent(booking.id)}/customer-cancel`, {
        method: 'POST',
        body: { reason: cancelReason.trim() },
      });
      await onUpdated();
      toast.success(tx('Booking cancelled. Cancellation fee: ₹0.'));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not cancel this booking.');
    } finally {
      setBusy('');
    }
  };

  return <Surface className="booking-change-card">
    <h2>{tx('Change or cancel booking')}</h2>
    {canReschedule && <form onSubmit={(event) => void reschedule(event)}>
      <h3>{tx('Reschedule')}</h3>
      <Input label="New date and time" type="datetime-local" value={scheduledAt} onChange={(event) => setScheduledAt(event.target.value)} required/>
      <Input label="Reason for rescheduling" value={rescheduleReason} onChange={(event) => setRescheduleReason(event.target.value)} minLength={3} maxLength={500} required/>
      <p>{tx('Rescheduling fee')}: <b>₹0</b></p>
      <Button type="submit" disabled={busy !== ''}>{busy === 'reschedule' ? tx('Rescheduling…') : tx('Confirm new time')}</Button>
    </form>}
    {canCancel && <form onSubmit={(event) => void cancel(event)}>
      <h3>{tx('Cancel booking')}</h3>
      <Input label="Reason for cancellation" value={cancelReason} onChange={(event) => setCancelReason(event.target.value)} minLength={3} maxLength={500} required/>
      <p>{tx('Cancellation fee')}: <b>₹0</b></p>
      <Button type="submit" kind="secondary" disabled={busy !== ''}>{busy === 'cancel' ? tx('Cancelling…') : tx('Confirm cancellation')}</Button>
    </form>}
    {error && <p role="alert" className="form-error">{error}</p>}
  </Surface>;
}

function WorkerChargeRequest({ bookingId, onCreated }: { bookingId: string; onCreated: () => Promise<void> }) {
  const [description, setDescription] = useState('');
  const [items, setItems] = useState([{ name: '', quantity: 1, unit_price: 0 }]);
  const [labourAmount, setLabourAmount] = useState(0);
  const [busy, setBusy] = useState(false);
  const amount = items.reduce((total, item) => total + item.quantity * item.unit_price, 0) + labourAmount;

  const updateItem = (index: number, field: 'name' | 'quantity' | 'unit_price', value: string) => {
    setItems((current) => current.map((item, itemIndex) => itemIndex === index
      ? { ...item, [field]: field === 'name' ? value : Number(value) }
      : item));
  };

  const submit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    try {
      await api(`/bookings/${encodeURIComponent(bookingId)}/charges`, {
        method: 'POST',
        body: {
          description: description.trim(),
          items: items.filter((item) => item.name.trim()).map((item) => ({ ...item, name: item.name.trim() })),
          labour_amount: labourAmount,
        },
      });
      setDescription('');
      setItems([{ name: '', quantity: 1, unit_price: 0 }]);
      setLabourAmount(0);
      await onCreated();
      toast.success(tx('Additional charge sent to the customer for approval.'));
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not submit the additional charge.');
    } finally {
      setBusy(false);
    }
  };

  return <Surface className="charge-form">
    <h2>{tx('Request additional charges')}</h2>
    <p>{tx('Itemize extra materials or labour. The customer must approve this request before it is added to the final bill.')}</p>
    <form onSubmit={(event) => void submit(event)}>
      <Input label="Description of additional work" value={description} onChange={(event) => setDescription(event.target.value)} minLength={3} maxLength={2000} required/>
      {items.map((item, index) => <div className="charge-item-row" key={index}>
        <Input id={`charge-item-${index}`} label={tx('Material {{number}}', { number: index + 1 })} value={item.name} onChange={(event) => updateItem(index, 'name', event.target.value)} maxLength={160}/>
        <Input id={`charge-quantity-${index}`} label="Quantity" type="number" min="0.01" step="any" value={item.quantity} onChange={(event) => updateItem(index, 'quantity', event.target.value)} required/>
        <Input id={`charge-price-${index}`} label="Unit price (₹)" type="number" min="0" step="0.01" value={item.unit_price} onChange={(event) => updateItem(index, 'unit_price', event.target.value)} required/>
        {items.length > 1 && <Button type="button" kind="quiet" onClick={() => setItems((current) => current.filter((_, itemIndex) => itemIndex !== index))}>{tx('Remove item')}</Button>}
      </div>)}
      <Button type="button" kind="secondary" onClick={() => setItems((current) => [...current, { name: '', quantity: 1, unit_price: 0 }])}>{tx('Add material')}</Button>
      <Input label="Additional labour (₹)" type="number" min="0" max="1000000" step="0.01" value={labourAmount} onChange={(event) => setLabourAmount(Number(event.target.value))} required/>
      <p className="charge-total"><b>{tx('Total requested')}</b><b>{money(amount)}</b></p>
      <Button type="submit" disabled={busy || amount <= 0}>{busy ? tx('Sending…') : tx('Send for customer approval')}</Button>
    </form>
  </Surface>;
}

function WorkerDashboard({user}:{user?:User|null}) {
  const navigate=useNavigate();
  const queryClient=useQueryClient();
  const dashboard=useQuery({
    queryKey:['worker-dashboard',user?.id],
    queryFn:()=>api<{jobs:Booking[];is_available:boolean;verification_status:string;earnings_completed:number;average_rating:number|null;review_count:number}>('/worker/dashboard'),
    enabled:user?.role==='worker',
    refetchInterval:15000,
  });
  const [busy,setBusy]=useState('');
  const [availabilityOverride,setAvailabilityOverride]=useState<boolean|null>(null);
  const rows=dashboard.data?.jobs||[];
  const isAvailable=availabilityOverride??Boolean(dashboard.data?.is_available);
  const toggleAvailability=async()=>{
    const previous=isAvailable;
    const next=!previous;
    setAvailabilityOverride(next);
    setBusy('availability');
    try{
      await api('/worker/availability',{method:'PATCH',body:{is_available:next}});
      await queryClient.invalidateQueries({queryKey:['worker-dashboard',user?.id]});
      toast.success(tx(next?'You are online and will receive matching requests.':'You are offline and will not receive new requests.'));
    }catch(cause){setAvailabilityOverride(previous);toast.error(cause instanceof Error?cause.message:'Could not update your availability.');}
    finally{setBusy('');}
  };
  const accept=async(job:Booking)=>{
    setBusy(job.id);
    try{
      await api(`/bookings/${job.id}/accept`,{method:'POST'});
      await Promise.all([
        queryClient.invalidateQueries({queryKey:['worker-dashboard',user?.id]}),
        queryClient.invalidateQueries({queryKey:['notifications',user?.id]}),
      ]);
      toast.success(tx('Service accepted. Other professionals will no longer see this request, and the customer has been notified.'));
    }catch(cause){toast.error(cause instanceof Error?cause.message:'This request is no longer available. Refresh and try again.');}
    finally{setBusy('');}
  };
  const decline=async(job:Booking)=>{
    setBusy(job.id);
    try{
      await api(`/bookings/${job.id}/reject`,{method:'POST'});
      await Promise.all([
        queryClient.invalidateQueries({queryKey:['worker-dashboard',user?.id]}),
        queryClient.invalidateQueries({queryKey:['notifications',user?.id]}),
      ]);
      toast.success(tx('Request declined.'));
    }catch(cause){toast.error(cause instanceof Error?cause.message:'Could not decline this request.');}
    finally{setBusy('');}
  };
  const cancel=async(job:Booking)=>{
    setBusy(job.id);
    try{
      await api(`/bookings/${job.id}/cancel`,{method:'POST'});
      await Promise.all([
        queryClient.invalidateQueries({queryKey:['worker-dashboard',user?.id]}),
        queryClient.invalidateQueries({queryKey:['notifications',user?.id]}),
      ]);
      toast.success('Booking cancelled. The customer was notified and another professional will be requested.');
    }catch(cause){toast.error(cause instanceof Error?cause.message:'Could not cancel this booking.');}
    finally{setBusy('');}
  };
  const currentJobs=rows.filter((job)=>!['completed','closed','cancelled'].includes(job.status));
  return <div className="screen-stack">
    <div className="welcome-row"><Greeting user={user} eyebrow="YOUR WORKSPACE"/><label className="availability-toggle"><input type="checkbox" checked={isAvailable} disabled={busy==='availability'||dashboard.data?.verification_status!=='Approved'} onChange={()=>void toggleAvailability()}/><span>{tx(busy==='availability'?'Updating…':isAvailable?'Online':'Offline')}</span></label></div>
    <p className="availability-hint">{tx(dashboard.data?.verification_status==='Approved'?'Only online professionals with a matching service category receive new requests.':'Your profile must be approved before you can receive service requests.')}</p>
    <div className="worker-stats"><StatCard icon={<BriefcaseBusiness/>} label="Current requests" value={currentJobs.length}/><StatCard icon={<Wallet/>} label="Payments received" value={dashboard.data?.earnings_completed||0} prefix="₹"/><StatCard icon={<Star/>} label={`Rating (${dashboard.data?.review_count||0} reviews)`} value={dashboard.data?.average_rating||0} decimals/></div>
    <WorkerEarningsReport jobs={rows}/>
    {dashboard.isPending?<SkeletonList/>:dashboard.error?<p role="alert" className="form-error">{dashboard.error instanceof Error?dashboard.error.message:tx('Could not load worker requests.')}</p>:currentJobs.length?<section><SectionHeader title="Current requests and jobs" action="Refresh" onAction={()=>void queryClient.invalidateQueries({queryKey:['worker-dashboard',user?.id]})}/><div className="jobs-list">{currentJobs.map((job)=><article className="job-card" key={job.id}>
      <div className="job-top"><Status value={job.status}/><span>{job.code} · {tx(job.booking_type==='instant'?'Instant':'Scheduled')}</span></div>
      <h2>{job.service}</h2><p><MapPin size={15}/>{job.address}</p>
      <div className="job-meta"><span><CalendarDays size={15}/>{new Date(job.date).toLocaleDateString('en-IN',{dateStyle:'medium'})}</span><span><Clock3 size={15}/>{new Date(job.date).toLocaleTimeString('en-IN',{hour:'numeric',minute:'2-digit'})}</span></div>
      <div className="job-bottom"><b>{job.amount===0?tx('Free'):money(job.amount)}</b>
        {(job.status==='pending'||job.status==='assigned')&&<><Button disabled={busy===job.id} onClick={()=>void accept(job)}>Accept request <ArrowRight size={15}/></Button><button className="decline-link" disabled={busy===job.id} onClick={()=>void decline(job)}>Decline</button></>}
        {job.status==='accepted'&&<><Button kind="secondary" disabled={busy===job.id} onClick={()=>void cancel(job)}>Cancel booking</Button><Button onClick={()=>navigate(`/booking/${job.id}`)}>View job</Button></>}
        {!['pending','assigned','accepted'].includes(job.status)&&<Button kind="secondary" onClick={()=>navigate(`/booking/${job.id}`)}>View job</Button>}
      </div>
    </article>)}</div></section>:<EmptyState title="No current requests" detail={isAvailable?'New requests for your selected service categories will appear here.':'Switch Online to receive matching service requests. Add service categories in your profile to get matched.'}/>}
  </div>;
}

function WorkerEarningsReport({ jobs }: { jobs: Booking[] }) {
  const [period, setPeriod] = useState<'week' | 'month'>('week');
  const now = new Date();
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (period === 'week') {
    const daysSinceMonday = (start.getDay() + 6) % 7;
    start.setDate(start.getDate() - daysSinceMonday);
  } else {
    start.setDate(1);
  }
  const paidJobs = jobs.filter((job) => {
    const jobDate = new Date(job.date);
    return ['completed', 'closed'].includes(job.status)
      && job.payment_status === 'paid'
      && jobDate >= start
      && jobDate <= now;
  });
  const total = paidJobs.reduce((sum, job) => sum + job.amount, 0);

  const downloadReport = () => {
    const escape = (value: string | number) => `"${String(value).replaceAll('"', '""')}"`;
    const lines = [
      ['Booking', 'Date', 'Service', 'Amount INR', 'Payment status'].map(escape).join(','),
      ...paidJobs.map((job) => [
        job.code,
        new Date(job.date).toISOString(),
        job.service,
        job.amount,
        job.payment_status || '',
      ].map(escape).join(',')),
    ];
    const blob = new Blob([lines.join('\r\n')], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `daily-utility-${period}-earnings-${now.toISOString().slice(0, 10)}.csv`;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return <Surface className="worker-earnings-report">
    <div className="report-heading"><div><h2>{tx('Earnings report')}</h2><p>{tx('Only customer-confirmed or provider-verified payments are included.')}</p></div><b>{money(total)}</b></div>
    <div className="report-controls" role="group" aria-label={tx('Earnings report period')}>
      <Button kind={period === 'week' ? 'primary' : 'secondary'} aria-pressed={period === 'week'} onClick={() => setPeriod('week')}>{tx('This week')}</Button>
      <Button kind={period === 'month' ? 'primary' : 'secondary'} aria-pressed={period === 'month'} onClick={() => setPeriod('month')}>{tx('This month')}</Button>
      <Button kind="secondary" onClick={downloadReport}>{tx('Download CSV')}</Button>
    </div>
    <small>{tx('{{count}} paid jobs', { count: paidJobs.length })}</small>
  </Surface>;
}

function AgencyDashboard() {
  const [stats,setStats]=useState<{workers_total:number;workers_pending:number;bookings_total:number;bookings_pending:number;completed_total:number;revenue_paid:number}|null>(null);
  const [error,setError]=useState('');
  useEffect(()=>{api<{workers_total:number;workers_pending:number;bookings_total:number;bookings_pending:number;completed_total:number;revenue_paid:number}>('/agency/dashboard').then(setStats).catch((cause:unknown)=>setError(cause instanceof Error?cause.message:'Could not load agency data.'));},[]);
  if(error)return <div className="screen-stack"><PageTitle eyebrow="AGENCY WORKSPACE" title="Dashboard unavailable" description={error}/></div>;
  if(!stats)return <div className="screen-stack"><PageTitle eyebrow="AGENCY WORKSPACE" title="Loading your network…" description="Retrieving current database totals."/><SkeletonList/></div>;
  return <div className="screen-stack"><Greeting eyebrow="AGENCY WORKSPACE"/><PageTitle eyebrow="YOUR SERVICE NETWORK" title="Your service network" description="A clear view of bookings, professionals, and the work happening across your network."/><div className="worker-stats agency-stats"><StatCard icon={<Users/>} label="Professionals" value={stats.workers_total}/><StatCard icon={<Clock3/>} label="Awaiting review" value={stats.workers_pending}/><StatCard icon={<CalendarDays/>} label="Bookings" value={stats.bookings_total}/><StatCard icon={<Check/>} label="Completed jobs" value={stats.completed_total}/></div><div className="two-column"><Surface><span className="eyebrow">NEEDS YOUR ATTENTION</span><h2>{stats.workers_pending} worker profiles to review</h2><p>Check experience and submitted documents before approving professionals for new assignments.</p><NavLink className="button button-primary" to="/workers">Review applications <ArrowRight size={16}/></NavLink></Surface><Surface><span className="eyebrow">PAID REVENUE</span><h2>{money(stats.revenue_paid)}</h2><p>{stats.bookings_pending} bookings are waiting to be assigned to an available professional.</p><NavLink className="text-action" to="/analytics">View network analytics <ArrowRight size={15}/></NavLink></Surface></div></div>;
}
type AgencyWorker = User & { is_active: boolean; worker_profile?: User['worker_profile'] & { experience_years?: number; skills?: string }; documents?: { id: string; filename: string; content_type?: string }[] };
function WorkerApproval() {
  const [workers, setWorkers] = useState<AgencyWorker[]>([]);
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState('');
  const [loaded, setLoaded] = useState(false);
  const visible = workers.filter((worker) => `${worker.name} ${worker.worker_profile?.category} ${worker.worker_profile?.location}`.toLowerCase().includes(query.toLowerCase()));
  useEffect(() => {
    api<AgencyWorker[]>('/agency/workers').then(setWorkers).catch((cause: unknown) => toast.error(cause instanceof Error ? cause.message : 'Could not load worker applications.')).finally(() => setLoaded(true));
  }, []);
  const decide = async (worker: AgencyWorker, decision: 'approved' | 'rejected') => {
    setBusy(worker.id);
    try {
      await api(`/agency/workers/${worker.id}/verification`, { method: 'PATCH', body: { decision, reason: decision === 'rejected' ? 'Please provide a clearer identity document.' : '' } });
      setWorkers((rows) => rows.map((row) => row.id === worker.id ? { ...row, worker_profile: { ...row.worker_profile, verification_status: decision === 'approved' ? 'Approved' : 'Rejected' } } : row));
      toast.success(`${worker.name} ${decision}.`);
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not update this application.');
    } finally {
      setBusy('');
    }
  };
  const removeDocument = async (worker: AgencyWorker, documentId: string) => {
    try {
      await api(`/agency/workers/${worker.id}/documents/${documentId}`, { method: 'DELETE' });
      setWorkers((rows) => rows.map((row) => row.id === worker.id ? { ...row, documents: row.documents?.filter((item) => item.id !== documentId) } : row));
      toast.success('Verification document deleted.');
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not delete the document.');
    }
  };
  return <div className="screen-stack">
    <PageTitle eyebrow="PROFESSIONAL NETWORK" title="Worker approval" description="Review applications and submitted documents. Only approve profiles after completing your checks."/>
    <label className="search-wrap catalog-search"><Search/><input aria-label="Search workers" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search name, skill or location"/></label>
    {!loaded ? <SkeletonList/> : visible.length ? <div className="worker-review-list">{visible.map((worker) => <Surface className="worker-review" key={worker.id}>
      <span className="avatar">{initials(worker.name)}</span>
      <div><b>{worker.name}</b><small>{worker.worker_profile?.category} · {worker.worker_profile?.experience_years || 0} years’ experience</small><small><MapPin size={13}/>{worker.worker_profile?.location || 'Location not added'}</small></div>
      <Status value={worker.worker_profile?.verification_status || 'Pending'}/>
      {worker.documents?.length ? <div className="worker-documents">{worker.documents.map((document) => <div key={document.id}><span>{document.filename}</span><Button kind="secondary" onClick={() => void download(`/agency/workers/${worker.id}/documents/${document.id}`, document.filename).catch((cause: unknown) => toast.error(cause instanceof Error ? cause.message : 'Could not download document.'))}>Download</Button><Button kind="secondary" disabled={busy === worker.id} onClick={() => void removeDocument(worker, document.id)}>Delete</Button></div>)}</div> : <small>No identity document submitted.</small>}
      {worker.worker_profile?.verification_status === 'Pending' && <div className="review-actions"><Button disabled={busy === worker.id} onClick={() => void decide(worker, 'approved')}>Approve</Button><Button kind="secondary" disabled={busy === worker.id} onClick={() => void decide(worker, 'rejected')}>Reject</Button></div>}
    </Surface>)}</div> : <EmptyState title="No applications found" detail="Try another name, skill, or location."/>}
  </div>;
}
function AgencyAnalytics() {
  const [stats,setStats]=useState<{bookings_total:number;completed_total:number;active_workers:number;average_rating?:number|null;paid_revenue:number;bookings_by_day:Array<{day:string;bookings:number}>}|null>(null);
  const [error,setError]=useState('');
  useEffect(()=>{api<{bookings_total:number;completed_total:number;active_workers:number;average_rating?:number|null;paid_revenue:number;bookings_by_day:Array<{day:string;bookings:number}>}>('/agency/analytics').then(setStats).catch((cause:unknown)=>setError(cause instanceof Error?cause.message:'Could not load analytics.'));},[]);
  if(error)return <div className="screen-stack"><PageTitle eyebrow="NETWORK PERFORMANCE" title="Analytics unavailable" description={error}/></div>;
  if(!stats)return <div className="screen-stack"><PageTitle eyebrow="NETWORK PERFORMANCE" title="Loading analytics…" description="Retrieving current booking and payment totals."/><SkeletonList/></div>;
  const maxBookings=Math.max(1,...stats.bookings_by_day.map((item)=>item.bookings));
  return <div className="screen-stack"><PageTitle eyebrow="NETWORK PERFORMANCE" title="Analytics" description="A simple overview of service demand and completed work across your network."/><div className="worker-stats agency-stats"><StatCard icon={<CalendarDays/>} label="Total bookings" value={stats.bookings_total}/><StatCard icon={<Check/>} label="Completed" value={stats.completed_total}/><StatCard icon={<Users/>} label="Active workers" value={stats.active_workers}/><StatCard icon={<Star/>} label="Average rating" value={stats.average_rating||0} decimals/></div><Surface className="revenue-panel"><span className="eyebrow">REVENUE RECEIVED</span><h2>{money(stats.paid_revenue)}</h2><p>Revenue from payments confirmed by customers or the payment provider.</p><div className="revenue-bars" aria-label="Daily bookings for the last seven days">{stats.bookings_by_day.map((item)=><span key={item.day} style={{height:`${Math.max(3,item.bookings/maxBookings*100)}%`}} title={`${item.day}: ${item.bookings} bookings`}/>)}</div><small>Last seven days · actual bookings</small></Surface></div>;
}
function StatCard({icon,label,value,prefix='',decimals=false}:{icon:React.ReactNode;label:string;value:number;prefix?:string;decimals?:boolean}) { const {value:count,ref}=useCountUp(value); return <Surface className="stat-card"><span>{icon}</span><small>{label}</small><strong ref={ref as React.RefObject<HTMLElement>}>{prefix}{decimals?count.toFixed(1):count.toLocaleString('en-IN')}</strong></Surface>; }
function Notifications({ user }: { user?: User | null }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const queryKey = ['notifications', user?.id];
  const query = useQuery({
    queryKey,
    queryFn: () => api<NotificationItem[]>('/notifications'),
    enabled: Boolean(user),
  });
  const [busy, setBusy] = useState('');
  const items = query.data ?? [];
  const unreadCount = items.filter((item) => !item.read).length;

  const markRead = async (item: NotificationItem) => {
    setBusy(item.id);
    try {
      await api(`/notifications/${encodeURIComponent(item.id)}/read`, { method: 'PATCH' });
      queryClient.setQueryData<NotificationItem[]>(queryKey, (current) => current?.map((row) => row.id === item.id ? { ...row, read: true } : row));
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not update this notification.');
    } finally {
      setBusy('');
    }
  };

  const markAllRead = async () => {
    setBusy('all');
    try {
      await api('/notifications/read-all', { method: 'PATCH' });
      queryClient.setQueryData<NotificationItem[]>(queryKey, (current) => current?.map((row) => ({ ...row, read: true })));
      toast.success('All notifications marked as read.');
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not update notifications.');
    } finally {
      setBusy('');
    }
  };

  return <div className="screen-stack">
    <PageTitle eyebrow="STAY IN THE LOOP" title="Notifications" description="Updates about your bookings and the people helping at home."/>
    {!user ? <EmptyState title="Sign in to see notifications" detail="Your booking and account updates will appear here."/> : query.isPending ? <p role="status">Loading notifications…</p> : query.error ? <p role="alert" className="form-error">{query.error instanceof Error ? query.error.message : 'Could not load notifications.'}</p> : <>
      {items.length > 0 && <Button kind="secondary" disabled={!unreadCount || busy !== ''} onClick={() => void markAllRead()}>{busy === 'all' ? 'Updating…' : 'Mark all as read'}</Button>}
      {items.length === 0 ? <EmptyState title="You’re all caught up" detail="New booking and account updates will appear here."/> : items.map((item) => <Surface className="notification-card" key={item.id}>
        <span className={`notification-icon ${item.kind === 'invoice' ? 'soft' : ''}`}>{item.kind === 'invoice' ? <CreditCard/> : <Bell/>}</span>
        <span><b>{item.title}</b><small>{item.message} · {new Date(item.created_at).toLocaleString()}</small>{item.booking_id && <button className="text-action" onClick={() => navigate(`/booking/${encodeURIComponent(item.booking_id!)}`)}>View booking</button>}</span>
        {!item.read && <Button kind="quiet" disabled={busy !== ''} onClick={() => void markRead(item)}>{busy === item.id ? 'Updating…' : 'Mark read'}</Button>}
        <i className={!item.read ? 'unread' : ''}/>
      </Surface>)}
    </>}
  </div>;
}
function Profile({user,onLogout}:{user?:User|null;onLogout:()=>void}) {
  const {theme}=useThemeStore();
  const navigate=useNavigate();
  return <div className="screen-stack">
    <PageTitle eyebrow="YOUR ACCOUNT" title="My profile" description="Your details, preferences and account security."/>
    <ProfileEditor user={user}/>
    {user?.role==='customer'&&<ProfileAddresses/>}
    {user?.role==='worker'&&<WorkerDocuments/>}
    <div className="settings-list">
      <button onClick={()=>navigate('/settings')}><span><Settings/>Preferences</span><small>Theme: {theme}</small><ChevronRight/></button>
      <button onClick={()=>navigate('/settings')}><span><ShieldCheck/>Privacy & security</span><small>Password and account access</small><ChevronRight/></button>
      <button onClick={()=>navigate('/notifications')}><span><Bell/>Notifications</span><small>Booking and payment updates</small><ChevronRight/></button>
      <button onClick={onLogout}><span><LogOut/>Sign out</span><small>End this session securely</small><ChevronRight/></button>
    </div>
  </div>;
}
function SettingsScreen({onLogout}:{onLogout:()=>void}) {
  const {theme,setTheme}=useThemeStore();
  const [updates,setUpdates]=useState(()=>localStorage.getItem('worker-connect.updates')!=='false');
  const changeLanguage=(language:'en'|'ta'|'hi')=>{
    void i18n.changeLanguage(language);
    localStorage.setItem('worker-connect.language',language);
    toast.success(tx('Language changed to {{language}}.',{language:tx(({en:'English',ta:'Tamil',hi:'Hindi'})[language])}));
  };
  return <div className="screen-stack">
    <PageTitle eyebrow="MAKE IT YOURS" title={tx('Settings')} description={tx('Set up Daily Utility to feel right for you.')}/>
    <Surface className="settings-panel"><div><span><Moon/>{tx('Appearance')}</span><small>{tx('Choose light, dark or follow your device.')}</small></div><div className="segmented">{(['light','dark','system'] as const).map((item)=><button className={theme===item?'selected':''} key={item} onClick={()=>setTheme(item)}>{tx(titleCase(item))}</button>)}</div></Surface>
    <Surface className="settings-panel"><div><span><Activity/>{tx('Language')}</span><small>{tx('English, Tamil and Hindi')}</small></div><div className="segmented">{(['en','ta','hi'] as const).map((language)=><button className={i18n.language===language?'selected':''} aria-pressed={i18n.language===language} key={language} onClick={()=>changeLanguage(language)}>{tx(({en:'English',ta:'Tamil',hi:'Hindi'})[language])}</button>)}</div></Surface>
    <Surface className="settings-panel"><div><span><Bell/>{tx('Service updates')}</span><small>{tx('Booking status and payment notifications')}</small></div><Toggle checked={updates} onChange={(checked)=>{setUpdates(checked);localStorage.setItem('worker-connect.updates',String(checked));toast.success(tx(`Service updates ${checked?'on':'off'}.`));}}/></Surface>
    <Surface className="settings-panel"><div><span><Headphones/>{tx('Help & support')}</span><small>{tx('Get help with a booking or your account')}</small></div><IconButton label={tx('Open help centre')} onClick={()=>toast.info(tx('Use the Help button to start a support conversation.'))}><ChevronRight/></IconButton></Surface>
    <Button kind="secondary" onClick={onLogout}><LogOut/>{tx('Sign out')}</Button>
  </div>;
}
function Toggle({checked,onChange}:{checked:boolean;onChange:(v:boolean)=>void}) { return <button role="switch" aria-checked={checked} className={`toggle ${checked?'on':''}`} onClick={()=>onChange(!checked)}><span/></button>; }
type AssistantPendingAction = { action_id: string; tool_name: string; summary: string; arguments?: Record<string, unknown> };
type AssistantUICard = { type: string; title: string; subtitle?: string; items?: Array<Record<string, unknown>>; actions?: string[] };
type AssistantChatResult = {
  reply?: string;
  response?: string;
  message?: string;
  spoken_text?: string;
  thread_id?: string;
  pending_action?: AssistantPendingAction | null;
  ui_card?: AssistantUICard | null;
  navigation?: { page?: string } | null;
  ai_used?: boolean;
};

function Assistant({user,onNavigate,onClose}:{user:User|null;onNavigate:()=>void;onClose:()=>void}) {
  const navigate=useNavigate();
  const dialogRef=useRef<HTMLElement>(null);
  const [messages,setMessages]=useState<Array<{from:'you'|'assistant';text:string;spokenText?:string;pendingAction?:AssistantPendingAction|null;uiCard?:AssistantUICard|null}>>([]);
  const [threadId,setThreadId]=useState<string|null>(null);
  const [input,setInput]=useState('');
  const [listening,setListening]=useState(false);
  const [busy,setBusy]=useState(false);
  const [suggestionsOpen,setSuggestionsOpen]=useState(false);
  useEffect(()=>{setThreadId(null);},[user?.id]);
  useEffect(()=>{
    const previousFocus=document.activeElement as HTMLElement|null;
    dialogRef.current?.focus();
    const onKeyDown=(event:KeyboardEvent)=>{if(event.key==='Escape')onClose();};
    window.addEventListener('keydown',onKeyDown);
    return()=>{
      window.removeEventListener('keydown',onKeyDown);
      previousFocus?.focus?.();
    };
  },[onClose]);
  const appendAssistantResult=(response:AssistantChatResult,fallbackRoute?:[RegExp,string,string])=>{
    if(response.thread_id)setThreadId(response.thread_id);
    const routePaths:Record<string,string>={home:'/',services:'/services',bookings:'/bookings',profile:'/profile',notifications:'/notifications',settings:'/settings',jobs:'/jobs',workers:'/workers',analytics:'/analytics',admin_services:'/admin/services'};
    let page=response.navigation?.page;
    if(!page&&response.ai_used===false)page=fallbackRoute?.[1];
    const requiresAgency=['workers','analytics','admin_services'].includes(page||'');
    if(requiresAgency&&user?.role!=='agency')page=undefined;
    if(page==='jobs'&&user?.role!=='worker')page=undefined;
    const reply=response.reply||response.response||response.message||tx('I am here to help with your Daily Utility account.');
    setMessages((items)=>[...items,{from:'assistant',text:reply,spokenText:response.spoken_text,pendingAction:response.pending_action??null,uiCard:response.ui_card??null}]);
    if(page&&routePaths[page]){
      navigate(routePaths[page]);
      onNavigate();
    }
  };
  const confirmAction=async(pendingAction:AssistantPendingAction,decision:'approve'|'reject')=>{
    if(!threadId||busy)return;
    setBusy(true);
    setMessages((items)=>items.map((item)=>item.pendingAction?.action_id===pendingAction.action_id?{...item,pendingAction:null}:item));
    setMessages((items)=>[...items,{from:'you',text:decision==='approve'?tx('Confirm'):tx('Cancel')}]);
    try{
      const response=await api<AssistantChatResult>('/agent/confirm',{method:'POST',body:{thread_id:threadId,action_id:pendingAction.action_id,decision,mode:'text'}});
      appendAssistantResult(response);
    }catch(cause){
      const message=cause instanceof Error?cause.message:'Could not complete confirmation.';
      setMessages((items)=>[...items,{from:'assistant',text:message}]);
      toast.error(message);
    }finally{
      setBusy(false);
    }
  };
  const send=async(prompt=input)=>{
    const text=prompt.trim();
    if(!text||busy)return;
    const history=messages.slice(-12).map((message)=>({role:message.from==='you'?'user' as const:'assistant' as const,content:message.text}));
    setBusy(true);
    setMessages((items)=>[...items,{from:'you',text}]);
    setInput('');
    setSuggestionsOpen(false);
    const localRoutes:[RegExp,string,string][]=[
      [/(service|plumb|clean|electric|price)/i,'services','Opening the service catalogue.'],
      [/(booking|appointment|track|invoice)/i,'bookings','Opening your bookings.'],
      [/(profile|account|personal details)/i,'profile','Opening your profile.'],
      [/(notification|alert)/i,'notifications','Opening your notifications.'],
      [/(setting|language|dark mode)/i,'settings','Opening your settings.'],
      [/(worker job|my jobs|work opportunities)/i,'jobs','Opening your work dashboard.'],
    ];
    const localRoute=localRoutes.find(([pattern])=>pattern.test(text));
    try{
      const response=await api<AssistantChatResult>('/ai/chat',{method:'POST',body:{message:text,history,language:i18n.language.split('-')[0],...(threadId?{thread_id:threadId}:{})}});
      appendAssistantResult(response,localRoute);
    }catch(cause){
      if(localRoute){
        setMessages((items)=>[...items,{from:'assistant',text:tx(localRoute[2])}]);
        const localPaths:Record<string,string>={services:'/services',bookings:'/bookings',profile:'/profile',notifications:'/notifications',settings:'/settings',jobs:'/jobs'};
        if(localRoute[1]!=='jobs'||user?.role==='worker'){
          navigate(localPaths[localRoute[1]]);
          onNavigate();
        }
      }else{
        const message=cause instanceof Error?cause.message:'The assistant could not connect.';
        setMessages((items)=>[...items,{from:'assistant',text:tx('I could not connect just now. Please try again or use the app navigation.')}]);
        toast.error(message);
      }
    }finally{
      setBusy(false);
    }
  };
  const speak=(text:string)=>{if('speechSynthesis'in window){window.speechSynthesis.cancel();const utterance=new SpeechSynthesisUtterance(text);utterance.lang=({en:'en-IN',ta:'ta-IN',hi:'hi-IN'}[i18n.language.split('-')[0] as 'en'|'ta'|'hi']||'en-IN');window.speechSynthesis.speak(utterance);}};
  const startVoice=()=>{
    const Recognition=(window as Window & {webkitSpeechRecognition?:new()=>SpeechRecognitionLike;SpeechRecognition?:new()=>SpeechRecognitionLike}).SpeechRecognition||(window as Window & {webkitSpeechRecognition?:new()=>SpeechRecognitionLike}).webkitSpeechRecognition;
    if(!Recognition){toast.info(tx('Voice input is not available in this browser. You can type your question instead.'));return;}
    const recognition=new Recognition();recognition.lang=({en:'en-IN',ta:'ta-IN',hi:'hi-IN'}[i18n.language.split('-')[0] as 'en'|'ta'|'hi']||'en-IN');
    recognition.onresult=(event: {results:ArrayLike<ArrayLike<{transcript:string}>>})=>{const transcript=event.results[0][0].transcript;setInput(transcript);setListening(false);void send(transcript);};
    recognition.onerror=()=>setListening(false);recognition.onend=()=>setListening(false);setListening(true);recognition.start();
  };
  const starters=['General questions','Explore services','Booking help','Track a booking','Payments','Worker support'].map((phrase)=>tx(phrase));
  return <div className="assistant-overlay">
    <section ref={dialogRef} tabIndex={-1} className="assistant-shell" role="dialog" aria-modal="true" aria-labelledby="assistant-heading">
      <header className="assistant-topbar">
        <button aria-label={tx('Close assistant')} onClick={onClose}><ArrowLeft/></button>
        <div><b id="assistant-heading">{tx(messages.length?'How Can I Help You?':'Your Voice Assistant')}</b><small>{tx('Daily Utility · here to help')}</small></div>
        <button aria-label={tx('More assistant options')} onClick={()=>setSuggestionsOpen((value)=>!value)}><MoreHorizontal/></button>
      </header>
      <main className={`assistant-stage ${messages.length?'has-messages':''}`}>
        {!messages.length ? <>
          <div className="assistant-welcome"><span>{tx('Welcome, {{name}} 👋',{name:user?.name?.split(' ')[0]||'there'})}</span><h1>{tx('How may I assist you today?')}</h1><p>{tx('Ask a question or choose a topic to get started.')}</p></div>
          <div className="assistant-starters">{starters.map((item)=><button key={item} onClick={()=>void send(item)}>{item}</button>)}</div>
          <div className={`assistant-orb ${listening?'is-listening':''}`} aria-hidden="true"><i/><i/><i/><span className="assistant-orb-core"><Sparkles/></span><div className="assistant-wave">{[17,25,34,22,30,18].map((height,index)=><i key={index} style={{height}}/>)}</div></div>
          {listening&&<span className="assistant-listening" role="status"><i/> {tx("I'm listening…")}</span>}
        </>:<div className="assistant-conversation" aria-live="polite">
          {messages.map((message,index)=>message.from==='you'
            ? <div className="assistant-user-message" key={index}>{message.text}</div>
            : <article className="assistant-reply-card" key={index}><header><span><Sparkles size={16}/> {tx('Daily Utility AI')}</span><small>{tx('Just now')}</small></header><p>{message.text}</p>{message.uiCard?.items?.length&&message.uiCard.type!=='confirmation'?<div className="assistant-card-items">{message.uiCard.items.slice(0,3).map((item,idx)=><small key={idx}>{String(item.name||item.code||item.service||message.uiCard?.title||'')}{item.base_price!==undefined?` · ₹${String(item.base_price)}`:item.status?` · ${String(item.status)}`:''}</small>)}</div>:null}{message.pendingAction?<div className="assistant-confirm-actions"><Button kind="primary" disabled={busy} onClick={()=>void confirmAction(message.pendingAction!,'approve')}>{tx('Confirm')}</Button><Button kind="secondary" disabled={busy} onClick={()=>void confirmAction(message.pendingAction!,'reject')}>{tx('Cancel')}</Button></div>:null}<button aria-label={tx('Read response aloud')} onClick={()=>speak(message.spokenText||message.text)}><Volume2 size={15}/> {tx('Listen')}</button></article>)}
          {busy&&<article className="assistant-reply-card assistant-thinking" role="status"><span><Sparkles size={16}/> {tx('Thinking…')}</span></article>}
        </div>}
      </main>
      {suggestionsOpen&&<div className="assistant-extra-suggestions">{starters.map((item)=><button key={item} onClick={()=>void send(item)}>{item}</button>)}</div>}
      <form className="assistant-composer" onSubmit={(event)=>{event.preventDefault();void send();}}>
        <button type="button" aria-label={tx('Show suggested topics')} onClick={()=>setSuggestionsOpen((value)=>!value)}><Plus/></button>
        <input aria-label={tx('Ask anything')} placeholder={tx('Ask Anything…')} value={input} onChange={(event)=>setInput(event.target.value)} disabled={busy} />
        {input.trim() ? <button className="assistant-send" aria-label={tx('Send message')} type="submit" disabled={busy}><Send/></button> : <button className={`assistant-mic ${listening?'is-listening':''}`} aria-label={listening?tx('Listening'):tx('Start voice input')} type="button" onClick={startVoice} disabled={busy}><Mic/></button>}
      </form>
      <small className="assistant-disclaimer">{tx('Voice features use your browser and microphone permission. AI responses can be inaccurate.')}</small>
    </section>
  </div>;
}

function Login({onLogin}:{onLogin:(user:User)=>void}) {
  const navigate=useNavigate();
  const {register,setValue,handleSubmit,formState:{errors}}=useForm<LoginCredentials>({resolver:zodResolver(loginSchema)});
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [testEnabled,setTestEnabled]=useState(false);
  const [testRole,setTestRole]=useState<'customer'|'worker'>('customer');
  useEffect(()=>{api<{test_logins_enabled:boolean}>('/auth/config').then((config)=>setTestEnabled(config.test_logins_enabled)).catch(()=>{});},[]);
  const fillTestAccount=(role:'customer'|'worker')=>{
    setTestRole(role);
    setValue('email',role==='customer'?'customer.test@workerconnect.local':'worker.test@workerconnect.local');
    setValue('password',role==='customer'?'CustomerTest123!':'WorkerTest123!');
  };
  const submit=async({email,password}:LoginCredentials)=>{
    setBusy(true);
    setError('');
    try{
      const result=await api<{access_token:string;user:User}>('/auth/login',{method:'POST',body:{email_or_id:email,password,...(testEnabled?{role:testRole}:{})}});
      setAccessToken(result.access_token);
      onLogin(result.user);
      navigate('/');
    }catch(cause){setError(cause instanceof Error?cause.message:'Unable to sign in. Please try again.');}
    finally{setBusy(false);}
  };
  return <AuthLayout image="onboarding.webp" title={<>Everyday help,<br/><em>beautifully simple.</em></>} copy="Book trusted professionals, follow every step, and get thoughtful support whenever you need it.">
    <form className="auth-form" onSubmit={handleSubmit(submit)}>
      <div className="auth-brand"><img src={photo('logo.webp')} alt=""/><span>Daily Utility</span></div>
      <span className="eyebrow">WELCOME BACK</span><h1>Sign in to continue</h1><p>Use your email and password to access your account.</p>
      {testEnabled&&<div className="test-login"><span>DEVELOPMENT TEST ACCOUNT</span><div><button type="button" className={testRole==='customer'?'selected':''} onClick={()=>fillTestAccount('customer')}>Customer</button><button type="button" className={testRole==='worker'?'selected':''} onClick={()=>fillTestAccount('worker')}>Worker</button></div><small>Demo accounts are enabled for local testing.</small></div>}
      <Input label="Email address" type="email" autoComplete="username" spellCheck={false} placeholder="you@example.com" {...register('email')} error={errors.email?.message}/>
      <Input label="Password" type="password" autoComplete="current-password" placeholder="Enter your password" {...register('password')} error={errors.password?.message}/>
      <div className="auth-options"><label><input type="checkbox"/> Remember me</label><NavLink to="/forgot-password">Forgot password?</NavLink></div>
      {error&&<p className="form-error" role="alert">{error}</p>}
      <Button type="submit" disabled={busy}>{busy?'Signing in…':'Sign in'} <ArrowRight size={17}/></Button>
      <p className="auth-foot">New to Daily Utility? <NavLink to="/register">Create an account</NavLink></p>
    </form>
  </AuthLayout>;
}
function Register({onLogin}:{onLogin:(user:User)=>void}) {
  const [step,setStep]=useState(1);
  const [role,setRole]=useState<'customer'|'worker'|''>('');
  const [name,setName]=useState('');
  const [email,setEmail]=useState('');
  const [mobile,setMobile]=useState('');
  const [password,setPassword]=useState('');
  const [otp,setOtp]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [selectedCategories,setSelectedCategories]=useState<string[]>([]);
  const navigate=useNavigate();
  const servicesQuery=useServices();
  const workerCategories=[...new Set((servicesQuery.data||[]).map((service)=>service.worker_category||service.category).filter(Boolean))];
  const progress=step===1?33:step===2?66:100;
  useEffect(()=>{
    if(!selectedCategories.length&&workerCategories.length)setSelectedCategories(workerCategories.slice(0,1));
  },[workerCategories.length,selectedCategories.length]);
  useEffect(()=>{
    if(servicesQuery.error)setError(servicesQuery.error instanceof Error?servicesQuery.error.message:'Could not load worker service categories.');
  },[servicesQuery.error]);
  const nextDetails=(event:React.FormEvent)=>{event.preventDefault();setStep(2);setError('');};
  const sendCode=async()=>{
    if(!role){setError('Choose Customer or Worker to continue.');return;}
    if(role==='worker'&&!selectedCategories.length){setError('Select at least one service category.');return;}
    setBusy(true);
    try{await api('/auth/otp/send',{method:'POST',body:{mobile,purpose:'register'}});setStep(3);setError('');}
    catch(cause){setError(cause instanceof Error?cause.message:'Could not send a code.');}
    finally{setBusy(false);}
  };
  const finish=async(event:React.FormEvent)=>{
    event.preventDefault();
    setBusy(true);
    try{
      const result=await api<{access_token:string;user:User}>('/auth/register',{method:'POST',body:{
        mobile,purpose:'register',otp,name,email,role,password,
        ...(role==='worker'?{category:selectedCategories[0],categories:selectedCategories}:{}),
      }});
      setAccessToken(result.access_token);onLogin(result.user);navigate('/');
    }catch(cause){setError(cause instanceof Error?cause.message:'Could not create your account.');}
    finally{setBusy(false);}
  };
  return <AuthLayout image="worker-illustration.webp" title={<>Good people.<br/><em>Better days.</em></>} copy="Get reliable help for home, or find meaningful work in your community.">
    <form className="auth-form" onSubmit={step===1?nextDetails:step===3?finish:(event)=>{event.preventDefault();void sendCode();}}>
      <div className="auth-brand"><img src={photo('logo.webp')} alt=""/><span>Daily Utility</span></div>
      <div className="progress-label"><span>ACCOUNT SETUP · STEP {step} OF 3</span><b>{progress}%</b></div>
      <div className="progress-track"><i style={{width:`${progress}%`}}/></div>
      <h1>{step===1?'Your details first.':step===2?'How will you use Daily Utility?':'Verify your mobile.'}</h1>
      <p>{step===1?'Let’s start with the basics. You can choose your account type next.':step===2?'Choose your account type and professional services.':'Enter the six digit code sent to your phone.'}</p>
      {step===1&&<><Input label="Full name" autoComplete="name" required minLength={2} value={name} onChange={(event)=>setName(event.target.value)} placeholder="Your full name"/><Input label="Email address" type="email" autoComplete="username" spellCheck={false} required value={email} onChange={(event)=>setEmail(event.target.value)} placeholder="you@example.com"/><Input label="Mobile number" type="tel" autoComplete="tel" required value={mobile} onChange={(event)=>setMobile(event.target.value)} placeholder="+91 98765 43210"/><Input label="Create password" type="password" autoComplete="new-password" required minLength={8} value={password} onChange={(event)=>setPassword(event.target.value)} placeholder="At least 8 characters"/></>}
      {step===2&&<><div className="role-options"><button type="button" className={role==='customer'?'chosen':''} onClick={()=>setRole('customer')}><span className="role-icon"><Home/></span><b>I need home services</b><small>Book trusted help in your neighbourhood.</small></button><button type="button" className={role==='worker'?'chosen':''} onClick={()=>setRole('worker')}><span className="role-icon"><Wrench/></span><b>I’m a professional</b><small>Find local jobs for your skills.</small></button></div>
        {role==='worker'&&<section className="registration-worker-categories"><label className="field"><span>Primary service</span><select aria-label="Primary worker service" value={selectedCategories[0]||''} onChange={(event)=>setSelectedCategories((current)=>[event.target.value,...current.filter((item)=>item!==event.target.value)])}><option value="">Select a service</option>{workerCategories.map((category)=><option key={category} value={category}>{category}</option>)}</select></label><fieldset className="worker-category-options"><legend>Other services you provide</legend>{workerCategories.map((category)=><label key={category}><input type="checkbox" checked={selectedCategories.includes(category)} onChange={(event)=>setSelectedCategories((current)=>event.target.checked?[...current,category]:current.filter((item)=>item!==category))}/>{category}</label>)}</fieldset></section>}
      </>}
      {step===3&&<><p className="code-hint">A one-time code was sent to {mobile}.</p><Input label="6-digit verification code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} required value={otp} onChange={(event)=>setOtp(event.target.value)} placeholder="000000"/></>}
      {error&&<p className="form-error" role="alert">{error}</p>}
      <Button type="submit" disabled={busy}>{busy?'Please wait…':step===1?'Continue':step===2?'Send verification code':'Verify & create account'} <ArrowRight size={17}/></Button>
      {step>1&&<button type="button" className="back-link centered" onClick={()=>setStep(step-1)}><ArrowLeft size={16}/> Back</button>}
      <p className="auth-foot">Already registered? <NavLink to="/login">Sign in</NavLink></p>
    </form>
  </AuthLayout>;
}
function AuthLayout({image,title,copy,children}:{image:string;title:React.ReactNode;copy:string;children:React.ReactNode}) { return <div className="auth-layout"><section className="auth-art"><div className="auth-art-brand"><img src={photo('logo.webp')} alt=""/> Daily Utility</div><img className="auth-illustration" src={photo(image)} alt=""/><div className="auth-promise"><span className="eyebrow">LOCAL CARE, MADE PERSONAL</span><h2>{title}</h2><p>{copy}</p><div><span><ShieldCheck/> Verified professionals</span><span><Star/> Community rated</span></div></div></section>{children}</div>; }
function Onboarding() { const navigate=useNavigate(); return <div className="onboarding"><img src={photo('onboarding.webp')} alt="A comfortable home"/><span className="eyebrow">DAILY UTILITY</span><h1>Your home,<br/>our responsibility.</h1><p>Thoughtful, trusted help for everyday life. Find your local professional in just a few taps.</p><Button onClick={()=>navigate('/login')}>Let’s get started <ArrowRight/></Button><button onClick={()=>navigate('/login')}>I already have an account</button></div>; }
function ForgotPassword() { const [sent,setSent]=useState(false);return <div className="auth-simple"><NavLink className="back-link" to="/login"><ArrowLeft/> Back to login</NavLink><span className="eyebrow">ACCOUNT RECOVERY</span><h1>{sent?'Check your inbox':'Forgot your password?'}</h1><p>{sent?'If there’s an account for this email, we’ll send reset instructions.':'Enter the email address linked to your account and we’ll send reset instructions.'}</p>{!sent&&<form onSubmit={(e)=>{e.preventDefault();setSent(true);toast.success('If the address is registered, recovery instructions are on the way.');}}><Input label="Email address" type="email" required placeholder="you@example.com"/><Button type="submit">Send reset instructions <ArrowRight/></Button></form>}</div>; }
function EmptyState({title,detail,action}:{title:string;detail:string;action?:React.ReactNode}) {return <div className="empty-state"><span><Sparkles/></span><h2>{tx(title)}</h2><p>{tx(detail)}</p>{action}</div>;}
function SkeletonList() {return <div className="skeleton-list" aria-label="Loading bookings"><i/><i/><i/></div>;}

export default App;
