import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { AnimatePresence, LazyMotion, domAnimation, m, useReducedMotion } from 'framer-motion';
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { AlertTriangle, Activity, ArrowDown, ArrowLeft, ArrowRight, Bell, Bot, BriefcaseBusiness, CalendarDays, Camera, Check, ChevronRight, Clock3, Copy, CreditCard, ExternalLink, Eye, FileText, Headphones, Home, LogOut, MapPin, MessageSquare, Mic, Moon, Phone, RefreshCw, RotateCcw, Search, Settings, Share2, ShieldCheck, Sparkles, Star, Trash2, Upload, UserRound, Users, Volume2, Wallet, Wrench, X } from 'lucide-react';
import { toast } from 'sonner';
import { useTranslation } from 'react-i18next';
import { API_URL, ApiError, TOKEN_KEY, api, download, getAccessToken, getCurrentCoordinates, isUnauthorizedError, reverseGeocodeAddress, setAccessToken, subscribeUnauthorized } from './services/api';
import type { Booking, NotificationItem, PromotionalCampaign, Service, ServiceCategory, User } from './features/types';
import { assignUniqueServiceImages, getServiceImage } from './features/service-media';
import { useAuthStore } from './features/auth/auth-store';
import { applyThemeToDocument, THEME_STORAGE_KEY, useThemeStore } from './features/theme/theme-store';
import { useCartStore } from './features/cart/cart-store';
import i18n, { normalizeLanguage, setAppLanguage, SUPPORTED_LANGUAGES, tx, type AppLanguage } from './i18n';
import { useUiStore } from './features/ui/ui-store';
import { useOnlineStatus } from './hooks/useOnlineStatus';
import { useCountUp } from './hooks/useCountUp';
import { itemVariants, listVariants, pageVariants } from './motion/presets';
import { useMotionEffects } from './hooks/useMotionEffects';
import { Button, IconButton, Input, Surface, Status, type IconButtonProps } from './components/ui/primitives';
import { BottomSheet } from './components/ui/BottomSheet';
import { ThemeToggle } from './components/ui/ThemeToggle';
import { LanguageToggle } from './components/ui/LanguageToggle';
import { HomeLiveLocationBar, TopLocationChip } from './components/ui/LiveLocationControl';
import { CountryPhoneInput } from './components/ui/CountryPhoneInput';
import { clearStoredLocation, hydrateSavedLocation, useLiveLocationStore } from './features/location/live-location-store';
import { DEFAULT_COUNTRY, splitE164, validatePhoneForCountry, type CountryOption, addressSchema, nameSchema, otpSchema } from './features/validation/schemas';
import { SplashScreen } from './screens/SplashScreen';
import { VoiceAssistantMode, type VoiceTurnResult } from './components/organisms/VoiceAssistantMode';
import type { SavedAddress } from './components/organisms/ProfileAddresses';

const BookingLocationMap = lazy(() => import('./components/organisms/BookingLocationMap').then((module) => ({ default: module.BookingLocationMap })));
const BookingLocationShare = lazy(() => import('./components/organisms/BookingLocationShare').then((module) => ({ default: module.BookingLocationShare })));
const ServiceAdmin = lazy(() => import('./components/organisms/ServiceAdmin').then((module) => ({ default: module.ServiceAdmin })));
const AdminUserManagement = lazy(() => import('./components/organisms/AdminUserManagement').then((module) => ({ default: module.AdminUserManagement })));
const AdminUserReports = lazy(() => import('./components/organisms/AdminUserManagement').then((module) => ({ default: module.AdminUserReports })));
const AdminWorkerReports = lazy(() => import('./components/organisms/AdminUserManagement').then((module) => ({ default: module.AdminWorkerReports })));
const WorkerDocuments = lazy(() => import('./components/organisms/WorkerDocuments').then((module) => ({ default: module.WorkerDocuments })));
const ProfileEditor = lazy(() => import('./components/organisms/ProfileEditor').then((module) => ({ default: module.ProfileEditor })));
const ProfileAddresses = lazy(() => import('./components/organisms/ProfileAddresses').then((module) => ({ default: module.ProfileAddresses })));
const RefundManager = lazy(() => import('./components/organisms/RefundManager').then((module) => ({ default: module.RefundManager })));
const AdminLogin = lazy(() => import('./components/organisms/AdminLogin').then((module) => ({ default: module.AdminLogin })));
const FloatingCategories = lazy(() => import('./components/organisms/FloatingCategories').then((module) => ({ default: module.FloatingCategories })));
const WorkerExtrasPanel = lazy(() => import('./components/organisms/WorkerExtrasPanel').then((module) => ({ default: module.WorkerExtrasPanel })));
const BookingEnhancements = lazy(() => import('./components/organisms/BookingEnhancements').then((module) => ({ default: module.BookingEnhancements })));
const AgencyAdminExtras = lazy(() => import('./components/organisms/AgencyAdminWorkspace').then((module) => ({ default: module.AgencyAdminExtras })));
const SharedBookingTracking = lazy(() => import('./components/organisms/SharedBookingTracking').then((module) => ({ default: module.SharedBookingTracking })));
const JobCompletionSuccess = lazy(() => import('./components/organisms/JobCompletionSuccess').then((module) => ({ default: module.JobCompletionSuccess })));
const ProfessionalProfile = lazy(() => import('./components/organisms/ProfessionalProfile').then((module) => ({ default: module.ProfessionalProfile })));

const photo = (name: string) => new URL(`./assets/figma/${name}`, import.meta.url).href;
const money = (amount: number) => `₹${amount.toLocaleString('en-IN')}`;
const titleCase = (value = '') => value.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
function normalizeMobileInput(raw: string) {
  const compact = raw.replace(/[\s()-]/g, '');
  if (/^\d{10}$/.test(compact)) return `+91${compact}`;
  return compact;
}
function isValidInternationalMobile(mobile: string) {
  return /^\+\d{8,20}$/.test(mobile);
}
function formatScheduledDateLabel(iso: string, lang: string) {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '';
  return parsed.toLocaleDateString(lang === 'en' ? 'en-GB' : lang, {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  });
}
function formatScheduledTimeLabel(iso: string) {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '';
  return parsed
    .toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', hour12: true })
    .replace(/\b(am|pm)\b/i, (match) => match.toUpperCase());
}

type RazorpayResponse = { razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string };
type InvoiceDetail = {
  id?: string | null;
  invoice_number: string;
  booking_id?: string;
  customer?: string;
  customer_mobile?: string;
  customer_email?: string;
  worker?: string;
  worker_mobile?: string;
  service?: string;
  total_amount: number;
  payment_status: string;
  payment_method?: string | null;
  paid_at?: string | null;
  payment_confirmed_at?: string | null;
  invoice_status?: 'not_generated' | 'generated';
  base_amount?: number;
  platform_fee_amount?: number;
  platform_fee_set_at?: string | null;
  platform_fee_confirmed_at?: string | null;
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
    Razorpay?: new (options: RazorpayOptions) => {
      open: () => void;
      on?: (event: string, cb: (payload: { error?: { description?: string } }) => void) => void;
    };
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

const customerLinks = [{ to: '/', label: 'Home', icon: Home }, { to: '/services', label: 'Services', icon: Wrench }, { to: '/bookings', label: 'Bookings', icon: CalendarDays }, { to: '/profile', label: 'Profile', icon: UserRound }];
const workerLinks = [{ to: '/', label: 'Home', icon: Home }, { to: '/payments', label: 'Payments', icon: Wallet }, { to: '/bookings', label: 'History', icon: CalendarDays }, { to: '/profile', label: 'Profile', icon: UserRound }];
const agencyLinks = [{ to: '/', label: 'Overview', icon: Activity }, { to: '/bookings', label: 'Bookings', icon: CalendarDays }, { to: '/workers', label: 'Worker approval', icon: Users }, { to: '/admin/users', label: 'Users', icon: Users }, { to: '/admin/services', label: 'Services', icon: Wrench }, { to: '/analytics', label: 'Analytics', icon: Activity }, { to: '/profile', label: 'Profile', icon: UserRound }];

function App() {
  useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user, setUser, clearUser, clearSession } = useAuthStore();
  const reduced = useReducedMotion();
  const [checking, setChecking] = useState(Boolean(getAccessToken()));
  const role = user?.role === 'worker' ? 'worker' : 'customer';
  const links = user?.role === 'agency' ? agencyLinks : role === 'worker' ? workerLinks : customerLinks;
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
    const apply = () => applyThemeToDocument(theme);
    apply();
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const onStorage = (event: StorageEvent) => {
      if (event.key === THEME_STORAGE_KEY) void useThemeStore.persist.rehydrate();
    };
    media.addEventListener('change', apply);
    window.addEventListener('storage', onStorage);
    return () => {
      media.removeEventListener('change', apply);
      window.removeEventListener('storage', onStorage);
    };
  }, [theme]);
  useEffect(() => {
    document.documentElement.lang = normalizeLanguage(i18n.resolvedLanguage || i18n.language);
  }, [i18n.language, i18n.resolvedLanguage]);
  useEffect(() => {
    const segment = location.pathname.split('/')[1];
    document.title = segment ? `${titleCase(segment)} | Daily Utility` : 'Daily Utility';
  }, [location.pathname]);
  const isPublicShare = location.pathname.startsWith('/track/');
  const isAuth = ['/login', '/register', '/onboarding', '/forgot-password', '/admin/login'].includes(location.pathname) || isPublicShare;
  const isHomePage = location.pathname === '/' || !/^\/(services|service\/|jobs|payments|bookings|booking\/|track\/|notifications|profile|workers|analytics|admin\/|settings|splash)/.test(location.pathname);
  const isWorkerDashboardHeader = user?.role === 'worker' && (location.pathname === '/' || location.pathname === '/jobs');
  const isProtectedPath = (pathname: string) => /^\/(bookings|booking\/|jobs|payments|profile|notifications|workers$|analytics|admin\/|settings)/.test(pathname);
  const historyDepthRef = useRef(0);
  const lastLocationKeyRef = useRef(location.key);
  useEffect(() => {
    if (location.key !== lastLocationKeyRef.current) {
      lastLocationKeyRef.current = location.key;
      historyDepthRef.current += 1;
    }
  }, [location.key]);
  useEffect(() => {
    if (user?.saved_location) {
      hydrateSavedLocation(user.saved_location);
    }
  }, [user?.id, user?.saved_location]);
  const goBackRef = useRef<() => void>(() => undefined);
  const chatOpenRef = useRef(chatOpen);
  chatOpenRef.current = chatOpen;
  const pathnameRef = useRef(location.pathname);
  pathnameRef.current = location.pathname;
  useEffect(() => {
    const capApp = (window as unknown as {
      Capacitor?: {
        Plugins?: {
          App?: {
            addListener?: (
              eventName: string,
              cb: (event: { url?: string; canGoBack?: boolean }) => void,
            ) => Promise<{ remove: () => void }> | { remove: () => void };
            exitApp?: () => void;
          };
        };
      };
    }).Capacitor?.Plugins?.App;
    if (!capApp?.addListener) return undefined;
    let cancelled = false;
    let urlHandle: { remove: () => void } | undefined;
    let backHandle: { remove: () => void } | undefined;
    Promise.resolve(capApp.addListener('appUrlOpen', ({ url }) => {
      if (!url) return;
      const match = url.match(/\/track\/([A-Za-z0-9_-]+)/) || url.match(/^dailyutility:\/\/track\/([A-Za-z0-9_-]+)/i);
      if (match?.[1]) navigate(`/track/${encodeURIComponent(match[1])}`, { replace: true });
    })).then((res) => {
      if (cancelled) res?.remove?.();
      else urlHandle = res;
    }).catch(() => undefined);
    Promise.resolve(capApp.addListener('backButton', ({ canGoBack }) => {
      if (chatOpenRef.current) {
        setChatOpen(false);
        return;
      }
      const openDialog = document.querySelector('[role="dialog"]');
      if (openDialog) {
        document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
        return;
      }
      const path = pathnameRef.current;
      const isRootScreen = path === '/' || path === '/login' || path === '/onboarding';
      if (path === '/register' || path === '/admin/login') {
        if (historyDepthRef.current > 0 || canGoBack) {
          historyDepthRef.current = Math.max(0, historyDepthRef.current - 1);
          navigate(-1);
        } else {
          navigate('/login', { replace: true });
        }
        return;
      }
      if (!isRootScreen) {
        goBackRef.current();
        return;
      }
      capApp.exitApp?.();
    })).then((res) => {
      if (cancelled) res?.remove?.();
      else backHandle = res;
    }).catch(() => undefined);
    return () => {
      cancelled = true;
      urlHandle?.remove?.();
      backHandle?.remove?.();
    };
  }, [navigate]);
  useEffect(() => {
    const token = getAccessToken();
    if (!token) {
      clearUser();
      setChecking(false);
      return;
    }
    api<User>('/auth/me')
      .then(setUser)
      .catch((cause: unknown) => {
        if (isUnauthorizedError(cause)) {
          clearSession();
          queryClient.clear();
          if (isProtectedPath(location.pathname)) {
            toast.error(tx('Your session expired. Please sign in again.'));
            navigate('/login', { replace: true, state: { from: location.pathname } });
          }
        }
      })
      .finally(() => setChecking(false));
    // Session restoration runs once at app startup.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    return subscribeUnauthorized(({ hadToken }) => {
      clearSession();
      queryClient.clear();
      if (location.pathname.startsWith('/track/')) return;
      if (hadToken) {
        toast.error(tx('Your session expired. Please sign in again.'));
      }
      if (!['/login', '/register', '/onboarding', '/forgot-password', '/admin/login'].includes(location.pathname)) {
        navigate('/login', { replace: true, state: { from: location.pathname } });
      }
    });
  }, [clearSession, location.pathname, navigate, queryClient]);
  useEffect(() => {
    const onAuthStorage = (event: StorageEvent) => {
      if (event.key === TOKEN_KEY && !event.newValue) {
        clearUser();
        queryClient.clear();
      }
    };
    window.addEventListener('storage', onAuthStorage);
    return () => window.removeEventListener('storage', onAuthStorage);
  }, [clearUser, queryClient]);
  const logout = () => {
    api('/auth/logout', { method: 'POST' }).catch(() => undefined);
    clearSession();
    clearStoredLocation();
    historyDepthRef.current = 0;
    queryClient.clear();
    toast.success('You’re signed out.');
    navigate('/login', { replace: true });
  };
  const goBack = () => {
    const fallbacks: Array<[RegExp, string]> = [
      [/^\/service\/[^/]+$/, '/services'],
      [/^\/booking\/[^/]+\/completed$/, '/bookings'],
      [/^\/booking\/[^/]+$/, '/bookings'],
      [/^\/workers\/[^/]+$/, '/services'],
      [/^\/admin\/(?:users|services|reports\/)/, '/'],
      [/^\/(?:services|bookings|jobs|payments|notifications|profile|workers|analytics|settings)$/, '/'],
    ];
    const fallback = fallbacks.find(([pattern]) => pattern.test(location.pathname))?.[1] || '/';
    if (location.key === 'default' || historyDepthRef.current <= 0) {
      navigate(fallback, { replace: true });
    } else {
      historyDepthRef.current = Math.max(0, historyDepthRef.current - 1);
      navigate(-1);
    }
  };
  goBackRef.current = goBack;
  if (checking) return <div className="boot"><img src={photo('logo.webp')} alt="" /><span>Daily Utility</span></div>;
  if (!isAuth && !user) return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />;
  return <LazyMotion features={domAnimation} strict><div className="app-frame" inert={chatOpen || undefined}>
    {!online && <div className="offline-banner" role="status">{tx('You’re offline. Showing saved service information.')}</div>}
    {isPublicShare && (
      <header className="shared-public-topbar">
        <NavLink to="/" className="shared-public-brand"><img src={photo('logo.webp')} alt="" /><span>daily<span>utility</span></span></NavLink>
        <div className="topbar-actions"><LanguageToggle showToast /><ThemeToggle /></div>
      </header>
    )}
    {!isAuth && <>
      <aside className="sidebar" aria-label="Main navigation">
        <div className="brand"><img src={photo('logo.webp')} alt="" /><span>daily<span>utility</span></span></div>
        <p className="nav-caption">{tx('WORKSPACE')}</p>{links.map(({ to, label, icon: Icon }) => <NavLink end={to === '/'} to={to} className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`} key={to}><Icon size={19} strokeWidth={1.8} /><span>{tx(label)}</span></NavLink>)}
        <div className="side-help"><span className="help-icon"><Headphones size={19} /></span><b>{tx('Need a hand?')}</b><small>{tx('We’re here to help.')}</small><button onClick={() => setChatOpen(true)}>{tx('Visit help centre')} <ArrowRight size={14} /></button></div>
        <button className="profile-mini" onClick={() => navigate('/profile')}><span className="avatar">{initials(user?.name)}</span><span><b>{user?.name || ''}</b><small>{titleCase(user?.role || '')}</small></span><ChevronRight size={16} /></button>
      </aside>
      <header className={`topbar ${isWorkerDashboardHeader ? 'is-worker-mobile-header' : ''}`}><div className="topbar-left">{!isHomePage && <IconButton className="page-back-button" label="Go back" onClick={goBack}><ArrowLeft/></IconButton>}<span className="breadcrumb">{tx(titleCase(location.pathname.split('/')[1] || 'Home'))}</span></div><div className="topbar-actions"><TopLocationChip />{isWorkerDashboardHeader && <div className="worker-mobile-header-center"><WorkerAvailabilityControl user={user} /></div>}<IconButton className="topbar-notifications-btn" label={unreadNotificationCount ? `Open notifications, ${unreadNotificationCount} unread` : 'Open notifications'} onClick={() => navigate('/notifications')}><Bell />{unreadNotificationCount > 0 && <i className="badge-dot" />}</IconButton></div></header>
    </>}
    <main className={`${isAuth ? 'auth-main' : 'main-content'}${['/register', '/login'].includes(location.pathname) ? ' is-register-split' : ''}`}>
      <AnimatePresence mode="wait"><m.div key={location.pathname} variants={pageVariants} initial={reduced ? 'reducedInitial' : 'initial'} animate={reduced ? 'reducedAnimate' : 'animate'} exit={reduced ? 'reducedExit' : 'exit'}>
        <Suspense fallback={<div className="screen-stack" role="status" aria-live="polite">{tx('Loading section…')}</div>}>
        <Routes location={location}>
          <Route path="/login" element={<Login onLogin={setUser} />} /><Route path="/admin/login" element={<AdminLogin />} /><Route path="/register" element={<Register onLogin={setUser} />} />
          <Route path="/splash" element={<SplashScreen logo={photo('logo.webp')} />} /><Route path="/onboarding" element={<Onboarding />} /><Route path="/forgot-password" element={<Navigate to="/login" replace />} />
          <Route path="/" element={user?.role === 'agency' ? <AgencyDashboard /> : user?.role === 'worker' ? <WorkerDashboard user={user} /> : <HomeScreen />} />
          <Route path="/services" element={<Services />} /><Route path="/service/:id" element={<ServiceDetail />} /><Route path="/jobs" element={<WorkerDashboard user={user} />} /><Route path="/payments" element={<WorkerPaymentsPage user={user} />} />
          <Route path="/bookings" element={<Bookings />} /><Route path="/booking/:id" element={<BookingDetail />} /><Route path="/booking/:id/completed" element={<JobCompletionSuccess />} />
          <Route path="/track/:token" element={<SharedBookingTracking />} />
          <Route path="/notifications" element={<Notifications user={user} />} /><Route path="/profile" element={<Profile user={user} onLogout={logout} />} />
          <Route path="/workers" element={<WorkerApproval />} /><Route path="/workers/:id" element={<ProfessionalProfile />} /><Route path="/analytics" element={<AgencyAnalytics />} />
          <Route path="/admin/users" element={<AdminUserManagement user={user} />} />
          <Route path="/admin/reports/users" element={<AdminUserReports />} />
          <Route path="/admin/reports/workers" element={<AdminWorkerReports />} />
          <Route path="/admin/services" element={<ServiceAdmin />} />
          <Route path="/settings" element={<SettingsScreen onLogout={logout} />} /><Route path="*" element={<HomeScreen />} />
        </Routes>
        </Suspense>
      </m.div></AnimatePresence>
    </main>
    {!isAuth && <nav className="bottom-nav" aria-label={tx('Mobile navigation')}>{links.map(({ to, label, icon: Icon }) => <NavLink end={to === '/'} to={to} key={to} className={({ isActive }) => `bottom-link ${isActive ? 'active' : ''}`}><span><Icon size={20} /></span><small>{tx(label)}</small></NavLink>)}</nav>}
    {!isAuth && <button className="support-fab" aria-label={tx('Help')} title={tx('Open Daily Utility Assistant')} onClick={() => setChatOpen(true)}><Headphones size={20} /><span>{tx('Help')}</span></button>}
  </div>
  {chatOpen && user && <Assistant user={user} onNavigate={() => setChatOpen(false)} onClose={() => setChatOpen(false)} />}
  </LazyMotion>;
}

function initials(name?: string) { return (name || 'U').split(' ').map((part) => part[0]).slice(0, 2).join('').toUpperCase(); }
function HomeScreen() {
  useTranslation();
  const [query, setQuery] = useState('');
  const [voiceListening, setVoiceListening] = useState(false);
  const [voiceLang, setVoiceLang] = useState<'en-IN' | 'ta-IN'>('en-IN');
  const navigate = useNavigate();
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const { recentSearches, addRecentSearch } = useCartStore();
  const { data: services } = useServices();
  const categoriesQuery = useQuery({ queryKey: ['categories'], queryFn: () => api<ServiceCategory[]>('/categories') });

  const search = (value: string) => {
    setQuery(value);
    const needle = value.toLowerCase();
    setSuggestions(
      value
        ? (services || [])
            .filter((service) =>
              `${service.name} ${tx(service.name)} ${service.category} ${tx(service.category)}`.toLowerCase().includes(needle),
            )
            .slice(0, 4)
            .map((service) => service.name)
        : [],
    );
  };

  const submitSearch = (term = query) => {
    const clean = term.trim();
    if (clean) addRecentSearch(clean);
    navigate(`/services?q=${encodeURIComponent(clean)}`);
  };

  const startVoiceSearch = () => {
    const Recognition = (window as Window & { webkitSpeechRecognition?: new () => SpeechRecognitionLike; SpeechRecognition?: new () => SpeechRecognitionLike }).SpeechRecognition
      || (window as Window & { webkitSpeechRecognition?: new () => SpeechRecognitionLike }).webkitSpeechRecognition;
    if (!Recognition) {
      toast.info(tx('Voice search is unavailable in this browser. Type your Tamil or English request instead.'));
      return;
    }
    const recognition = new Recognition();
    recognition.lang = voiceLang;
    recognition.onresult = (event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => {
      const transcript = event.results[0][0].transcript;
      setQuery(transcript);
      setVoiceListening(false);
      addRecentSearch(transcript);
      navigate(`/services?q=${encodeURIComponent(transcript)}`);
    };
    recognition.onerror = () => setVoiceListening(false);
    recognition.onend = () => setVoiceListening(false);
    setVoiceListening(true);
    recognition.start();
  };

  return <div className="screen-stack home-screen-stack">
    <section className="search-wrap home-search">
      <Search size={19} />
      <input
        aria-label={tx('Search services')}
        value={query}
        onChange={(event) => search(event.target.value)}
        onKeyDown={(event) => event.key === 'Enter' && submitSearch()}
        placeholder={tx('Search in English or Tamil (e.g., En veetla water leakage irukku)')}
      />
      <button type="button" className="voice-lang-chip" onClick={() => setVoiceLang((l) => l === 'en-IN' ? 'ta-IN' : 'en-IN')} title={tx('Switch voice search language')}>
        {voiceLang === 'ta-IN' ? 'தமிழ்' : 'EN'}
      </button>
      <IconButton label={tx(voiceListening ? 'Listening for voice search' : 'Voice search')} onClick={startVoiceSearch} className={voiceListening ? 'is-listening-icon' : ''}>
        <Mic size={17} />
      </IconButton>
      <button className="search-submit" aria-label={tx('Search')} onClick={() => submitSearch()}><ArrowRight size={18} /></button>
      {suggestions.length > 0 && <div className="autocomplete" role="listbox">{suggestions.map((item) => <button role="option" key={item} onClick={() => { setQuery(item); setSuggestions([]); submitSearch(item); }}><Search size={15} />{tx(item)}<ArrowRight size={15} /></button>)}</div>}
    </section>

    {recentSearches.length > 0 && (
      <div className="recent-searches-row">
        <small>{tx('Recent')}:</small>
        {recentSearches.map((term) => (
          <button key={term} type="button" className="recent-chip" onClick={() => submitSearch(term)}>{term}</button>
        ))}
      </div>
    )}

    <HomeLiveLocationBar />

    <Suspense fallback={null}>
      <FloatingCategories categories={categoriesQuery.data} services={services} />
    </Suspense>
  </div>;
}
function SectionHeader({ title, action, onAction }: { title: string; action: string; onAction: () => void }) { return <div className="section-header"><h2>{tx(title)}</h2><button onClick={onAction}>{tx(action)}<ArrowRight size={15} /></button></div>; }
function useServices() { return useQuery<Service[]>({ queryKey: ['services'], queryFn: () => api<Service[]>('/services') }); }
function ServiceCard({ service, imageUrl }: { service: Service; imageUrl?: string }) {
  useTranslation();
  const navigate = useNavigate();
  const resolvedImage = imageUrl || getServiceImage(service);
  return (
    <button className="service-card" onClick={() => navigate(`/service/${service.id}`)}>
      <div className="service-card-media">
        <img src={resolvedImage} alt={tx(service.name)} loading="lazy" />
      </div>
      <span className="service-card-body">
        <b>{tx(service.name)}</b>
        {service.description && <p className="service-card-desc">{tx(service.description)}</p>}
        {(service.review_count ?? 0) > 0 && (
          <span className="rating"><Star size={14} fill="currentColor" /> {service.rating} <i>({tx('{{count}} reviews', { count: service.review_count ?? 0 })})</i></span>
        )}
        <strong>{service.is_free ? tx('Free') : `${tx('From')} ${money(service.base_price)}`}</strong>
      </span>
    </button>
  );
}
function Services() {
  useTranslation();
  const reduced = useReducedMotion();
 const [params, setParams]=useSearchParams();
 const filter=params.get('category')||'All';
 const subFilter=params.get('subcategory')||'All';
 const [q,setQ]=useState(params.get('q')||'');
 const { addRecentSearch } = useCartStore();
 const locationQuery=params.get('location')||'';
 const serviceQuery=useQuery({
   queryKey:['services',locationQuery],
   queryFn:()=>api<Service[]>(`/services${locationQuery?`?location=${encodeURIComponent(locationQuery)}`:''}`),
 });
 const catalogServices=serviceQuery.data||[];
 const serviceImageMap=assignUniqueServiceImages(catalogServices);
 const [aiResults,setAiResults]=useState<Service[]|null>(null);
 const [summary,setSummary]=useState('');
 const [searching,setSearching]=useState(false);
 const runSearch=async()=>{
  if(!q.trim())return;
  addRecentSearch(q.trim());
  setSearching(true);
  try{const results=await api<Service[]>(`/services?q=${encodeURIComponent(q.trim())}`);setAiResults(results.slice(0,8));setSummary(results.length?tx('Matching services from the current catalogue.'):tx('No matching services found in the catalogue.'));}
  catch(cause){
    const needle=q.toLowerCase();
    setAiResults(catalogServices.filter((service)=>`${service.name} ${tx(service.name)} ${service.category} ${tx(service.category)} ${service.description} ${tx(service.description)}`.toLowerCase().includes(needle)));
    setSummary(tx('AI search is unavailable. Showing matching services from the current catalogue.'));
    toast.error(cause instanceof Error?cause.message:tx('AI search could not connect.'));
  }
  finally{setSearching(false);}
 };
 useEffect(()=>{if(params.get('q'))void runSearch();},[]);
 const availableAiIds=new Set(catalogServices.map((service)=>service.id));
 const needle=q.toLowerCase();
 const services=(aiResults||catalogServices).filter((service)=>(aiResults===null||availableAiIds.has(service.id))&&(filter==='All'||service.category===filter)&&(subFilter==='All'||!service.subcategory||service.subcategory===subFilter)&&(aiResults!==null||!q||`${service.name} ${tx(service.name)} ${service.category} ${tx(service.category)} ${service.subcategory||''} ${tx(service.subcategory||'')} ${service.description} ${tx(service.description)}`.toLowerCase().includes(needle)));
 return <div className="screen-stack services-screen-stack">
   <div className="search-wrap catalog-search"><Search size={18}/><input aria-label={tx('Search all services')} value={q} onChange={(event)=>{setQ(event.target.value);setAiResults(null);setSummary('');}} onKeyDown={(event)=>event.key==='Enter'&&void runSearch()} placeholder={tx('Search plumbing, cleaning...')}/><IconButton label={tx(searching?'Searching':'Search with AI')} onClick={()=>void runSearch()} disabled={searching}><Sparkles size={17}/></IconButton></div>
   {locationQuery && (
     <div className="service-location-filter">
       <span><MapPin size={14} /> {tx('Service location')}: <b>{locationQuery}</b></span>
       <button type="button" className="decline-link" onClick={() => { const next = new URLSearchParams(params); next.delete('location'); setParams(next); }}>{tx('Clear')}</button>
     </div>
   )}
   {serviceQuery.error&&<p role="alert" className="form-error">{serviceQuery.error instanceof Error?serviceQuery.error.message:tx('Could not load services.')}</p>}
   {summary&&<p className="search-summary" role="status">{summary}</p>}
   {serviceQuery.isFetching&&<p role="status">{tx('Loading services…')}</p>}
   <m.div className="service-grid catalog-grid" variants={listVariants} initial={reduced ? false : 'hidden'} animate="visible">{services.map((service)=><m.div key={service.id} variants={itemVariants}><ServiceCard service={service} imageUrl={serviceImageMap.get(service.id) || getServiceImage(service)} /></m.div>)}</m.div>
   {services.length===0&&!serviceQuery.isFetching&&<EmptyState title="No services match" detail="Try a different search or category."/>}
 </div>;
}
function ServiceDetail() {
  useTranslation();
  const navigate = useNavigate();
  const { id } = useParams();
  const { data: services, isPending, error } = useServices();
  const service = services?.find((item) => item.id === Number(id));
  const [sheet, setSheet] = useState(false);
  if (isPending) return <div className="screen-stack"><PageTitle eyebrow="SERVICE DETAILS" title="Loading service…" description="Checking the current service catalogue."/><SkeletonList/></div>;
  if (error) return <div className="screen-stack"><PageTitle eyebrow="SERVICE DETAILS" title="Service unavailable" description={error.message}/><Button onClick={() => navigate('/services')}>{tx('Browse services')}</Button></div>;
  if (!service) return <EmptyState title="Service not found" detail="This service may have been removed from the catalogue." action={<Button onClick={() => navigate('/services')}>{tx('Browse services')}</Button>} />;
  return <div className="screen-stack"><button className="back-link" onClick={() => navigate('/services')}><ArrowLeft size={17}/> {tx('All services')}</button><div className="detail-hero"><img src={getServiceImage(service)} alt={tx(service.name)} fetchPriority="high"/><div><span className="eyebrow">{tx(service.category)}</span><h1>{tx(service.name)}</h1><p>{tx(service.description)}</p>{(service.review_count ?? 0) > 0 && <span className="rating"><Star size={15} fill="currentColor"/>{service.rating} <i>({tx('{{count}} reviews', { count: service.review_count ?? 0 })})</i></span>}</div></div><div className="two-column"><Surface><h2>{tx('What’s included')}</h2><ul className="included-list"><li><Check/> {tx('Skilled, verified professional')}</li><li><Check/> {tx('Upfront pricing before work begins')}</li><li><Check/> {tx('Support throughout your booking')}</li></ul></Surface><Surface><span className="eyebrow">{tx(service.is_free?'NO CHARGE':'STARTING FROM')}</span><h2>{service.is_free?tx('Free'):`${money(service.base_price)} / ${tx('visit')}`}</h2><p>{tx(service.is_free?'This service is offered at no charge.':'Final price depends on the work required. Your professional confirms any changes first.')}</p><Button onClick={() => setSheet(true)}>{tx('Book this service')} <ArrowRight size={16}/></Button></Surface></div><BottomSheet open={sheet} onOpenChange={setSheet} title={tx('Choose a time')}><BookingRequest service={service} onDone={() => setSheet(false)}/></BottomSheet></div>;
}
function PageTitle({eyebrow,title,description}:{eyebrow:string;title:string;description:string}) { return <header className="page-title"><span className="eyebrow">{tx(eyebrow)}</span><h1>{tx(title)}</h1><p>{tx(description)}</p></header>; }
function BookingRequest({service,onDone}:{service:Service;onDone:()=>void}) {
  const { user } = useAuthStore();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [date,setDate]=useState('');
  const [bookingType,setBookingType]=useState<'scheduled'|'instant'>('scheduled');
  const liveLoc=useLiveLocationStore();
  const initialAddr=user?.saved_location?.address||((liveLoc.status==='saved'||liveLoc.status==='active')?liveLoc.label:'');
  const initialCoords=user?.saved_location?.latitude!=null&&user?.saved_location?.longitude!=null
    ?{latitude:user.saved_location.latitude,longitude:user.saved_location.longitude}
    :((liveLoc.status==='saved'||liveLoc.status==='active')&&liveLoc.coords?{latitude:liveLoc.coords.latitude,longitude:liveLoc.coords.longitude}:{latitude:null,longitude:null});
  const [address,setAddress]=useState(initialAddr);
  const [selectedAddress,setSelectedAddress]=useState('');
  const [savedAddresses,setSavedAddresses]=useState<SavedAddress[]>([]);
  const [coordinates,setCoordinates]=useState<{latitude:number|null;longitude:number|null}>(initialCoords);
  const [busy,setBusy]=useState(false);
  const submitLockRef = useRef(false);
  const [error,setError]=useState('');
  const [fieldErrors,setFieldErrors]=useState<Record<string,string>>({});
  const [locating,setLocating]=useState(false);
  const [locationMessage,setLocationMessage]=useState('');
  useEffect(()=>{
    if(user?.role!=='customer')return;
    api<SavedAddress[]>('/addresses').then(setSavedAddresses).catch((cause:unknown)=>toast.error(cause instanceof Error?cause.message:'Saved addresses are unavailable.'));
  },[user?.id,user?.role]);
  const submit=async(e:React.FormEvent)=>{
    e.preventDefault();
    if(busy || submitLockRef.current) return;
    const nextErrors:Record<string,string>={};
    const addrParsed=addressSchema.safeParse(address);
    if(!addrParsed.success) nextErrors.address=addrParsed.error.issues[0]?.message||'Enter a valid service address.';
    if(bookingType==='scheduled'){
      if(!date) nextErrors.date='Choose a preferred date and time.';
      else{
        const dt=new Date(date);
        if(Number.isNaN(dt.getTime())) nextErrors.date='Enter a valid date and time.';
        else if(dt.getTime()<Date.now()-60_000) nextErrors.date='Choose a future date and time.';
      }
    }
    if(Object.keys(nextErrors).length){
      setFieldErrors(nextErrors);
      setError('');
      return;
    }
    setFieldErrors({});
    const trimmedAddress = address.trim();
    submitLockRef.current = true;
    setBusy(true);
    setError('');
    try{
      const created = await api<Booking>('/bookings',{method:'POST',body:{
        service_id:service.id,
        booking_type:bookingType,
        ...(bookingType==='scheduled'?{scheduled_at:new Date(date).toISOString()}:{}),
        address:trimmedAddress,
        latitude:coordinates.latitude,
        longitude:coordinates.longitude,
      }});
      await queryClient.invalidateQueries({queryKey:['notifications',user?.id]});
      toast.success(tx(bookingType==='instant'?'Your instant service request is on its way.':'Your scheduled service request is on its way.'));
      onDone();
      navigate('/bookings', { state: { bookingId: created.id } });
    }catch(cause){
      if(isUnauthorizedError(cause)){onDone();navigate('/login',{state:{from:`/service/${service.id}`}});toast.info(tx('Please sign in to submit a booking.'));return;}
      const message=cause instanceof Error?cause.message:'Could not submit the booking.';setError(message);toast.error(message);
    }
    finally{submitLockRef.current = false; setBusy(false);}
  };
  const captureLocation=async()=>{
    setError('');
    setLocationMessage('');
    setLocating(true);
    let detectedCoords: { latitude: number; longitude: number } | null = null;
    try{
      detectedCoords = await getCurrentCoordinates({
        unavailable:'GPS location is unavailable in this browser. Please enter your service address manually.',
        denied:'Location permission was denied. Allow access in your browser settings or enter your service address manually.',
        timeout:'Location request timed out. Try again or enter your service address manually.',
        failed:'Could not detect your current GPS location. Please enter your service address manually.',
      });
      setCoordinates(detectedCoords);
    }catch(cause){
      setError(cause instanceof Error?cause.message:'Could not get GPS location. Please enter your service address manually.');
      setLocating(false);
      return;
    }
    try{
      const detectedAddress = await reverseGeocodeAddress(detectedCoords.latitude, detectedCoords.longitude);
      setSelectedAddress('');
      setAddress(detectedAddress);
      const okMsg = tx('Current location added successfully');
      setLocationMessage(okMsg);
      toast.success(okMsg);
    }catch{
      setError(tx('Your GPS location was detected, but the address could not be retrieved. Please enter your service address manually.'));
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
    {bookingType==='scheduled'&&<div><Input label="Preferred date and time" type="datetime-local" required value={date} aria-invalid={Boolean(fieldErrors.date)} onChange={(event)=>{setDate(event.target.value);if(fieldErrors.date)setFieldErrors((f)=>({...f,date:''}));}}/>{fieldErrors.date&&<p role="alert" className="form-error field-inline-error">{tx(fieldErrors.date)}</p>}</div>}
    {savedAddresses.length>0&&<label className="field"><span>{tx('Choose a saved address')}</span><select aria-label={tx('Choose a saved address')} value={selectedAddress} onChange={(event)=>{const selected=savedAddresses.find((item)=>item.id===event.target.value);setSelectedAddress(event.target.value);setLocationMessage('');if(selected){setAddress(selected.address);setCoordinates({latitude:selected.latitude??null,longitude:selected.longitude??null});if(fieldErrors.address)setFieldErrors((f)=>({...f,address:''}));}else{setCoordinates({latitude:null,longitude:null});}}}><option value="">{tx('Enter another address')}</option>{savedAddresses.map((item)=><option value={item.id} key={item.id}>{item.label} · {item.address}</option>)}</select></label>}
    <div><Input label="Service address (required)" required placeholder="Street, area, city" value={address} aria-invalid={Boolean(fieldErrors.address)} onChange={(event)=>{setSelectedAddress('');if(!event.target.value.trim())setLocationMessage('');setAddress(event.target.value);if(fieldErrors.address)setFieldErrors((f)=>({...f,address:''}));}}/>{fieldErrors.address&&<p role="alert" className="form-error field-inline-error">{tx(fieldErrors.address)}</p>}</div>
    <div className="booking-location-tools"><Button kind="secondary" type="button" disabled={locating} onClick={() => void captureLocation()}>{locating?<RefreshCw size={16} className="is-spinning"/>:<MapPin size={16}/>}{tx(locating?'Detecting current location…':'Use current location')}</Button>{locationMessage?<small className="location-confirm-hint" role="status"><Check size={14}/> {locationMessage}</small>:<small>{tx('Tap to auto-fill your current service address, or enter it manually above.')}</small>}</div>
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
  const { user, clearSession } = useAuthStore();
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    let active = true;
    const loadBookings = () => api<Booking[]>('/bookings').then((items) => {
      if (active) {
        setRows(items);
        setLoadError('');
      }
    }).catch((cause: unknown) => {
      if (!active) return;
      if (isUnauthorizedError(cause)) {
        active = false;
        window.clearInterval(refreshTimer);
        clearSession();
        navigate('/login', { replace: true, state: { from: location.pathname } });
        return;
      }
      setLoadError(cause instanceof Error ? cause.message : 'Could not load bookings.');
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
  }, [clearSession, location.pathname, navigate, user?.id, user?.role]);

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
      <button className="booking-card" onClick={() => navigate(`/booking/${booking.id}`)}><span className="booking-icon"><Wrench/></span><span className="booking-main"><b>{booking.service}</b><small>{booking.code} · {booking.booking_type === 'instant' ? `${tx('INSTANT')} · ${tx('NOW')}` : `${tx('SCHEDULED')} · ${formatScheduledDateLabel(booking.scheduled_at || booking.date, i18n.language)} · ${formatScheduledTimeLabel(booking.scheduled_at || booking.date)}`}</small><span><MapPin size={14}/>{booking.address}</span></span><Status value={booking.status}/><strong>{money(booking.amount)}</strong><ChevronRight/></button>
      {user?.role === 'agency' && booking.status === 'pending' && <div className="booking-assign">
        <label>{tx('Assign approved worker')}
          <select aria-label={tx('Assign worker to {{booking}}', { booking: booking.code })} value={assignments[booking.id] || ''} onChange={(event) => setAssignments({ ...assignments, [booking.id]: event.target.value })}>
            <option value="">{tx('Select an online worker for {{service}}', { service: booking.worker_category || booking.service })}</option>{workers.filter((worker) => worker.is_active && worker.worker_profile?.is_available && worker.worker_profile?.verification_status === 'Approved' && (!booking.worker_category || (worker.worker_profile?.categories || [worker.worker_profile?.category || '']).some((category) => category.toLowerCase() === booking.worker_category?.toLowerCase()))).map((worker) => <option value={worker.id} key={worker.id}>{worker.name} · {worker.worker_profile?.category} · {tx('Online')}</option>)}
          </select>
        </label>
        <Button disabled={!assignments[booking.id] || busy === booking.id} onClick={() => void assign(booking)}>{tx(busy === booking.id ? 'Assigning…' : 'Assign')}</Button>
      </div>}
    </article>)}</div> : <EmptyState title="No bookings found" detail={filter === 'all' ? 'Browse the service catalogue to get started.' : `No ${filter} bookings match this filter right now.`} action={filter === 'all' ? <Button onClick={() => navigate('/services')}>Explore services</Button> : <Button onClick={() => setFilter('all')}>Show all bookings</Button>}/>}
  </div>;
}
function BookingDetail() {
  const navigate = useNavigate();
  const location = useLocation();
  const { id = '' } = useParams();
  const queryClient = useQueryClient();
  const { user, clearSession } = useAuthStore();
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
  const [platformFeeInput, setPlatformFeeInput] = useState('');
  const [platformFeeBusy, setPlatformFeeBusy] = useState(false);
  const [cashConfirmOpen, setCashConfirmOpen] = useState(false);
  const [cashReceiveBusy, setCashReceiveBusy] = useState(false);
  const [showInvoicePanel, setShowInvoicePanel] = useState(true);
  const [platformFeeError, setPlatformFeeError] = useState('');
  const [platformFeeSuccess, setPlatformFeeSuccess] = useState('');
  const [messageSignal, setMessageSignal] = useState(0);
  const [chatFocusSignal, setChatFocusSignal] = useState(0);
  const [unreadMessages, setUnreadMessages] = useState(0);
  const [shareOpen, setShareOpen] = useState(false);
  const [shareBusy, setShareBusy] = useState(false);
  const [shareCopied, setShareCopied] = useState(false);
  const [shareLinkData, setShareLinkData] = useState<{
    share_token: string;
    share_path: string;
    deep_link: string;
    booking_code: string;
    expires_at: string;
  } | null>(null);
  const platformFeeSubmitLockRef = useRef(false);
  const statusSubmitLockRef = useRef(false);
  const refreshVersionRef = useRef(0);
  const paymentStatusQuery = useQuery({
    queryKey: ['payment-status', id],
    queryFn: () => api<{
      status: string;
      payment_status: string;
      payment_method?: string | null;
      invoice_status?: string;
    }>(`/payments/${encodeURIComponent(id)}`),
    enabled: paymentStarted && Boolean(id),
    refetchInterval: (query) => ['paid', 'partially_refunded', 'refunded', 'failed'].includes(query.state.data?.payment_status || '') ? false : 2000,
  });

  const refresh = async () => {
    const version = ++refreshVersionRef.current;
    const result = await api<Booking>(`/bookings/${encodeURIComponent(id)}`);
    if (version !== refreshVersionRef.current) return;
    setBooking(result);
    setLiveLocation(result.location ?? null);
    setUnreadMessages(result.unread_message_count ?? 0);
    const hasFinalInvoice =
      result.invoice_status === 'generated'
      || ['paid', 'partially_refunded', 'refunded'].includes(result.payment_status || '');
    if (['completed', 'closed'].includes(result.status) && (hasFinalInvoice || user?.role === 'agency')) {
      try {
        setInvoice(await api<InvoiceDetail>(`/invoices/${encodeURIComponent(id)}`));
      } catch (cause) {
        setInvoice(null);
        if (hasFinalInvoice) {
          setError(cause instanceof Error ? `Could not load the invoice: ${cause.message}` : 'Could not load the invoice.');
        }
      }
    } else {
      setInvoice(null);
    }
  };

  const applyBookingUpdate = (updated: Booking) => {
    refreshVersionRef.current += 1;
    setBooking(updated);
    if (updated.location !== undefined) {
      setLiveLocation(updated.location ?? null);
    }
  };

  useEffect(() => {
    if (!paymentStatusQuery.data) return;
    if (paymentStatusQuery.data.payment_status === 'paid' || paymentStatusQuery.data.invoice_status === 'generated') {
      void refresh().catch(() => undefined);
    }
    if (paymentStatusQuery.data.status !== 'created') setPaymentError('');
    if (paymentStatusQuery.data.payment_method === 'cash') setPaymentMethod('cash');
  }, [paymentStatusQuery.data?.status, paymentStatusQuery.data?.payment_status, paymentStatusQuery.data?.payment_method, paymentStatusQuery.data?.invoice_status]);

  useEffect(() => {
    refresh().catch((cause: unknown) => {
      if (isUnauthorizedError(cause)) {
        clearSession();
        navigate('/login', { replace: true, state: { from: location.pathname } });
        return;
      }
      setError(cause instanceof Error ? cause.message : 'Could not load this booking.');
    });
  }, [clearSession, id, location.pathname, navigate, user?.id]);

  useEffect(() => {
    if (booking?.platform_fee_saved_at && booking.platform_fee_amount != null) {
      setPlatformFeeInput(String(Math.trunc(booking.platform_fee_amount)));
    } else if (invoice?.platform_fee_set_at && invoice.platform_fee_amount != null) {
      setPlatformFeeInput(String(Math.trunc(invoice.platform_fee_amount)));
    } else {
      setPlatformFeeInput('');
    }
  }, [booking?.id, booking?.platform_fee_saved_at, booking?.platform_fee_amount, invoice?.platform_fee_set_at, invoice?.platform_fee_amount]);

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

  const bookingStatusRef = useRef(booking?.status);
  bookingStatusRef.current = booking?.status;
  const bookingPaymentStatusRef = useRef(booking?.payment_status);
  bookingPaymentStatusRef.current = booking?.payment_status;

  useEffect(() => {
    let socket: WebSocket | undefined;
    let retryTimer = 0;
    let stopped = false;
    const token = getAccessToken();
    const connect = () => {
      if (stopped || !token) return;
      const apiUrl = new URL(API_URL, window.location.origin);
      const socketUrl = new URL(`${apiUrl.pathname}/ws/bookings/${encodeURIComponent(id)}/location`, apiUrl);
      socketUrl.protocol = apiUrl.protocol === 'https:' ? 'wss:' : 'ws:';
      socketUrl.searchParams.set('token', token);
      socket = new WebSocket(socketUrl);
      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data) as { type?: string; data?: Booking['location'] };
          if (message.type === 'booking_update') {
            void refresh().catch((cause: unknown) => setError(cause instanceof Error ? cause.message : 'Could not refresh booking status.'));
          } else if (message.type === 'booking_message') {
            setMessageSignal((count) => count + 1);
            void refresh().catch(() => undefined);
          } else if (message.type === 'location') {
            if (message.data === null) {
              setLiveLocation(null);
            } else if (message.data && Number.isFinite(message.data.latitude) && Number.isFinite(message.data.longitude)) {
              setLiveLocation(message.data);
            }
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
    const bookingPollTimer = window.setInterval(() => {
      const currentStatus = bookingStatusRef.current;
      const currentPaymentStatus = bookingPaymentStatusRef.current || '';
      if (stopped || !currentStatus || currentStatus === 'cancelled') return;
      if (['completed', 'closed'].includes(currentStatus) && ['paid', 'partially_refunded', 'refunded'].includes(currentPaymentStatus)) return;
      void refresh().catch(() => undefined);
    }, 5000);
    const pollTimer = window.setInterval(() => {
      const currentStatus = bookingStatusRef.current;
      if (stopped || !currentStatus || !['accepted', 'on_the_way', 'arrived', 'in_progress'].includes(currentStatus)) return;
      api<Booking['location'] & { location?: null }>(`/bookings/${encodeURIComponent(id)}/location`)
        .then((loc) => {
          if (stopped || !loc) return;
          if (loc.location === null) {
            setLiveLocation(null);
            return;
          }
          if (Number.isFinite(loc.latitude) && Number.isFinite(loc.longitude)) {
            setLiveLocation(loc);
          }
        })
        .catch(() => undefined);
    }, 10000);
    return () => {
      stopped = true;
      window.clearTimeout(retryTimer);
      window.clearInterval(bookingPollTimer);
      window.clearInterval(pollTimer);
      socket?.close();
    };
  }, [id]);

  const updateStatus = async (status: string, method = 'PATCH') => {
    if (!booking || busy || statusSubmitLockRef.current) return;
    statusSubmitLockRef.current = true;
    setBusy(true);
    setError('');
    try {
      const updated = await api<Booking>(`/bookings/${booking.id}/${method === 'POST' ? status : 'status'}`, {
        method,
        ...(method === 'PATCH' ? { body: { status } } : {}),
      });
      if (updated && updated.id) {
        applyBookingUpdate(updated);
      } else {
        await refresh();
      }
      void queryClient.invalidateQueries({ queryKey: ['worker-dashboard'] });
      void queryClient.invalidateQueries({ queryKey: ['bookings'] });
      if (status === 'completed' && updated?.status === 'completed' && user?.role === 'worker') {
        navigate(`/booking/${encodeURIComponent(booking.id)}/completed`, { state: { booking: updated } });
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not update this booking.');
    } finally {
      statusSubmitLockRef.current = false;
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

  const getShareUrl = (path: string) => `${window.location.origin}${path}`;
  const getShareMessage = (url: string, code: string) =>
    `${tx('Track my Daily Utility service booking live!')}\n${tx('Booking ID')}: ${code}\n${tx('Track here')}: ${url}`;

  const shareBooking = async () => {
    if (!booking || shareBusy) return;
    setShareBusy(true);
    setShareCopied(false);
    try {
      const created = await api<{
        share_token: string;
        share_path: string;
        deep_link: string;
        booking_code: string;
        expires_at: string;
      }>(`/bookings/${encodeURIComponent(booking.id)}/share-link`, { method: 'POST', body: { regenerate: false } });
      setShareLinkData(created);
      setShareOpen(true);
      const shareUrl = getShareUrl(created.share_path);
      const shareText = getShareMessage(shareUrl, created.booking_code || booking.code);
      if (navigator.share) {
        try {
          await navigator.share({ title: tx('Track my Daily Utility booking'), text: shareText, url: shareUrl });
          toast.success(tx('Booking tracking link shared.'));
        } catch (shareErr) {
          if (!(shareErr instanceof DOMException && shareErr.name === 'AbortError')) {
            // Keep the fallback Share Booking sheet open with Copy Link, WhatsApp, SMS, and Email.
          }
        }
      }
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : tx('Could not generate share link.'));
    } finally {
      setShareBusy(false);
    }
  };

  const copyShareLink = async () => {
    if (!shareLinkData || !booking) return;
    const shareUrl = getShareUrl(shareLinkData.share_path);
    try {
      await navigator.clipboard.writeText(shareUrl);
      setShareCopied(true);
      toast.success(tx('Tracking link copied to clipboard.'));
    } catch {
      toast.error(tx('Could not copy the tracking link. Please copy it manually.'));
    }
  };

  const triggerNativeShare = async () => {
    if (!shareLinkData || !booking || !navigator.share) return;
    const shareUrl = getShareUrl(shareLinkData.share_path);
    const shareText = getShareMessage(shareUrl, shareLinkData.booking_code || booking.code);
    try {
      await navigator.share({ title: tx('Track my Daily Utility booking'), text: shareText, url: shareUrl });
      toast.success(tx('Booking tracking link shared.'));
    } catch (cause) {
      if (!(cause instanceof DOMException && cause.name === 'AbortError')) {
        toast.error(tx('Could not open the device share menu.'));
      }
    }
  };

  const regenerateShareLink = async () => {
    if (!booking || shareBusy) return;
    setShareBusy(true);
    setShareCopied(false);
    try {
      const updated = await api<{
        share_token: string;
        share_path: string;
        deep_link: string;
        booking_code: string;
        expires_at: string;
      }>(`/bookings/${encodeURIComponent(booking.id)}/share-link`, { method: 'POST', body: { regenerate: true } });
      setShareLinkData(updated);
      toast.success(tx('A new share link was generated. Previous links have been revoked.'));
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : tx('Could not regenerate share link.'));
    } finally {
      setShareBusy(false);
    }
  };

  const revokeShareLink = async () => {
    if (!booking || shareBusy) return;
    setShareBusy(true);
    try {
      await api(`/bookings/${encodeURIComponent(booking.id)}/share-link`, { method: 'DELETE' });
      setShareLinkData(null);
      setShareCopied(false);
      setShareOpen(false);
      toast.success(tx('Share link revoked. Recipients can no longer view this booking.'));
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : tx('Could not revoke share link.'));
    } finally {
      setShareBusy(false);
    }
  };

  const selectCashPayment = async () => {
    if (!booking || paymentBusy) return;
    setPaymentBusy(true);
    setPaymentError('');
    setPaymentMethod('cash');
    try {
      await api<{ payment_status: string; payment_method: string; invoice_status: string }>(
        `/payments/${encodeURIComponent(booking.id)}/cash/select`,
        { method: 'POST' },
      );
      await refresh();
      toast.success(tx('Cash payment selected. Please pay the worker in cash.'));
    } catch (cause) {
      setPaymentError(cause instanceof Error ? cause.message : 'Could not select cash payment.');
    } finally {
      setPaymentBusy(false);
    }
  };

  const confirmCashReceived = async () => {
    if (!booking || cashReceiveBusy) return;
    setCashReceiveBusy(true);
    setPaymentError('');
    try {
      await api<{ payment_status: string; payment_method: string; invoice_status: string; invoice_number: string }>(
        `/payments/${encodeURIComponent(booking.id)}/cash/receive`,
        { method: 'POST' },
      );
      setCashConfirmOpen(false);
      await refresh();
      toast.success(tx('Cash payment received and final invoice generated.'));
    } catch (cause) {
      setPaymentError(cause instanceof Error ? cause.message : 'Could not confirm cash receipt.');
    } finally {
      setCashReceiveBusy(false);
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
    if (!booking || paymentBusy) return;
    setPaymentBusy(true);
    setPaymentError('');
    setPaymentMethod('online');
    try {
      const order = await api<{
        key_id: string;
        order_id: string;
        amount: number;
        currency: string;
        invoice_number: string;
        prefill: { name: string; email: string; contact: string };
      }>(`/payments/orders/${encodeURIComponent(booking.id)}`, { method: 'POST' });
      await refresh();
      await loadRazorpayCheckout();
      if (!window.Razorpay) throw new Error('Payment checkout is unavailable. Please retry.');
      const checkout = new window.Razorpay({
        key: order.key_id,
        amount: order.amount,
        currency: order.currency,
        order_id: order.order_id,
        name: 'Daily Utility',
        description: `Booking ${booking.code}`,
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
              setPaymentStarted(true);
              await refresh();
              toast.success(tx('Online payment verified and final invoice generated.'));
            } catch (cause) {
              setPaymentStarted(true);
              setPaymentError(cause instanceof Error ? cause.message : 'Payment verification failed.');
              await refresh().catch(() => undefined);
            }
          })();
        },
        modal: { ondismiss: () => { void refresh().catch(() => undefined); } },
      });
      checkout.on?.('payment.failed', (failure) => {
        void (async () => {
          const reason = failure?.error?.description || 'Online payment failed.';
          await api(`/payments/${encodeURIComponent(booking.id)}/fail`, {
            method: 'POST',
            body: { razorpay_order_id: order.order_id, reason },
          }).catch(() => undefined);
          setPaymentStarted(false);
          setPaymentError(reason);
          await refresh().catch(() => undefined);
        })();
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

  const savePlatformFee = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!booking || platformFeeBusy || platformFeeSubmitLockRef.current) return;

    const raw = platformFeeInput.trim();
    if (!raw) {
      setPlatformFeeError('Enter a valid whole-number platform fee in rupees.');
      return;
    }
    if (!/^\d+$/.test(raw)) {
      setPlatformFeeError('Enter a valid non-negative whole rupee amount (no decimals or symbols).');
      return;
    }
    const feeValue = Number.parseInt(raw, 10);
    if (!Number.isSafeInteger(feeValue) || feeValue < 0 || feeValue > 1_000_000) {
      setPlatformFeeError('Enter a valid non-negative whole rupee amount.');
      return;
    }

    platformFeeSubmitLockRef.current = true;
    setPlatformFeeBusy(true);
    setPlatformFeeError('');
    setPlatformFeeSuccess('');
    try {
      const updated = await api<InvoiceDetail>(`/invoices/${encodeURIComponent(booking.id)}/platform-fee`, {
        method: 'PATCH',
        body: { platform_fee: feeValue },
      });
      const savedFee = Math.trunc(updated.platform_fee_amount ?? feeValue);
      setPlatformFeeInput(String(savedFee));
      setPlatformFeeSuccess(`Platform fee of ₹${savedFee} saved and confirmed.`);
      await refresh();
      toast.success(tx('Platform fee saved and payment options enabled.'));
    } catch (cause) {
      setPlatformFeeError(cause instanceof Error ? cause.message : 'Could not save the platform fee.');
    } finally {
      platformFeeSubmitLockRef.current = false;
      setPlatformFeeBusy(false);
    }
  };

  if (!booking) return <div className="screen-stack"><PageTitle eyebrow="BOOKING DETAILS" title="Booking details" description={error || 'Loading booking…'} />{error && <p role="alert">{error}</p>}</div>;
  const statusAction: Record<string, string> = { accepted: 'on_the_way', on_the_way: 'arrived', arrived: 'in_progress', in_progress: 'completed', completed: 'closed' };
  const nextStatus = statusAction[booking.status];
  const arrivalOtpRequiredBeforeStart = nextStatus === 'in_progress' && booking.booking_otp_verified === false;
  const active = ['accepted', 'on_the_way', 'arrived', 'in_progress'].includes(booking.status);
  const workStarted = booking.events?.find((event) => event.to_status === 'in_progress');
  const workFinished = booking.events?.find((event) => event.to_status === 'completed' || event.to_status === 'closed');
  const workEnd = workFinished ? new Date(workFinished.created_at) : new Date();
  const workMinutes = workStarted ? Math.max(0, Math.floor((workEnd.getTime() - new Date(workStarted.created_at).getTime()) / 60000)) : 0;
  const openBookingChat = () => {
    document.getElementById('booking-chat')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    setChatFocusSignal((count) => count + 1);
  };
  const workerAssigned = Boolean((booking.worker_details || booking.worker || booking.worker_id) && !['pending', 'assigned'].includes(booking.status));
  const contactActionsActive = ['accepted', 'on_the_way', 'arrived', 'in_progress'].includes(booking.status);
  const workerPhone = booking.worker_details?.phone || '';
  const customerPhone = booking.customer_details?.phone || '';
  const scheduleIso = booking.scheduled_at || booking.date;
  const isInstantBooking = booking.booking_type === 'instant';
  const scheduleSummary = isInstantBooking
    ? `${tx('INSTANT')} · ${tx('Service Time')}: ${tx('NOW')}`
    : `${tx('SCHEDULED')} · ${formatScheduledDateLabel(scheduleIso, i18n.language)} · ${formatScheduledTimeLabel(scheduleIso)}`;
  const canCallCustomer = ['pending', 'assigned', 'accepted', 'on_the_way', 'arrived', 'in_progress'].includes(booking.status) && Boolean(customerPhone);
  const canMessageCustomer = !['pending', 'assigned', 'cancelled'].includes(booking.status) && Boolean(booking.customer_details);

  return <div className="screen-stack">
    <button className="back-link" onClick={() => navigate('/bookings')}><ArrowLeft size={17}/> My bookings</button>
    <PageTitle eyebrow={booking.code} title={booking.service} description={`${scheduleSummary} · ${booking.address}`} />
    <Surface className="tracking-card">
      {user?.role === 'worker' ? (
        <div className="ride-worker-card" data-testid="worker-customer-card">
          <div className="tracking-head">
            <span className="avatar large-avatar">{initials(booking.customer_details?.name || booking.customer || 'Customer')}</span>
            <div>
              <div className="ride-worker-title-row">
                <b>{booking.customer_details?.name || booking.customer || tx('Customer')}</b>
                <span className={`booking-type-badge ${isInstantBooking ? 'is-instant' : 'is-scheduled'}`}>
                  {tx(isInstantBooking ? 'INSTANT' : 'SCHEDULED')}
                </span>
              </div>
              {customerPhone && (
                <small className="worker-customer-phone"><Phone size={13} /> {customerPhone}</small>
              )}
              <small>{booking.customer_details?.address || booking.address}</small>
              <small className="worker-schedule-line">
                {isInstantBooking ? (
                  <>{tx('Service Time')}: <strong className="job-now-pill">{tx('NOW')}</strong></>
                ) : (
                  <>{tx('Scheduled Date')}: {formatScheduledDateLabel(scheduleIso, i18n.language)} · {tx('Scheduled Time')}: {formatScheduledTimeLabel(scheduleIso)}</>
                )}
              </small>
            </div>
            <Status value={booking.status} />
          </div>
          {(canCallCustomer || canMessageCustomer) && (
            <div className="ride-worker-actions">
              {canCallCustomer && (
                <a className="button button-secondary ride-action-btn" href={`tel:${customerPhone.replace(/[^\d+]/g, '')}`}>
                  <Phone size={16} /> {tx('Call Customer')}
                </a>
              )}
              {canMessageCustomer && (
                <Button type="button" onClick={openBookingChat}>
                  <MessageSquare size={16} /> {tx('Message Customer')}
                  {unreadMessages > 0 && <span className="chat-unread-pill">{unreadMessages}</span>}
                </Button>
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="ride-worker-card" data-testid="assigned-worker-card">
          {!workerAssigned ? (
            <div className="tracking-head">
              <span className="avatar large-avatar">?</span>
              <div>
                <b>{tx('Finding a Worker')}</b>
                <small>{booking.status === 'cancelled' ? tx('Booking cancelled before assignment.') : tx('Matching a verified professional near your location…')}</small>
              </div>
              <Status value={booking.status} />
            </div>
          ) : (
            <>
              <div className="tracking-head">
                <span className="avatar large-avatar">
                  {booking.worker_details?.avatar_url
                    ? <img src={booking.worker_details.avatar_url} alt={booking.worker_details.name} className="worker-avatar-img" />
                    : initials(booking.worker_details?.name || booking.worker || 'Worker')}
                </span>
                <div>
                  <div className="ride-worker-title-row">
                    <b>{booking.worker_details?.name || booking.worker}</b>
                    {(booking.worker_details?.verified || booking.worker_verification_status === 'Approved') && <Status value="Verified" />}
                  </div>
                  <small>{booking.worker_details?.category || booking.worker_category || booking.category || tx('Daily Utility professional')}</small>
                  <div className="ride-worker-meta">
                    {booking.worker_details?.rating != null && (booking.worker_details?.review_count ?? 0) > 0 && (
                      <span><Star size={13} fill="currentColor" /> {booking.worker_details.rating} ({booking.worker_details.review_count})</span>
                    )}
                    {booking.worker_details?.vehicle_details && (
                      <span>{booking.worker_details.vehicle_details}</span>
                    )}
                    {booking.worker_id && (
                      <NavLink className="worker-profile-inline-link" to={`/workers/${encodeURIComponent(booking.worker_id)}`}>
                        {tx('View Profile')} <ArrowRight size={13} />
                      </NavLink>
                    )}
                  </div>
                </div>
                <Status value={booking.status} />
              </div>
              {contactActionsActive && (
                <div className="ride-worker-actions">
                  {workerPhone ? (
                    <a className="button button-secondary ride-action-btn" href={`tel:${workerPhone.replace(/[^\d+]/g, '')}`}>
                      <Phone size={16} /> {tx('Call Worker')}
                    </a>
                  ) : (
                    <Button type="button" kind="secondary" disabled title={tx('Phone number unavailable')}>
                      <Phone size={16} /> {tx('Phone unavailable')}
                    </Button>
                  )}
                  <Button type="button" onClick={openBookingChat}>
                    <MessageSquare size={16} /> {tx('Message Worker')}
                    {unreadMessages > 0 && <span className="chat-unread-pill">{unreadMessages}</span>}
                  </Button>
                </div>
              )}
              {booking.status === 'cancelled' && (
                <small className="payment-choice-note" role="status">{tx('Booking cancelled. Contact actions are disabled.')}</small>
              )}
              {['completed', 'closed'].includes(booking.status) && (
                <div className="ride-worker-actions">
                  <Button type="button" kind="secondary" onClick={openBookingChat}>
                    <MessageSquare size={16} /> {tx('View Chat History')}
                    {unreadMessages > 0 && <span className="chat-unread-pill">{unreadMessages}</span>}
                  </Button>
                </div>
              )}
            </>
          )}
        </div>
      )}
      {booking.instructions && <div className="booking-customer-notes"><b>{tx('Customer notes')}</b><p>{booking.instructions}</p><small>{tx('Access or safety instructions shared for this booking.')}</small></div>}
      <ol className="booking-timeline">{(booking.events || []).map((event, index) => <li key={`${event.event_type}-${index}`}><b>{titleCase(event.to_status || event.event_type)}</b><small>{new Date(event.created_at).toLocaleString()}</small>{event.note && <small>{event.note}</small>}</li>)}</ol>
      {workStarted && <div className="booking-work-time"><b>{tx('Work time')}</b><p>{tx('Started')}: {new Date(workStarted.created_at).toLocaleString()}</p>{workFinished && <p>{tx('Finished')}: {new Date(workFinished.created_at).toLocaleString()}</p>}<small>{tx('Elapsed')}: {Math.floor(workMinutes / 60)}h {workMinutes % 60}m</small></div>}
      <div className="booking-detail-actions">
        {user?.role === 'customer' && <Button kind="secondary" disabled={shareBusy} onClick={() => void shareBooking()}><Share2 size={16}/>{shareBusy ? tx('Generating link…') : tx('Share Booking')}</Button>}
        {user?.role === 'worker' && booking.status === 'assigned' && <Button disabled={busy} onClick={() => void updateStatus('accept', 'POST')}>Accept job</Button>}
        {user?.role === 'worker' && booking.status === 'accepted' && <Button kind="secondary" disabled={busy} onClick={() => void cancelAcceptedBooking()}>Cancel booking</Button>}
        {user?.role === 'worker' && nextStatus && (
          <Button
            disabled={busy || arrivalOtpRequiredBeforeStart}
            onClick={() => void updateStatus(nextStatus)}
          >
            {nextStatus === 'completed' ? tx('Mark as Complete') : titleCase(nextStatus.replace('_', ' '))}
          </Button>
        )}
        {user?.role === 'worker' && arrivalOtpRequiredBeforeStart && (
          <small role="status">{tx('Verify the customer’s Arrival OTP below before starting the service.')}</small>
        )}
        {user?.role === 'worker' && active && (!booking.worker_id || booking.worker_id === user.id) && (
          <BookingLocationShare
            bookingId={booking.id}
            active={active}
            onSharingChange={setShowLocationMap}
            onLocationUpdated={setLiveLocation}
            onLocationStopped={() => {
              setLiveLocation(null);
              setBooking((current) => (current ? { ...current, location: null } : current));
            }}
          />
        )}
      </div>
    </Surface>
    {active && showLocationMap && <BookingLocationMap bookingId={booking.id} status={booking.status} initialLocation={liveLocation ?? booking.location ?? null} destinationAddress={booking.address} managed={Boolean(getAccessToken())} />}
    <Suspense fallback={null}>
      <BookingEnhancements
        booking={booking}
        user={user}
        onUpdated={refresh}
        onBookingUpdated={applyBookingUpdate}
        section="verification"
      />
    </Suspense>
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
    {['completed', 'closed'].includes(booking.status) && (() => {
      const approvedAddons = (booking.charges || []).filter((c) => c.status === 'approved');
      const addonsTotal = approvedAddons.reduce((sum, c) => sum + c.requested_amount, 0);
      const serviceAmount = booking.service_amount ?? ((booking.base_amount ?? booking.amount) + addonsTotal);
      const feeSaved = booking.platform_fee_saved_at != null && booking.platform_fee_amount != null;
      const feeConfirmed = Boolean(booking.platform_fee_confirmed_at || booking.platform_fee_confirmed);
      const feeAmount = feeSaved ? Math.trunc(booking.platform_fee_amount ?? 0) : null;
      const totalPayable = booking.total_payable ?? (serviceAmount + (feeAmount ?? 0));
      const effectivePaymentStatus = invoice?.payment_status ?? booking.payment_status ?? 'not_initiated';
      const effectivePaymentMethod = invoice?.payment_method ?? booking.payment_method ?? null;
      const effectivePaidAt = invoice?.paid_at ?? booking.payment_confirmed_at ?? null;
      const isPaid = ['paid', 'partially_refunded', 'refunded'].includes(effectivePaymentStatus);
      const invoiceGenerated = Boolean(invoice && isPaid) || booking.invoice_status === 'generated';
      const isAssignedWorker = user?.role === 'worker' && (!booking.worker_id || booking.worker_id === user.id);

      const paymentStatusLabel = effectivePaymentStatus === 'not_initiated'
        ? tx('Not Initiated')
        : effectivePaymentStatus === 'pending' && effectivePaymentMethod === 'cash'
          ? tx('Payment Pending – Awaiting Worker Confirmation')
          : effectivePaymentStatus === 'processing'
            ? tx('Payment Processing')
            : effectivePaymentStatus === 'paid'
              ? tx('Paid')
              : effectivePaymentStatus === 'failed'
                ? tx('Failed')
                : titleCase(effectivePaymentStatus);

      return <Surface className="invoice-summary">
        <h2>{invoiceGenerated && invoice ? `${tx('Invoice')} ${invoice.invoice_number}` : tx('Payment & Billing Summary')}</h2>
        <div className="invoice-breakdown">
          <p><span>{tx('Service amount')}</span><b>{money(serviceAmount)}</b></p>
          {approvedAddons.map((addon, index) => <p key={`${addon.description}-${index}`}><span>{addon.description}</span><b>{money(addon.requested_amount)}</b></p>)}
          <p><span>{tx('Platform fee')}</span><b>{feeAmount != null ? `₹${feeAmount.toLocaleString('en-IN')}` : tx('Pending worker entry')}</b></p>
          <p className="invoice-total"><span>{tx('Total payable')}</span><b>{money(totalPayable)}</b></p>
        </div>
        <p>{tx('Payment status')}: <Status value={effectivePaymentStatus}/> <strong>{paymentStatusLabel}</strong></p>
        {effectivePaymentMethod && <p>{tx('Payment method')}: <b>{effectivePaymentMethod === 'cash' ? tx('Cash') : tx('Online')}</b></p>}
        {effectivePaidAt && <p>{tx('Payment confirmed at')}: <b>{new Date(effectivePaidAt).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</b></p>}

        {user?.role === 'agency' && (
          <p>{tx('Invoice status')}: <b>{invoiceGenerated ? tx('Generated') : tx('Not Generated')}</b></p>
        )}

        {isAssignedWorker && <>
          {!isPaid && (
            <form className="platform-fee-entry" onSubmit={(event) => void savePlatformFee(event)}>
              <h3>{feeSaved ? tx('Update Platform Fee') : tx('Add Platform Fee')}</h3>
              <p className="platform-fee-hint">{tx('Enter the platform fee manually as a whole rupee amount for this completed booking and confirm.')}</p>
              <div className="platform-fee-row">
                <Input
                  label="Platform Fee (₹)"
                  type="text"
                  inputMode="numeric"
                  placeholder="Enter whole rupee amount (e.g. 100)"
                  value={platformFeeInput}
                  onChange={(event) => {
                    setPlatformFeeInput(event.target.value);
                    if (platformFeeError) setPlatformFeeError('');
                  }}
                  error={platformFeeError || undefined}
                  disabled={platformFeeBusy}
                />
                <Button type="submit" disabled={platformFeeBusy}>
                  {platformFeeBusy ? tx('Saving…') : tx('Save and Confirm')}
                </Button>
              </div>
            </form>
          )}
          {platformFeeSuccess && <p role="status" className="platform-fee-confirmed">{platformFeeSuccess}</p>}
          {!platformFeeSuccess && feeSaved && !isPaid && (
            <p className="platform-fee-confirmed" role="status">
              {tx('Platform fee confirmed')} (₹{feeAmount?.toLocaleString('en-IN')})
            </p>
          )}
          {feeSaved && feeConfirmed && !isPaid && <>
            {effectivePaymentMethod === 'cash' && effectivePaymentStatus === 'pending' && (
              <div className="payment-choice">
                <p className="payment-choice-note">{tx('Customer selected Cash. Confirm only after you have physically collected the cash.')}</p>
                <Button disabled={cashReceiveBusy} onClick={() => setCashConfirmOpen(true)}>
                  {cashReceiveBusy ? tx('Confirming…') : tx('Payment Received')}
                </Button>
              </div>
            )}
            {effectivePaymentMethod === 'online' && (
              <p role="status" className="payment-choice-note">{tx('Customer selected Online payment. Payment status updates automatically after gateway verification.')}</p>
            )}
            {!effectivePaymentMethod && (
              <p role="status" className="payment-choice-note">{tx('Waiting for customer to choose Cash or Pay Online.')}</p>
            )}
          </>}
          {isPaid && (
            <p className="platform-fee-confirmed" role="status">
              {tx('Payment Received')} · {effectivePaymentMethod === 'cash' ? tx('Cash') : tx('Online')} ({money(totalPayable)})
            </p>
          )}
        </>}

        {user?.role === 'customer' && <>
          {(!feeSaved || !feeConfirmed) && !isPaid && (
            <p role="status" className="payment-choice-note">
              {tx('Final billing is being prepared. Payment options will appear once the worker confirms the platform fee.')}
            </p>
          )}
          {feeSaved && feeConfirmed && !isPaid && (
            <div className="payment-choice">
              {effectivePaymentMethod === 'cash' && effectivePaymentStatus === 'pending' ? (
                <>
                  <p className="platform-fee-confirmed" role="status">{tx('Payment Pending – Awaiting Worker Confirmation')}</p>
                  <p className="payment-choice-note">{tx('Please pay the worker in cash. Your invoice will be available after the worker confirms receipt.')}</p>
                  <div className="payment-choice-options" role="group" aria-label={tx('Payment options')}>
                    <Button kind="secondary" disabled={paymentBusy} onClick={() => void startPayment()}>
                      <CreditCard size={16}/> {paymentBusy ? tx('Opening secure checkout…') : tx('Pay Online')}
                    </Button>
                  </div>
                </>
              ) : (
                <>
                  {effectivePaymentStatus === 'processing' && <p role="status" className="payment-choice-note">{tx('Payment Processing')}</p>}
                  {effectivePaymentStatus === 'failed' && <p role="alert" className="form-error">{tx('Online payment was not completed. Retry Pay Online or choose Cash.')}</p>}
                  <div className="payment-choice-options" role="group" aria-label={tx('Payment method')}>
                    <Button kind="secondary" disabled={paymentBusy} onClick={() => void selectCashPayment()}>
                      {paymentBusy && paymentMethod === 'cash' ? tx('Confirming…') : tx('Cash')}
                    </Button>
                    <Button disabled={paymentBusy} onClick={() => void startPayment()}>
                      <CreditCard size={16}/> {paymentBusy && paymentMethod === 'online' ? tx('Opening secure checkout…') : tx('Pay Online')}
                    </Button>
                  </div>
                </>
              )}
            </div>
          )}
          {isPaid && invoiceGenerated && invoice && (
            <div className="payment-confirmed-actions">
              <Button kind="secondary" onClick={() => setShowInvoicePanel((prev) => !prev)}>
                {showInvoicePanel ? tx('Hide Invoice') : tx('View Invoice')}
              </Button>
            </div>
          )}
        </>}

        {paymentError && <p role="alert" className="form-error">{paymentError}</p>}
        {paymentStatusQuery.error && <p role="alert" className="form-error">{paymentStatusQuery.error instanceof Error ? paymentStatusQuery.error.message : 'Could not check payment status.'}</p>}

        {isPaid && invoiceGenerated && invoice && showInvoicePanel && (
          <div className="final-invoice-details" data-testid="final-invoice-details">
            <h3>{tx('Final Invoice')} · {invoice.invoice_number}</h3>
            <div className="invoice-breakdown">
              <p><span>{tx('Booking ID')}</span><b>{invoice.booking_id || booking.code}</b></p>
              <p><span>{tx('Customer')}</span><b>{invoice.customer || booking.customer || '-'}{invoice.customer_mobile ? ` (${invoice.customer_mobile})` : ''}</b></p>
              <p><span>{tx('Worker')}</span><b>{invoice.worker || booking.worker || '-'}{invoice.worker_mobile ? ` (${invoice.worker_mobile})` : ''}</b></p>
              <p><span>{tx('Service')}</span><b>{invoice.service || booking.service}</b></p>
              <p><span>{tx('Service amount')}</span><b>{money(invoice.base_amount ?? serviceAmount)}</b></p>
              <p><span>{tx('Platform fee')}</span><b>₹{Math.trunc(invoice.platform_fee_amount ?? 0).toLocaleString('en-IN')}</b></p>
              <p><span>{tx('Payment method')}</span><b>{effectivePaymentMethod === 'cash' ? tx('Cash') : tx('Online')}</b></p>
              <p><span>{tx('Payment status')}</span><b>{tx('Paid')}</b></p>
              {effectivePaidAt && <p><span>{tx('Payment date')}</span><b>{new Date(effectivePaidAt).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</b></p>}
              <p className="invoice-total"><span>{tx('Total payable')}</span><b>{money(invoice.total_amount)}</b></p>
            </div>
            <p>{tx('Refund status')}: {['partially_refunded', 'refunded'].includes(invoice.payment_status) ? <Status value={invoice.payment_status}/> : tx('No refunds recorded')}</p>
            {user?.role === 'agency' && <RefundManager bookingId={booking.id} invoiceTotal={invoice.total_amount} onRefundChange={refresh}/>}
            <Button kind="secondary" onClick={() => void download(`/invoices/${booking.id}/pdf`, `${invoice.invoice_number}.pdf`).catch((cause: unknown) => toast.error(cause instanceof Error ? cause.message : 'Could not download invoice.'))}>{tx('Download invoice PDF')}</Button>
          </div>
        )}

        <BottomSheet open={cashConfirmOpen} onOpenChange={setCashConfirmOpen} title={tx('Confirm Cash Payment Receipt')}>
          <div className="sheet-help">
            <h3>{tx('Confirm payment of')} {money(totalPayable)}?</h3>
            <p>{tx('Only confirm if you have physically received cash from the customer. This will mark the booking as Paid and generate the customer invoice.')}</p>
            <div className="payment-choice-options">
              <Button kind="secondary" disabled={cashReceiveBusy} onClick={() => setCashConfirmOpen(false)}>{tx('Cancel')}</Button>
              <Button disabled={cashReceiveBusy} onClick={() => void confirmCashReceived()}>
                {cashReceiveBusy ? tx('Confirming…') : tx('Confirm Payment Received')}
              </Button>
            </div>
          </div>
        </BottomSheet>
      </Surface>;
    })()}
    <Suspense fallback={null}>
      <BookingEnhancements
        booking={booking}
        user={user}
        onUpdated={refresh}
        onBookingUpdated={applyBookingUpdate}
        messageSignal={messageSignal}
        chatFocusSignal={chatFocusSignal}
        onUnreadCountChange={setUnreadMessages}
        section="bottom"
      />
    </Suspense>
    {shareLinkData && (() => {
      const shareUrl = getShareUrl(shareLinkData.share_path);
      const shareText = getShareMessage(shareUrl, shareLinkData.booking_code || booking.code);
      return (
        <BottomSheet open={shareOpen} onOpenChange={setShareOpen} title={tx('Share Booking')}>
          <div className="share-booking-sheet">
            <p className="share-privacy-copy">
              {tx('Anyone with this secure link can track live booking status and worker location (read-only). OTPs, payment info, and personal phone numbers stay hidden.')}
            </p>
            <div className="share-link-box">
              <input aria-label={tx('Shareable tracking link')} readOnly value={shareUrl} onFocus={(e) => e.currentTarget.select()} />
              <Button type="button" onClick={() => void copyShareLink()}>
                {shareCopied ? <Check size={15} /> : <Copy size={15} />} {tx(shareCopied ? 'Copied' : 'Copy Link')}
              </Button>
            </div>
            <div className="share-channel-grid">
              {typeof navigator !== 'undefined' && typeof navigator.share === 'function' && (
                <Button type="button" kind="secondary" onClick={() => void triggerNativeShare()}>
                  <Share2 size={15} /> {tx('Share via App')}
                </Button>
              )}
              <a className="button button-secondary" href={`https://wa.me/?text=${encodeURIComponent(shareText)}`} target="_blank" rel="noreferrer">
                {tx('WhatsApp')} <ExternalLink size={14} />
              </a>
              <a className="button button-secondary" href={`sms:?&body=${encodeURIComponent(shareText)}`}>
                {tx('SMS')}
              </a>
              <a className="button button-secondary" href={`mailto:?subject=${encodeURIComponent(`Daily Utility Booking ${booking.code}`)}&body=${encodeURIComponent(shareText)}`}>
                {tx('Email')}
              </a>
            </div>
            <div className="share-manage-actions">
              <Button type="button" kind="secondary" disabled={shareBusy} onClick={() => void regenerateShareLink()}>
                <RotateCcw size={15} /> {tx('Regenerate Link')}
              </Button>
              <Button type="button" kind="quiet" disabled={shareBusy} onClick={() => void revokeShareLink()}>
                <Trash2 size={15} /> {tx('Revoke Link')}
              </Button>
            </div>
            <small className="share-expiry-note">
              {tx('Link expires')}: {new Date(shareLinkData.expires_at).toLocaleString()}
            </small>
          </div>
        </BottomSheet>
      );
    })()}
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

type WorkerDashboardPayload = {
  jobs: Booking[];
  is_available: boolean;
  verification_status: string;
  rejection_reason?: string | null;
  earnings_completed: number;
  average_rating: number | null;
  review_count: number;
};

function WorkerAvailabilityControl({ user }: { user?: User | null }) {
  const queryClient = useQueryClient();
  const dashboard = useQuery({
    queryKey: ['worker-dashboard', user?.id],
    queryFn: () => api<WorkerDashboardPayload>('/worker/dashboard'),
    enabled: user?.role === 'worker',
    refetchInterval: 15000,
  });
  const [updating, setUpdating] = useState(false);
  const [availabilityOverride, setAvailabilityOverride] = useState<boolean | null>(null);
  const availabilityLockRef = useRef(false);
  const verificationStatus = dashboard.data?.verification_status || user?.worker_profile?.verification_status || 'Pending';
  const isApproved = verificationStatus === 'Approved';
  const isAvailable = isApproved && (availabilityOverride ?? Boolean(dashboard.data?.is_available));

  const toggleAvailability = async () => {
    if (availabilityLockRef.current || updating || !dashboard.data) return;
    if (!isApproved) {
      toast.error(tx(verificationStatus === 'Rejected' ? 'Your verification was rejected. Resubmit valid documents for Admin approval before going online.' : 'Your documents are under review. You can go online after Admin approval.'));
      return;
    }
    const previous = isAvailable;
    const next = !previous;
    availabilityLockRef.current = true;
    setAvailabilityOverride(next);
    setUpdating(true);
    try {
      const updated = await api<{ is_available: boolean }>('/worker/availability', { method: 'PATCH', body: { is_available: next } });
      queryClient.setQueryData(['worker-dashboard', user?.id], (current: WorkerDashboardPayload | undefined) => (current ? { ...current, is_available: updated.is_available } : current));
      await queryClient.invalidateQueries({ queryKey: ['worker-dashboard', user?.id] });
      toast.success(tx(updated.is_available ? 'Availability is now ON. You will receive matching requests.' : 'Availability is now OFF. Existing accepted bookings remain active.'));
    } catch (cause) {
      setAvailabilityOverride(previous);
      toast.error(cause instanceof Error ? cause.message : 'Could not update your availability.');
    } finally {
      availabilityLockRef.current = false;
      setAvailabilityOverride(null);
      setUpdating(false);
    }
  };

  return (
    <label className={`worker-availability-switch ${isAvailable ? 'is-on' : 'is-off'} ${!isApproved ? 'is-locked' : ''} ${updating ? 'is-updating' : ''}`}>
      <span className="worker-availability-label">{tx('Available')}</span>
      <input
        type="checkbox"
        role="switch"
        aria-label={tx('Available')}
        aria-busy={updating}
        checked={isAvailable}
        disabled={updating || !isApproved}
        onChange={() => void toggleAvailability()}
      />
      <span className="worker-switch-track" aria-hidden="true"><span className="worker-switch-thumb" /></span>
    </label>
  );
}

function WorkerDashboard({user}:{user?:User|null}) {
  const navigate=useNavigate();
  const queryClient=useQueryClient();
  const dashboard=useQuery({
    queryKey:['worker-dashboard',user?.id],
    queryFn:()=>api<WorkerDashboardPayload>('/worker/dashboard'),
    enabled:user?.role==='worker',
    refetchInterval:15000,
  });
  const [busy,setBusy]=useState('');
  const rows=dashboard.data?.jobs||[];
  const verificationStatus=dashboard.data?.verification_status||user?.worker_profile?.verification_status||'Pending';
  const rejectionReason=dashboard.data?.rejection_reason??user?.worker_profile?.rejection_reason??null;
  const isApproved=verificationStatus==='Approved';
  const isAvailable=isApproved&&Boolean(dashboard.data?.is_available);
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
  return <div className="screen-stack worker-dashboard-has-mobile-header">
    <div className="worker-top-bar">
      <WorkerAvailabilityControl user={user} />
    </div>

    {verificationStatus==='Pending'&&<Surface className="worker-verification-banner is-pending">
      <span className="worker-verification-icon"><Clock3 size={18}/></span>
      <div className="worker-verification-copy">
        <b>{tx('Verification Pending')}</b>
        <p>{tx('Your documents are under review. You can go online after Admin approval.')}</p>
      </div>
    </Surface>}

    {verificationStatus==='Rejected'&&<Surface className="worker-verification-banner is-rejected">
      <span className="worker-verification-icon"><AlertTriangle size={18}/></span>
      <div className="worker-verification-copy">
        <b>{tx('Verification Rejected')}</b>
        <p>{rejectionReason||tx('Your verification documents were rejected. Please resubmit updated documents for review.')}</p>
      </div>
      <NavLink className="button button-secondary" to="/profile">{tx('Resubmit documents')}</NavLink>
    </Surface>}

    {dashboard.isPending?<SkeletonList/>:dashboard.error?<p role="alert" className="form-error">{dashboard.error instanceof Error?dashboard.error.message:tx('Could not load worker requests.')}</p>:currentJobs.length?<section aria-label={tx('Current Requests')}><SectionHeader title="Current Requests" action="Refresh" onAction={()=>void queryClient.invalidateQueries({queryKey:['worker-dashboard',user?.id]})}/><div className="jobs-list">{currentJobs.map((job)=>{
      const customerName=job.customer_details?.name||job.customer||'';
      const customerPhone=job.customer_details?.phone||'';
      const isInstant=job.booking_type==='instant';
      const scheduleIso=job.scheduled_at||job.date;
      return <article className={`job-card ${isInstant?'is-instant-job':'is-scheduled-job'}`} key={job.id}>
        <div className="job-top">
          <Status value={job.status}/>
          <div className="job-top-right">
            <span className="job-code">{job.code}</span>
            <span className={`booking-type-badge ${isInstant?'is-instant':'is-scheduled'}`}>{tx(isInstant?'INSTANT':'SCHEDULED')}</span>
          </div>
        </div>
        <h2>{job.service}</h2>
        <div className="job-customer-panel">
          {customerName&&<p className="job-customer"><UserRound size={15}/><span>{customerName}</span></p>}
          <p className="job-customer-phone"><Phone size={15}/><span>{customerPhone||tx('Phone unavailable')}</span></p>
        </div>
        <p className="job-address"><MapPin size={15}/><span>{job.address}</span></p>
        {isInstant?(
          <div className="job-meta is-instant">
            <span className="job-now-label"><Clock3 size={15}/>{tx('Service Time')}: <strong className="job-now-pill">{tx('NOW')}</strong></span>
          </div>
        ):(
          <div className="job-meta is-scheduled">
            <span><CalendarDays size={15}/>{tx('Scheduled Date')}: <b>{formatScheduledDateLabel(scheduleIso,i18n.language)}</b></span>
            <span><Clock3 size={15}/>{tx('Scheduled Time')}: <b>{formatScheduledTimeLabel(scheduleIso)}</b></span>
          </div>
        )}
        <div className="job-bottom"><b>{job.amount===0?tx('Free'):money(job.amount)}</b>
          {customerPhone&&!['completed','closed','cancelled'].includes(job.status)&&<a className="button button-secondary job-call-btn" href={`tel:${customerPhone.replace(/[^\d+]/g,'')}`}><Phone size={15}/> {tx('Call Customer')}</a>}
          {(job.status==='pending'||job.status==='assigned')&&<><Button disabled={busy===job.id} onClick={()=>void accept(job)}>{tx('Accept request')} <ArrowRight size={15}/></Button><button className="decline-link" disabled={busy===job.id} onClick={()=>void decline(job)}>{tx('Decline')}</button></>}
          {job.status==='accepted'&&<><Button kind="secondary" disabled={busy===job.id} onClick={()=>void cancel(job)}>{tx('Cancel booking')}</Button><Button onClick={()=>navigate(`/booking/${job.id}`)}>{tx('View job')}</Button></>}
          {!['pending','assigned','accepted'].includes(job.status)&&<Button kind="secondary" onClick={()=>navigate(`/booking/${job.id}`)}>{tx('View job')}</Button>}
        </div>
      </article>;
    })}</div></section>:<section aria-label={tx('Current Requests')}><SectionHeader title="Current Requests" action="Refresh" onAction={()=>void queryClient.invalidateQueries({queryKey:['worker-dashboard',user?.id]})}/><EmptyState title="No current requests" detail={isAvailable?(isApproved?'New requests matching your service categories will appear here.':'Your profile is pending verification. Matching requests will appear after approval.'):'Switch Available ON to receive matching service requests.'}/></section>}
  </div>;
}

function WorkerPaymentsPage({ user }: { user?: User | null }) {
  const dashboard = useQuery({
    queryKey: ['worker-dashboard', user?.id],
    queryFn: () => api<WorkerDashboardPayload>('/worker/dashboard'),
    enabled: user?.role === 'worker',
    refetchInterval: 15000,
  });
  if (user && user.role !== 'worker') {
    return <Navigate to="/" replace />;
  }
  const rows = dashboard.data?.jobs || [];
  return (
    <div className="screen-stack">
      <PageTitle
        eyebrow="EARNINGS & PAYOUTS"
        title={tx('Payments')}
        description={tx('Track your verified earnings, platform commission, and payout history.')}
      />
      <Suspense fallback={<SkeletonList />}>
        <WorkerExtrasPanel jobs={rows} />
      </Suspense>
    </div>
  );
}

function AgencyDashboard() {
  const [stats,setStats]=useState<{workers_total:number;workers_pending:number;bookings_total:number;bookings_pending:number;completed_total:number;revenue_paid:number}|null>(null);
  const [error,setError]=useState('');
  useEffect(()=>{api<{workers_total:number;workers_pending:number;bookings_total:number;bookings_pending:number;completed_total:number;revenue_paid:number}>('/agency/dashboard').then(setStats).catch((cause:unknown)=>setError(cause instanceof Error?cause.message:'Could not load agency data.'));},[]);
  if(error)return <div className="screen-stack"><PageTitle eyebrow="YOUR SERVICE NETWORK" title="Dashboard unavailable" description={error}/></div>;
  if(!stats)return <div className="screen-stack"><PageTitle eyebrow="YOUR SERVICE NETWORK" title="Loading your network…" description="Retrieving current database totals."/><SkeletonList/></div>;
  return <div className="screen-stack"><PageTitle eyebrow="YOUR SERVICE NETWORK" title="Your service network" description="A clear view of bookings, professionals, and the work happening across your network."/><div className="worker-stats agency-stats"><StatCard icon={<Users/>} label="Professionals" value={stats.workers_total}/><StatCard icon={<Clock3/>} label="Awaiting review" value={stats.workers_pending}/><StatCard icon={<CalendarDays/>} label="Bookings" value={stats.bookings_total}/><StatCard icon={<Check/>} label="Completed jobs" value={stats.completed_total}/></div><div className="two-column"><Surface><span className="eyebrow">NEEDS YOUR ATTENTION</span><h2>{stats.workers_pending} worker profiles to review</h2><p>Check experience and submitted documents before approving professionals for new assignments.</p><NavLink className="button button-primary" to="/workers">Review applications <ArrowRight size={16}/></NavLink></Surface><Surface><span className="eyebrow">PAID REVENUE</span><h2>{money(stats.revenue_paid)}</h2><p>{stats.bookings_pending} bookings are waiting to be assigned to an available professional.</p><NavLink className="text-action" to="/analytics">View network analytics <ArrowRight size={15}/></NavLink></Surface></div></div>;
}
type AgencyWorker = User & {
  is_active: boolean;
  created_at?: string;
  worker_profile?: User['worker_profile'] & {
    experience_years?: number;
    skills?: string;
    rejection_reason?: string | null;
    id_document_type?: string | null;
    id_document_number?: string | null;
    reviewed_at?: string | null;
    profile_photo_url?: string | null;
    is_available?: boolean;
  };
  documents?: { id: string; filename: string; content_type?: string; doc_kind?: string; document_type?: string | null; created_at?: string }[];
};
function WorkerApproval() {
  const [workers, setWorkers] = useState<AgencyWorker[]>([]);
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'Pending' | 'Approved' | 'Rejected'>('all');
  const [busy, setBusy] = useState('');
  const [loaded, setLoaded] = useState(false);
  const [rejectingWorkerId, setRejectingWorkerId] = useState('');
  const [rejectionReason, setRejectionReason] = useState('');
  const [previewDoc, setPreviewDoc] = useState<{ workerName: string; filename: string; contentType: string; url: string } | null>(null);

  useEffect(() => {
    api<AgencyWorker[]>('/agency/workers')
      .then(setWorkers)
      .catch((cause: unknown) => toast.error(cause instanceof Error ? cause.message : 'Could not load worker applications.'))
      .finally(() => setLoaded(true));
  }, []);

  useEffect(() => () => {
    if (previewDoc?.url) URL.revokeObjectURL(previewDoc.url);
  }, [previewDoc]);

  const visible = workers.filter((worker) => {
    const status = worker.worker_profile?.verification_status || 'Pending';
    if (statusFilter !== 'all' && status !== statusFilter) return false;
    const haystack = `${worker.name} ${worker.mobile || ''} ${worker.email || ''} ${worker.worker_profile?.category || ''} ${worker.worker_profile?.location || ''}`.toLowerCase();
    return haystack.includes(query.toLowerCase());
  });

  const decide = async (worker: AgencyWorker, decision: 'approved' | 'rejected', reasonText = '') => {
    const cleanReason = reasonText.trim();
    if (decision === 'rejected' && !cleanReason) {
      toast.error(tx('Please enter a rejection reason.'));
      return;
    }
    setBusy(worker.id);
    try {
      const updated = await api<{ verification_status: string; rejection_reason?: string | null; is_available?: boolean; reviewed_at?: string | null }>(
        `/agency/workers/${worker.id}/verification`,
        { method: 'PATCH', body: { decision, reason: decision === 'rejected' ? cleanReason : '' } },
      );
      setWorkers((rows) =>
        rows.map((row) =>
          row.id === worker.id
            ? {
                ...row,
                worker_profile: {
                  ...row.worker_profile,
                  verification_status: updated.verification_status,
                  rejection_reason: updated.rejection_reason ?? null,
                  is_available: updated.is_available ?? (decision === 'approved' ? row.worker_profile?.is_available : false),
                  reviewed_at: updated.reviewed_at ?? row.worker_profile?.reviewed_at,
                },
              }
            : row,
        ),
      );
      setRejectingWorkerId('');
      setRejectionReason('');
      toast.success(`${worker.name} ${decision}.`);
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not update this application.');
    } finally {
      setBusy('');
    }
  };

  const viewDocument = async (worker: AgencyWorker, doc: { id: string; filename: string; content_type?: string }) => {
    const token = getAccessToken();
    try {
      const response = await fetch(`${API_URL}/agency/workers/${worker.id}/documents/${doc.id}`, {
        credentials: 'include',
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!response.ok) throw new Error(`Could not load document (${response.status})`);
      const blob = await response.blob();
      if (previewDoc?.url) URL.revokeObjectURL(previewDoc.url);
      const url = URL.createObjectURL(blob);
      setPreviewDoc({
        workerName: worker.name,
        filename: doc.filename,
        contentType: doc.content_type || blob.type || 'application/octet-stream',
        url,
      });
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not open document preview.');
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
    <PageTitle eyebrow="WORKER VERIFICATION" title="Worker approval" description="Review worker registration details and identity documents before allowing them to go online."/>
    <div className="worker-approval-toolbar">
      <label className="search-wrap catalog-search"><Search/><input aria-label="Search workers" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search name, mobile, email, category or location"/></label>
      <div className="approval-filter-tabs" role="tablist" aria-label="Verification status filter">
        {(['all', 'Pending', 'Approved', 'Rejected'] as const).map((status) => (
          <button key={status} type="button" role="tab" aria-selected={statusFilter === status} className={statusFilter === status ? 'active' : ''} onClick={() => setStatusFilter(status)}>
            {status === 'all' ? tx('All') : tx(status)}
          </button>
        ))}
      </div>
    </div>
    {!loaded ? <SkeletonList/> : visible.length ? <div className="worker-review-list">{visible.map((worker) => {
      const vStatus = worker.worker_profile?.verification_status || 'Pending';
      const isRejecting = rejectingWorkerId === worker.id;
      return <Surface className="worker-review worker-review-detailed" key={worker.id}>
        <div className="worker-review-head">
          {worker.worker_profile?.profile_photo_url ? (
            <img className="avatar worker-avatar-photo" src={`${API_URL.replace(/\/api$/, '')}${worker.worker_profile.profile_photo_url}`} alt={worker.name}/>
          ) : (
            <span className="avatar">{initials(worker.name)}</span>
          )}
          <div className="worker-review-identity">
            <b>{worker.name}</b>
            <small>{worker.worker_profile?.category} · {worker.worker_profile?.experience_years || 0} {tx('years’ experience')}</small>
            <div className="worker-review-meta">
              {worker.mobile && <span><Phone size={13}/> {worker.mobile}</span>}
              {worker.email && <span>{worker.email}</span>}
              {worker.created_at && <span><CalendarDays size={13}/> {tx('Registered')}: {new Date(worker.created_at).toLocaleDateString()}</span>}
              <span><MapPin size={13}/> {worker.worker_profile?.location || tx('Location not added')}</span>
            </div>
            {(worker.worker_profile?.id_document_type || worker.worker_profile?.id_document_number) && (
              <div className="worker-review-id-meta">
                <ShieldCheck size={14}/>
                <span>{worker.worker_profile?.id_document_type || tx('ID Document')}: <b>{worker.worker_profile?.id_document_number || '—'}</b></span>
              </div>
            )}
          </div>
          <div className="worker-review-badges">
            <Status value={vStatus}/>
            <small className="worker-online-pill">{worker.worker_profile?.is_available ? tx('Online') : tx('Offline')}</small>
          </div>
        </div>

        {vStatus === 'Rejected' && worker.worker_profile?.rejection_reason && (
          <p className="worker-rejection-note"><b>{tx('Rejection reason')}:</b> {worker.worker_profile.rejection_reason}</p>
        )}

        {worker.documents?.length ? <div className="worker-documents">
          {worker.documents.map((document) => (
            <div className="worker-doc-item" key={document.id}>
              <span><FileText size={14}/> <b>{document.filename}</b> {document.document_type && <small>({document.document_type})</small>}</span>
              <div className="worker-doc-actions">
                <Button kind="secondary" onClick={() => void viewDocument(worker, document)}><Eye size={14}/> {tx('View Documents')}</Button>
                <Button kind="secondary" onClick={() => void download(`/agency/workers/${worker.id}/documents/${document.id}`, document.filename).catch((cause: unknown) => toast.error(cause instanceof Error ? cause.message : 'Could not download document.'))}>{tx('Download')}</Button>
                <Button kind="secondary" disabled={busy === worker.id} onClick={() => void removeDocument(worker, document.id)}>{tx('Delete')}</Button>
              </div>
            </div>
          ))}
        </div> : <small>{tx('No identity document submitted.')}</small>}

        {isRejecting ? (
          <div className="reject-reason-box">
            <Input label={tx('Rejection reason (required)')} required value={rejectionReason} onChange={(e) => setRejectionReason(e.target.value)} placeholder={tx('e.g., Document image is blurry or ID number does not match')}/>
            <div className="review-actions">
              <Button disabled={busy === worker.id || !rejectionReason.trim()} onClick={() => void decide(worker, 'rejected', rejectionReason)}>{tx('Confirm Reject')}</Button>
              <Button kind="secondary" disabled={busy === worker.id} onClick={() => { setRejectingWorkerId(''); setRejectionReason(''); }}>{tx('Cancel')}</Button>
            </div>
          </div>
        ) : (
          <div className="review-actions">
            {vStatus !== 'Approved' && (
              <Button disabled={busy === worker.id || !worker.documents?.length} onClick={() => void decide(worker, 'approved')}>{tx('Approve')}</Button>
            )}
            {vStatus !== 'Rejected' && (
              <Button kind="secondary" disabled={busy === worker.id} onClick={() => { setRejectingWorkerId(worker.id); setRejectionReason(''); }}>{tx('Reject')}</Button>
            )}
          </div>
        )}
      </Surface>;
    })}</div> : <EmptyState title="No applications found" detail="Try another name, mobile, email, or status filter."/>}

    {previewDoc && (
      <div className="document-preview-backdrop" role="dialog" aria-modal="true" aria-label={previewDoc.filename}>
        <Surface className="document-preview-modal">
          <div className="document-preview-head">
            <div>
              <b>{previewDoc.workerName}</b>
              <small>{previewDoc.filename}</small>
            </div>
            <IconButton label="Close document preview" onClick={() => { URL.revokeObjectURL(previewDoc.url); setPreviewDoc(null); }}><X size={18}/></IconButton>
          </div>
          <div className="document-preview-body">
            {previewDoc.contentType.includes('pdf') ? (
              <iframe title={previewDoc.filename} src={previewDoc.url} className="document-preview-frame"/>
            ) : (
              <img src={previewDoc.url} alt={previewDoc.filename} className="document-preview-image"/>
            )}
          </div>
        </Surface>
      </div>
    )}
  </div>;
}
function AgencyAnalytics() {
  const [stats,setStats]=useState<{bookings_total:number;completed_total:number;active_workers:number;average_rating?:number|null;paid_revenue:number;bookings_by_day:Array<{day:string;bookings:number}>;customers_total?:number;workers_total?:number;agencies_total?:number;pending_total?:number;cancelled_total?:number;daily_revenue?:number;monthly_revenue?:number;yearly_revenue?:number;platform_commission?:number;commission_rate?:number;refunds_total_inr?:number;refunds_count?:number;location_demand?:Array<{location:string;bookings:number}>}|null>(null);
  const [error,setError]=useState('');
  useEffect(()=>{api<NonNullable<typeof stats>>('/agency/analytics').then(setStats).catch((cause:unknown)=>setError(cause instanceof Error?cause.message:'Could not load analytics.'));},[]);
  if(error)return <div className="screen-stack"><PageTitle eyebrow="NETWORK PERFORMANCE" title="Analytics unavailable" description={error}/></div>;
  if(!stats)return <div className="screen-stack"><PageTitle eyebrow="NETWORK PERFORMANCE" title="Loading analytics…" description="Retrieving current booking and payment totals."/><SkeletonList/></div>;
  const maxBookings=Math.max(1,...stats.bookings_by_day.map((item)=>item.bookings));
  return <div className="screen-stack"><PageTitle eyebrow="NETWORK PERFORMANCE" title="Analytics" description="A simple overview of service demand and completed work across your network."/><div className="worker-stats agency-stats"><StatCard icon={<CalendarDays/>} label="Total bookings" value={stats.bookings_total}/><StatCard icon={<Check/>} label="Completed" value={stats.completed_total}/><StatCard icon={<Users/>} label="Active workers" value={stats.active_workers}/><StatCard icon={<Star/>} label="Average rating" value={stats.average_rating||0} decimals/></div><Surface className="revenue-panel"><span className="eyebrow">REVENUE RECEIVED</span><h2>{money(stats.paid_revenue)}</h2><p>Revenue from payments confirmed by customers or the payment provider.</p><div className="revenue-bars" aria-label="Daily bookings for the last seven days">{stats.bookings_by_day.map((item)=><span key={item.day} style={{height:`${Math.max(3,item.bookings/maxBookings*100)}%`}} title={`${item.day}: ${item.bookings} bookings`}/>)}</div><small>Last seven days · actual bookings</small></Surface><Suspense fallback={null}><AgencyAdminExtras analytics={stats} /></Suspense></div>;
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
        <span><b>{tx(item.title)}</b><small>{item.message} · {new Date(item.created_at).toLocaleString()}</small>{item.booking_id && <button className="text-action" onClick={() => navigate(`/booking/${encodeURIComponent(item.booking_id!)}`)}>{tx('View booking')}</button>}</span>
        {!item.read && <Button kind="quiet" disabled={busy !== ''} onClick={() => void markRead(item)}>{busy === item.id ? tx('Updating…') : tx('Mark read')}</Button>}
        <i className={!item.read ? 'unread' : ''}/>
      </Surface>)}
    </>}
  </div>;
}
function Profile({user,onLogout}:{user?:User|null;onLogout:()=>void}) {
  const {theme}=useThemeStore();
  const {i18n: activeI18n}=useTranslation();
  const activeLanguage=normalizeLanguage(activeI18n.resolvedLanguage||activeI18n.language);
  const activeLanguageLabel=SUPPORTED_LANGUAGES.find((item)=>item.code===activeLanguage)?.label||'English';
  const navigate=useNavigate();
  return <div className="screen-stack">
    <PageTitle eyebrow="YOUR ACCOUNT" title={tx('My profile')} description={tx('Your details, preferences and account security.')}/>
    <ProfileEditor user={user}/>
    {user?.role==='worker'&&<div className="worker-public-profile-cta"><NavLink className="button button-secondary" to={`/workers/${encodeURIComponent(user.id)}`}>{tx('View Public Profile')} <ArrowRight size={15}/></NavLink></div>}
    {user?.role==='customer'&&<ProfileAddresses/>}
    {user?.role==='worker'&&<WorkerDocuments verificationStatus={user.worker_profile?.verification_status} rejectionReason={user.worker_profile?.rejection_reason} defaultDocType={user.worker_profile?.id_document_type} defaultDocNumber={user.worker_profile?.id_document_number}/>}
    <div className="settings-list">
      <button onClick={()=>navigate('/settings')}><span><Settings/>{tx('Preferences')}</span><small>{tx('Theme')}: {tx(titleCase(theme))} · {tx('Language')}: {tx(activeLanguageLabel)}</small><ChevronRight/></button>
      <button onClick={()=>navigate('/settings')}><span><ShieldCheck/>{tx('Privacy & security')}</span><small>{tx('Mobile OTP and account access')}</small><ChevronRight/></button>
      <button onClick={()=>navigate('/notifications')}><span><Bell/>{tx('Notifications')}</span><small>{tx('Booking and payment updates')}</small><ChevronRight/></button>
      <button onClick={onLogout}><span><LogOut/>{tx('Sign out')}</span><small>{tx('End this session securely')}</small><ChevronRight/></button>
    </div>
  </div>;
}
function SettingsScreen({onLogout}:{onLogout:()=>void}) {
  const {theme,setTheme}=useThemeStore();
  const {i18n: activeI18n}=useTranslation();
  const activeLanguage=normalizeLanguage(activeI18n.resolvedLanguage||activeI18n.language);
  const [updates,setUpdates]=useState(()=>localStorage.getItem('worker-connect.updates')!=='false');
  const changeLanguage=async(language:AppLanguage)=>{
    const next=await setAppLanguage(language);
    toast.success(tx('Language changed to {{language}}.',{language:tx(({en:'English',ta:'Tamil',hi:'Hindi'})[next])}));
  };
  return <div className="screen-stack">
    <PageTitle eyebrow="MAKE IT YOURS" title={tx('Settings')} description={tx('Set up Daily Utility to feel right for you.')}/>
    <Surface className="settings-panel"><div><span><Moon/>{tx('Appearance')}</span><small>{tx('Choose light, dark or follow your device.')}</small></div><div className="segmented">{(['light','dark','system'] as const).map((item)=><button className={theme===item?'selected':''} key={item} onClick={()=>setTheme(item)}>{tx(titleCase(item))}</button>)}</div></Surface>
    <Surface className="settings-panel"><div><span><Activity/>{tx('Language')}</span><small>{tx('English, Tamil and Hindi')}</small></div><div className="segmented">{(['en','ta','hi'] as const).map((language)=><button className={activeLanguage===language?'selected':''} aria-pressed={activeLanguage===language} key={language} onClick={()=>void changeLanguage(language)}>{tx(({en:'English',ta:'Tamil',hi:'Hindi'})[language])}</button>)}</div></Surface>
    <Surface className="settings-panel"><div><span><Bell/>{tx('Service updates')}</span><small>{tx('Booking status and payment notifications')}</small></div><Toggle checked={updates} onChange={(checked)=>{setUpdates(checked);localStorage.setItem('worker-connect.updates',String(checked));toast.success(tx(`Service updates ${checked?'on':'off'}.`));}}/></Surface>
    <Surface className="settings-panel"><div><span><Headphones/>{tx('Help & support')}</span><small>{tx('Get help with a booking or your account')}</small></div><IconButton label={tx('Open help centre')} onClick={()=>toast.info(tx('Use the Help button to start a support conversation.'))}><ChevronRight/></IconButton></Surface>
    <Button kind="secondary" onClick={onLogout}><LogOut/>{tx('Sign out')}</Button>
  </div>;
}
function Toggle({checked,onChange}:{checked:boolean;onChange:(v:boolean)=>void}) { return <button role="switch" aria-checked={checked} className={`toggle ${checked?'on':''}`} onClick={()=>onChange(!checked)}><span/></button>; }
type ChatAction = { label: string; path: string };
type AssistantPendingAction = {
  action_id: string;
  tool_name: string;
  summary: string;
  arguments?: Record<string, unknown>;
};
type AssistantUiCard = {
  type: 'services' | 'booking' | 'confirmation' | 'bookings_list' | 'info';
  title: string;
  subtitle?: string;
  items?: Array<Record<string, unknown>>;
  actions?: string[];
};
type AssistantBubble = {
  from: 'you' | 'assistant';
  text: string;
  quickReplies?: string[];
  actions?: ChatAction[];
  uiCard?: AssistantUiCard;
  pendingAction?: AssistantPendingAction;
  threadId?: string;
};

const QUICK_HELP_OPTIONS = [
  'Find a Service',
  'Service Categories',
  'Pricing Information',
  'How to Book',
  'Track My Booking',
  'Payment & Invoice',
  'Contact Support',
];

const AGENT_CUSTOMER_QUICK_OPTIONS = [
  'Create a booking for me',
  'My Bookings',
  'Find a Service',
  'Pricing Information',
  'Track My Booking',
  'Payment & Invoice',
];

const AGENT_WORKER_QUICK_OPTIONS = [
  'Show my available jobs',
  'Show my schedule',
  'Show my earnings',
  'Go online',
];

const AGENT_AGENCY_QUICK_OPTIONS = [
  'Show pending bookings',
  'Show pending workers',
  'Show analytics summary',
];

const MUTATING_AGENT_TOOLS = new Set([
  'create_booking',
  'update_booking',
  'reschedule_booking',
  'cancel_booking',
  'accept_job',
  'reject_job',
  'update_job_status',
  'complete_job',
  'request_additional_charge',
  'decide_additional_charge',
  'toggle_worker_availability',
]);

type SavedChatSession = {
  id: string;
  conversation_id: string;
  thread_id: string;
  booking_id?: string | null;
  booking_code?: string | null;
  booking_status?: string | null;
  service_name?: string | null;
  status: string;
  message_count: number;
  last_message_preview?: string;
  updated_at?: string | null;
  closed_at?: string | null;
};

function Assistant({ user, onNavigate, onClose }: { user: User; onNavigate: () => void; onClose: () => void }) {
  useTranslation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const dialogRef = useRef<HTMLElement>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const storageThreadKey = `worker-connect.assistant-thread:${user.id}`;

  const buildWelcomeBubble = (): AssistantBubble => {
    const chips = user.role === 'worker'
      ? AGENT_WORKER_QUICK_OPTIONS
      : user.role === 'agency'
        ? AGENT_AGENCY_QUICK_OPTIONS
        : AGENT_CUSTOMER_QUICK_OPTIONS;
    return {
      from: 'assistant',
      text: `${tx('Hello! Welcome to Daily Utility. 👋')}\n${tx("I'm your service assistant. How can I help you today?")}`,
      quickReplies: chips.map((item) => tx(item)),
    };
  };

  const [messages, setMessages] = useState<AssistantBubble[]>(() => [buildWelcomeBubble()]);
  const [input, setInput] = useState('');
  const [voiceMode, setVoiceMode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState('');
  const [sessions, setSessions] = useState<SavedChatSession[]>([]);
  const [activeBookingMeta, setActiveBookingMeta] = useState<{ booking_id?: string | null; booking_code?: string | null; service_name?: string | null; status?: string } | null>(null);
  const [threadId, setThreadId] = useState<string | null>(() => {
    if (typeof localStorage === 'undefined') return null;
    return localStorage.getItem(storageThreadKey);
  });

  const persistThreadId = (nextThreadId: string | null) => {
    setThreadId(nextThreadId);
    if (typeof localStorage === 'undefined') return;
    if (nextThreadId) localStorage.setItem(storageThreadKey, nextThreadId);
    else localStorage.removeItem(storageThreadKey);
  };

  const loadHistory = async () => {
    setHistoryLoading(true);
    setHistoryError('');
    try {
      const res = await api<{ sessions?: SavedChatSession[] }>('/agent/sessions?limit=50');
      setSessions(res.sessions || []);
    } catch (cause) {
      setHistoryError(cause instanceof Error ? cause.message : tx('Could not load conversation history.'));
    } finally {
      setHistoryLoading(false);
    }
  };

  const loadSessionMessages = async (targetThreadId: string) => {
    setBusy(true);
    try {
      const res = await api<{
        thread_id?: string;
        status?: string;
        booking_id?: string | null;
        booking_code?: string | null;
        service_name?: string | null;
        messages?: Array<{ role?: string; content?: string }>;
        pending_action?: AssistantPendingAction | null;
      }>(`/agent/sessions/${encodeURIComponent(targetThreadId)}/messages`);
      persistThreadId(res.thread_id || targetThreadId);
      setActiveBookingMeta({
        booking_id: res.booking_id,
        booking_code: res.booking_code,
        service_name: res.service_name,
        status: res.status || 'active',
      });
      const restored = (res.messages || [])
        .filter((m) => (m.role === 'user' || m.role === 'assistant') && (m.content || '').trim())
        .map((m, idx, arr): AssistantBubble => ({
          from: m.role === 'user' ? 'you' : 'assistant',
          text: String(m.content || '').trim(),
          ...(idx === arr.length - 1 && m.role === 'assistant' && res.pending_action
            ? { pendingAction: res.pending_action, threadId: res.thread_id || targetThreadId }
            : {}),
        }));
      setMessages(restored.length > 0 ? [buildWelcomeBubble(), ...restored] : [buildWelcomeBubble()]);
      setHistoryOpen(false);
    } catch {
      persistThreadId(null);
      setActiveBookingMeta(null);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    void loadHistory();
    if (threadId) {
      void loadSessionMessages(threadId);
    }
    // Rehydrate saved thread and history once when assistant opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const previousFocus = document.activeElement as HTMLElement | null;
    dialogRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
          window.speechSynthesis.cancel();
        }
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
        window.speechSynthesis.cancel();
      }
      previousFocus?.focus?.();
    };
  }, [onClose]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages, busy, voiceMode]);

  const openPath = (path: string) => {
    navigate(path);
    onNavigate();
  };

  const invalidateAffectedQueries = (toolsUsed?: string[]) => {
    if (!toolsUsed?.some((tool) => MUTATING_AGENT_TOOLS.has(tool))) return;
    void queryClient.invalidateQueries({ queryKey: ['bookings'] });
    void queryClient.invalidateQueries({ queryKey: ['worker-jobs'] });
    void queryClient.invalidateQueries({ queryKey: ['notifications'] });
    void queryClient.invalidateQueries({ queryKey: ['wallet'] });
  };

  const liveLocationHint = (): string | undefined => {
    const loc = useLiveLocationStore.getState();
    if (loc.status !== 'active' || !loc.label || loc.label.startsWith('Detecting')) return undefined;
    return (loc.detail ? `${loc.label}, ${loc.detail}` : loc.label).slice(0, 240);
  };

  const handleResetChat = () => {
    if (busy) return;
    persistThreadId(null);
    setActiveBookingMeta(null);
    setMessages([buildWelcomeBubble()]);
    setInput('');
    setHistoryOpen(false);
  };

  const send = async (prompt = input): Promise<VoiceTurnResult> => {
    const text = prompt.trim();
    if (!text || busy) return { reply: '' };
    setMessages((items) => [...items, { from: 'you', text }]);
    setInput('');
    setBusy(true);

    try {
      const locationText = liveLocationHint();
      const bodyPayload: Record<string, unknown> = {
        message: text,
        language: i18n.language.split('-')[0],
        mode: voiceMode ? 'voice' : 'text',
        ...(threadId ? { thread_id: threadId } : {}),
        ...(activeBookingMeta?.booking_id ? { booking_id: activeBookingMeta.booking_id } : {}),
        ...(locationText ? { location: locationText } : {}),
      };

      const response = await api<{
        thread_id?: string;
        status?: string;
        reply?: string;
        response?: string;
        message?: string;
        quick_replies?: string[];
        actions?: ChatAction[];
        ui_card?: AssistantUiCard | null;
        tools_used?: string[];
        pending_action?: AssistantPendingAction | null;
        navigation?: { page?: string } | null;
        ai_used?: boolean;
      }>('/agent/chat', {
        method: 'POST',
        body: bodyPayload,
      });
      if (response.thread_id) {
        persistThreadId(response.thread_id);
      }
      if (response.status === 'completed') {
        invalidateAffectedQueries(response.tools_used);
      }
      const routePaths: Record<string, string> = {
        home: '/',
        services: '/services',
        bookings: '/bookings',
        profile: '/profile',
        notifications: '/notifications',
        settings: '/settings',
        jobs: '/jobs',
        payments: '/payments',
        workers: '/workers',
        analytics: '/analytics',
        admin_services: '/admin/services',
      };
      let page = response.navigation?.page;
      const requiresAgency = ['workers', 'analytics', 'admin_services'].includes(page || '');
      if (requiresAgency && user?.role !== 'agency') page = undefined;
      if (page === 'jobs' && user?.role !== 'worker') page = undefined;
      const reply = response.reply || response.response || response.message || tx('I am here to help with your Daily Utility account.');
      const actions = response.actions?.length ? response.actions : undefined;
      const resolvedThreadId = response.thread_id || threadId || undefined;
      const pendingAction =
        response.status === 'awaiting_confirmation' && response.pending_action
          ? response.pending_action
          : undefined;
      setMessages((items) => [
        ...items.map((item) => (pendingAction ? item : { ...item, pendingAction: undefined })),
        {
          from: 'assistant',
          text: reply,
          quickReplies: response.quick_replies?.length ? response.quick_replies : undefined,
          actions,
          uiCard: response.ui_card || undefined,
          pendingAction,
          threadId: resolvedThreadId,
        },
      ]);
      if (page && routePaths[page]) {
        openPath(routePaths[page]);
        return { reply, actions, navigated: true };
      }
      return { reply, actions, navigated: false };
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'The assistant could not connect.';
      const errReply = tx('The assistant is temporarily unavailable. Please try again in a moment, or browse Services and Bookings directly.');
      const errActions = [
        { label: tx('Browse Services'), path: '/services' },
        ...(user ? [{ label: tx('My Bookings'), path: '/bookings' }] : [{ label: tx('Sign in'), path: '/login' }]),
      ];
      setMessages((items) => [
        ...items,
        {
          from: 'assistant',
          text: errReply,
          quickReplies: user ? AGENT_CUSTOMER_QUICK_OPTIONS.slice(0, 3).map((item) => tx(item)) : [tx('Service Categories'), tx('How to Book')],
          actions: errActions,
        },
      ]);
      toast.error(message);
      return { reply: errReply, actions: errActions, navigated: false };
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmationDecision = async (
    bubbleIndex: number,
    pendingAction: AssistantPendingAction,
    decision: 'approve' | 'reject',
    bubbleThreadId?: string,
  ) => {
    const activeThread = bubbleThreadId || threadId;
    if (!activeThread || busy) return;
    setBusy(true);
    try {
      const response = await api<{
        thread_id?: string;
        status?: string;
        reply?: string;
        actions?: ChatAction[];
        ui_card?: AssistantUiCard | null;
        tools_used?: string[];
      }>('/agent/confirm', {
        method: 'POST',
        body: {
          thread_id: activeThread,
          action_id: pendingAction.action_id,
          decision,
          mode: voiceMode ? 'voice' : 'text',
          language: i18n.language.split('-')[0],
        },
      });
      if (response.thread_id) {
        persistThreadId(response.thread_id);
      }
      if (decision === 'approve' && response.status !== 'degraded') {
        invalidateAffectedQueries(response.tools_used?.length ? response.tools_used : [pendingAction.tool_name]);
      }
      const reply = response.reply || (decision === 'approve' ? tx('Confirmed.') : tx('Cancelled.'));
      setMessages((items) => [
        ...items.map((item, idx) => (idx === bubbleIndex ? { ...item, pendingAction: undefined } : item)),
        {
          from: 'assistant',
          text: reply,
          uiCard: response.ui_card || undefined,
          actions: response.actions?.length
            ? response.actions
            : (decision === 'approve'
                ? [{ label: tx(user?.role === 'worker' ? 'View jobs' : 'View bookings'), path: user?.role === 'worker' ? '/jobs' : '/bookings' }]
                : undefined),
          threadId: response.thread_id || activeThread,
        },
      ]);
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : tx('Could not complete confirmation. Please try again.');
      setMessages((items) => [
        ...items,
        {
          from: 'assistant',
          text: `${tx('Could not complete this booking action:')} ${message}`,
          threadId: activeThread,
        },
      ]);
      toast.error(message);
    } finally {
      setBusy(false);
    }
  };

  const speak = (text: string) => {
    if ('speechSynthesis' in window) {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = ({ en: 'en-IN', ta: 'ta-IN', hi: 'hi-IN' }[i18n.language.split('-')[0] as 'en' | 'ta' | 'hi'] || 'en-IN');
      window.speechSynthesis.speak(utterance);
    }
  };

  return (
    <div className="assistant-overlay">
      <section
        ref={dialogRef}
        tabIndex={-1}
        className={`assistant-shell ${voiceMode ? 'is-voice-mode' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="assistant-heading"
      >
        <header className="assistant-topbar">
          <div className="assistant-brand-meta">
            <span className="assistant-bot-avatar" aria-hidden="true">
              <Bot size={20} />
            </span>
            <div>
              <h2 id="assistant-heading">{tx('Daily Utility Assistant')}</h2>
              <span className="assistant-online-pill">
                <i aria-hidden="true" /> {voiceMode ? tx('Voice Mode') : tx('Online')}
              </span>
            </div>
          </div>
          <div className="assistant-topbar-actions">
            <button
              type="button"
              className={`assistant-close ${historyOpen ? 'is-active' : ''}`}
              aria-label={tx('Conversation history')}
              title={tx('Conversation history')}
              aria-pressed={historyOpen}
              onClick={() => {
                const next = !historyOpen;
                setHistoryOpen(next);
                if (next) void loadHistory();
              }}
            >
              <Clock3 size={16} />
            </button>
            {messages.length > 1 && (
              <button
                type="button"
                className="assistant-close"
                aria-label={tx('New conversation')}
                title={tx('New conversation')}
                onClick={handleResetChat}
                disabled={busy}
              >
                <RotateCcw size={16} />
              </button>
            )}
            <button
              type="button"
              className="assistant-close"
              aria-label={tx('Close assistant')}
              onClick={() => {
                if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
                  window.speechSynthesis.cancel();
                }
                onClose();
              }}
            >
              <X size={18} />
            </button>
          </div>
        </header>

        {historyOpen ? (
          <div className="assistant-history-panel" role="region" aria-label={tx('Saved conversations')}>
            <div className="assistant-history-header">
              <strong>{tx('Conversation History')}</strong>
              <button type="button" className="assistant-action-btn" onClick={handleResetChat}>
                {tx('New Chat')}
              </button>
            </div>
            {historyLoading ? (
              <p className="assistant-history-state" role="status">{tx('Loading saved conversations…')}</p>
            ) : historyError ? (
              <p className="form-error assistant-history-state" role="alert">{historyError}</p>
            ) : sessions.length === 0 ? (
              <p className="assistant-history-state">{tx('No saved conversations yet. Start chatting to save your history.')}</p>
            ) : (
              <>
                {(['active', 'completed'] as const).map((group) => {
                  const items = sessions.filter((s) =>
                    group === 'active' ? s.status === 'active' : s.status !== 'active',
                  );
                  if (!items.length) return null;
                  return (
                    <div className="assistant-history-group" key={group}>
                      <small className="assistant-history-group-title">
                        {group === 'active' ? tx('Active Conversations') : tx('Completed / Archived')}
                      </small>
                      {items.map((sess) => (
                        <button
                          key={sess.thread_id}
                          type="button"
                          className={`assistant-history-item ${sess.thread_id === threadId ? 'is-current' : ''}`}
                          onClick={() => void loadSessionMessages(sess.thread_id)}
                        >
                          <div className="assistant-history-item-top">
                            <b>{sess.service_name || tx('Service Assistant')}</b>
                            <span className={`assistant-history-badge is-${sess.status === 'active' ? 'active' : 'completed'}`}>
                              {sess.status === 'active' ? tx('Active') : tx('Completed')}
                            </span>
                          </div>
                          <small>
                            {[sess.booking_code, `${sess.message_count} ${tx('messages')}`].filter(Boolean).join(' · ')}
                          </small>
                          {sess.last_message_preview && <p>{sess.last_message_preview}</p>}
                        </button>
                      ))}
                    </div>
                  );
                })}
              </>
            )}
          </div>
        ) : voiceMode ? (
          <VoiceAssistantMode
            onSendTranscript={(spoken) => send(spoken)}
            onOpenAction={(path) => openPath(path)}
            onEndVoice={() => setVoiceMode(false)}
          />
        ) : (
          <>
            {activeBookingMeta && (activeBookingMeta.booking_code || activeBookingMeta.status === 'completed' || activeBookingMeta.status === 'archived') && (
              <div className={`assistant-context-banner ${activeBookingMeta.status !== 'active' ? 'is-archived' : ''}`} role="status">
                <span>
                  {activeBookingMeta.service_name || tx('Booking')}
                  {activeBookingMeta.booking_code ? ` · ${activeBookingMeta.booking_code}` : ''}
                </span>
                {activeBookingMeta.status && activeBookingMeta.status !== 'active' && (
                  <b>{tx('Completed · Archived history')}</b>
                )}
              </div>
            )}
            <main className="assistant-stage">
              <div className="assistant-conversation" aria-live="polite">
                {messages.map((message, index) =>
                  message.from === 'you' ? (
                    <div className="assistant-user-row" key={index}>
                      <div className="assistant-user-message">{message.text}</div>
                    </div>
                  ) : (
                    <div className="assistant-bot-row" key={index}>
                      <span className="assistant-msg-avatar" aria-hidden="true">
                        <Bot size={15} />
                      </span>
                      <div className="assistant-bot-stack">
                        <article className="assistant-reply-card">
                          <p>{message.text}</p>
                          {message.uiCard?.items && message.uiCard.items.length > 0 && (
                            <div className="assistant-ui-card">
                              {message.uiCard.title && <strong className="assistant-ui-card-title">{message.uiCard.title}</strong>}
                              {message.uiCard.type === 'services' && (
                                <div className="assistant-ui-list">
                                  {message.uiCard.items.slice(0, 4).map((svc, idx) => {
                                    const svcId = svc.id as number | string | undefined;
                                    const svcName = String(svc.name || 'Service');
                                    const svcCat = String(svc.category || '');
                                    const svcPrice = svc.base_price !== undefined ? `₹${Number(svc.base_price).toLocaleString('en-IN')}` : '';
                                    return (
                                      <div className="assistant-ui-item" key={String(svcId ?? idx)}>
                                        <div className="assistant-ui-item-meta">
                                          <b>{svcName}</b>
                                          <small>{[svcCat, svcPrice, svc.duration ? String(svc.duration) : ''].filter(Boolean).join(' · ')}</small>
                                        </div>
                                        <div className="assistant-ui-item-actions">
                                          <button
                                            type="button"
                                            className="assistant-action-btn"
                                            disabled={busy}
                                            onClick={() => void send(`Book ${svcName}`)}
                                          >
                                            {tx('Book')}
                                          </button>
                                          {svcId !== undefined && (
                                            <button
                                              type="button"
                                              className="assistant-action-btn"
                                              onClick={() => openPath(`/service/${svcId}`)}
                                            >
                                              {tx('View')}
                                            </button>
                                          )}
                                        </div>
                                      </div>
                                    );
                                  })}
                                </div>
                              )}
                              {message.uiCard.type === 'bookings_list' && (
                                <div className="assistant-ui-list">
                                  {message.uiCard.items.slice(0, 4).map((bk, idx) => {
                                    const bkId = String(bk.id || '');
                                    const bkCode = String(bk.code || bkId || 'Booking');
                                    const bkService = String(bk.service_name || bk.service || 'Service');
                                    const bkStatus = String(bk.status || '');
                                    const bkDate = bk.scheduled_at ? new Date(String(bk.scheduled_at)).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : '';
                                    const canModify = ['pending', 'assigned', 'accepted'].includes(bkStatus);
                                    return (
                                      <div className="assistant-ui-item" key={bkId || idx}>
                                        <div className="assistant-ui-item-meta">
                                          <b>{bkCode} · {bkService}</b>
                                          <small>{[bkStatus, bkDate].filter(Boolean).join(' · ')}</small>
                                        </div>
                                        <div className="assistant-ui-item-actions">
                                          {bkId && (
                                            <button type="button" className="assistant-action-btn" onClick={() => openPath(`/booking/${bkId}`)}>
                                              {tx('Open')}
                                            </button>
                                          )}
                                          {canModify && (
                                            <button
                                              type="button"
                                              className="assistant-action-btn"
                                              disabled={busy}
                                              onClick={() => void send(`Cancel booking ${bkCode}`)}
                                            >
                                              {tx('Cancel')}
                                            </button>
                                          )}
                                        </div>
                                      </div>
                                    );
                                  })}
                                </div>
                              )}
                              {message.uiCard.type === 'booking' && (() => {
                                const bk = message.uiCard.items[0] || {};
                                const bkId = String(bk.id || '');
                                const bkCode = String(bk.code || bkId || 'Booking');
                                const bkStatus = String(bk.status || '');
                                return (
                                  <div className="assistant-ui-item">
                                    <div className="assistant-ui-item-meta">
                                      <b>{bkCode}</b>
                                      <small>{[bkStatus, bk.address ? String(bk.address) : ''].filter(Boolean).join(' · ')}</small>
                                    </div>
                                    {bkId && (
                                      <div className="assistant-ui-item-actions">
                                        <button type="button" className="assistant-action-btn" onClick={() => openPath(`/booking/${bkId}`)}>
                                          {tx('Open Booking')}
                                        </button>
                                      </div>
                                    )}
                                  </div>
                                );
                              })()}
                            </div>
                          )}
                          {message.pendingAction && (
                            <div className="assistant-confirm-box">
                              <small>{message.pendingAction.summary}</small>
                              <div className="assistant-action-links">
                                <button
                                  type="button"
                                  className="assistant-action-btn is-primary"
                                  disabled={busy}
                                  onClick={() => void handleConfirmationDecision(index, message.pendingAction!, 'approve', message.threadId)}
                                >
                                  {tx('Confirm')}
                                </button>
                                <button
                                  type="button"
                                  className="assistant-action-btn"
                                  disabled={busy}
                                  onClick={() => void handleConfirmationDecision(index, message.pendingAction!, 'reject', message.threadId)}
                                >
                                  {tx('Cancel')}
                                </button>
                              </div>
                            </div>
                          )}
                          {message.actions && message.actions.length > 0 && (
                            <div className="assistant-action-links">
                              {message.actions.map((action) => (
                                <button key={action.path + action.label} type="button" className="assistant-action-btn" onClick={() => openPath(action.path)}>
                                  {action.label} <ArrowRight size={13} />
                                </button>
                              ))}
                            </div>
                          )}
                          {index > 0 && (
                            <button type="button" className="assistant-listen-btn" aria-label={tx('Read response aloud')} onClick={() => speak(message.text)}>
                              <Volume2 size={13} /> {tx('Listen')}
                            </button>
                          )}
                        </article>
                        {message.quickReplies && message.quickReplies.length > 0 && (
                          <div className="assistant-quick-replies" role="group" aria-label={tx('Quick options')}>
                            {message.quickReplies.map((option) => (
                              <button key={option} type="button" disabled={busy} onClick={() => void send(option)}>
                                {option}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  ),
                )}
                {busy && (
                  <div className="assistant-bot-row" role="status">
                    <span className="assistant-msg-avatar" aria-hidden="true">
                      <Bot size={15} />
                    </span>
                    <article className="assistant-reply-card assistant-thinking">
                      <span className="assistant-typing-dots" aria-label={tx('Typing…')}>
                        <i />
                        <i />
                        <i />
                      </span>
                    </article>
                  </div>
                )}
                <div ref={messagesEndRef} />
              </div>
            </main>

            <form
              className="assistant-composer"
              onSubmit={(event) => {
                event.preventDefault();
                void send();
              }}
            >
              <input
                aria-label={tx('Ask anything')}
                placeholder={tx('Type your question…')}
                value={input}
                onChange={(event) => setInput(event.target.value)}
                disabled={busy}
              />
              <button
                type="button"
                className="assistant-mic"
                aria-label={tx('Start voice input')}
                onClick={() => setVoiceMode(true)}
                disabled={busy}
              >
                <Mic size={17} />
              </button>
              <button className="assistant-send" aria-label={tx('Send message')} type="submit" disabled={busy || !input.trim()}>
                <ArrowRight size={17} />
              </button>
            </form>
          </>
        )}
      </section>
    </div>
  );
}

function OtpCodeBoxes({ value, onChange, disabled = false }: { value: string; onChange: (next: string) => void; disabled?: boolean }) {
  const inputRefs = useRef<Array<HTMLInputElement | null>>([]);
  const digits = Array.from({ length: 6 }, (_, index) => value[index] || '');

  const setDigitAt = (index: number, rawDigit: string) => {
    const clean = rawDigit.replace(/\D/g, '');
    if (!clean) {
      const next = digits.map((ch, idx) => (idx === index ? '' : ch)).join('');
      onChange(next);
      return;
    }
    if (clean.length > 1) {
      const combined = clean.slice(0, 6);
      onChange(combined);
      inputRefs.current[Math.min(5, combined.length - 1)]?.focus();
      return;
    }
    const nextDigits = [...digits];
    nextDigits[index] = clean;
    onChange(nextDigits.join(''));
    if (index < 5) inputRefs.current[index + 1]?.focus();
  };

  return (
    <div className="otp-boxes-wrap">
      <span className="otp-boxes-label">{tx('6-digit verification code')}</span>
      <div className="otp-boxes-row" role="group" aria-label={tx('6-digit verification code')}>
        {digits.map((digit, index) => (
          <input
            key={index}
            ref={(el) => { inputRefs.current[index] = el; }}
            type="text"
            inputMode="numeric"
            autoComplete={index === 0 ? 'one-time-code' : 'off'}
            maxLength={6}
            aria-label={`${tx('Verification digit')} ${index + 1}`}
            className={`otp-digit-box ${digit ? 'is-filled' : ''}`}
            value={digit}
            disabled={disabled}
            onChange={(event) => setDigitAt(index, event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Backspace' && !digits[index] && index > 0) {
                event.preventDefault();
                const nextDigits = [...digits];
                nextDigits[index - 1] = '';
                onChange(nextDigits.join(''));
                inputRefs.current[index - 1]?.focus();
              } else if (event.key === 'ArrowLeft' && index > 0) {
                event.preventDefault();
                inputRefs.current[index - 1]?.focus();
              } else if (event.key === 'ArrowRight' && index < 5) {
                event.preventDefault();
                inputRefs.current[index + 1]?.focus();
              }
            }}
            onPaste={(event) => {
              const pasted = event.clipboardData.getData('text').replace(/\D/g, '').slice(0, 6);
              if (pasted) {
                event.preventDefault();
                onChange(pasted);
                inputRefs.current[Math.min(5, pasted.length - 1)]?.focus();
              }
            }}
          />
        ))}
      </div>
    </div>
  );
}

function Login({onLogin}:{onLogin:(user:User)=>void}) {
  const navigate=useNavigate();
  const location=useLocation();
  const redirectTarget=((location.state as {from?:string}|null)?.from||'').startsWith('/')&&!(location.state as {from?:string}|null)?.from?.startsWith('/login')?(location.state as {from?:string}|null)?.from!:'/';
  const prefilledMobile=(location.state as {mobile?:string}|null)?.mobile||'';
  const initialSplit=splitE164(prefilledMobile);
  const [step,setStep]=useState<'mobile'|'otp'>('mobile');
  const [country,setCountry]=useState<CountryOption>(initialSplit.country);
  const [localPhone,setLocalPhone]=useState(initialSplit.local);
  const [mobile,setMobile]=useState(prefilledMobile?normalizeMobileInput(prefilledMobile):'');
  const [phoneError,setPhoneError]=useState('');
  const [otp,setOtp]=useState('');
  const [busy,setBusy]=useState(false);
  const [resending,setResending]=useState(false);
  const [resendCooldown,setResendCooldown]=useState(0);
  const [error,setError]=useState('');
  const [statusMessage,setStatusMessage]=useState('');
  const submitLockRef=useRef(false);
  const [testEnabled,setTestEnabled]=useState(false);
  const [testRole,setTestRole]=useState<'customer'|'worker'>('customer');
  useEffect(()=>{api<{test_logins_enabled:boolean}>('/auth/config').then((config)=>setTestEnabled(config.test_logins_enabled)).catch(()=>{});},[]);
  useEffect(()=>{
    if(resendCooldown<=0)return undefined;
    const timer=window.setTimeout(()=>setResendCooldown((seconds)=>Math.max(0,seconds-1)),1000);
    return ()=>window.clearTimeout(timer);
  },[resendCooldown]);

  const fillTestAccount=(role:'customer'|'worker')=>{
    const e164=role==='customer'?'+919999999991':'+919999999992';
    setTestRole(role);
    setCountry(DEFAULT_COUNTRY);
    setLocalPhone(e164.slice(3));
    setMobile(e164);
    setPhoneError('');
    setOtp('');
    setError('');
  };

  const sendLoginOtp=async(event:React.FormEvent)=>{
    event.preventDefault();
    if(busy||submitLockRef.current)return;
    const phoneErr=validatePhoneForCountry(country,localPhone);
    if(phoneErr){
      setPhoneError(tx(phoneErr));
      return;
    }
    const normalized=`${country.dial}${localPhone.replace(/\D/g,'')}`;
    setPhoneError('');
    setMobile(normalized);
    submitLockRef.current=true;
    setBusy(true);
    setError('');
    setStatusMessage('');
    try{
      await api('/auth/otp/send',{method:'POST',body:{mobile:normalized,purpose:'login'}});
      setOtp('');
      setStep('otp');
      setResendCooldown(45);
      setStatusMessage(tx('Verification code sent via SMS.'));
    }catch(cause){
      setError(cause instanceof Error?cause.message:tx('Could not send OTP. Please try again.'));
    }finally{
      submitLockRef.current=false;
      setBusy(false);
    }
  };

  const resendLoginOtp=async()=>{
    if(busy||resending||resendCooldown>0)return;
    setResending(true);
    setError('');
    try{
      await api('/auth/otp/send',{method:'POST',body:{mobile:normalizeMobileInput(mobile),purpose:'login'}});
      setOtp('');
      setResendCooldown(45);
      setStatusMessage(tx('A new verification code has been sent.'));
      toast.success(tx('A new verification code has been sent.'));
    }catch(cause){
      setError(cause instanceof Error?cause.message:tx('Could not resend verification code.'));
    }finally{
      setResending(false);
    }
  };

  const verifyLoginOtp=async(event:React.FormEvent)=>{
    event.preventDefault();
    if(busy||submitLockRef.current)return;
    const cleanOtp=otp.replace(/\D/g,'');
    const otpCheck=otpSchema.safeParse(cleanOtp);
    if(!otpCheck.success){
      setError(tx(otpCheck.error.issues[0]?.message||'Enter the 6-digit verification code.'));
      return;
    }
    submitLockRef.current=true;
    setBusy(true);
    setError('');
    try{
      const result=await api<{access_token:string;user:User}>('/auth/login/otp',{method:'POST',body:{
        mobile:normalizeMobileInput(mobile),purpose:'login',otp:cleanOtp,
      }});
      if(!result.access_token)throw new Error('Authentication token was missing from login response.');
      setAccessToken(result.access_token);
      onLogin(result.user);
      navigate(redirectTarget, { replace: true });
    }catch(cause){
      setError(cause instanceof Error?cause.message:tx('Unable to sign in. Please check the OTP and try again.'));
    }finally{
      submitLockRef.current=false;
      setBusy(false);
    }
  };

  return <AuthLayout className="register-split" showArtBadges={false} image="onboarding.webp" title={<>{tx('Everyday help,')}<br/><em>{tx('beautifully simple.')}</em></>} copy={tx('Book trusted professionals, follow every step, and get thoughtful support whenever you need it.')}>
    <div className="register-form-pane">
      <form className="auth-form register-form" onSubmit={step==='mobile'?sendLoginOtp:verifyLoginOtp}>
        <div className="auth-brand"><img src={photo('logo.webp')} alt=""/><span>Daily Utility</span></div>
        <span className="eyebrow">{tx('WELCOME BACK')}</span>
        <h1>{step==='mobile'?tx('Sign in with OTP'):tx('Verify your mobile.')}</h1>
        <p>{step==='mobile'?tx('Enter your registered mobile number to receive a one-time code.'):tx('Enter the 6-digit verification code sent to {{mobile}}.', { mobile })}</p>
        {step==='mobile'&&<>
          {testEnabled&&<div className="test-login"><span>{tx('DEVELOPMENT TEST ACCOUNT')}</span><div><button type="button" className={testRole==='customer'?'selected':''} onClick={()=>fillTestAccount('customer')}>{tx('Customer')}</button><button type="button" className={testRole==='worker'?'selected':''} onClick={()=>fillTestAccount('worker')}>{tx('Worker')}</button></div><small>{tx('Select a test mobile number, then verify using OTP.')}</small></div>}
          <CountryPhoneInput label={tx('Mobile number')} country={country} localNumber={localPhone} required error={phoneError} disabled={busy} onCountryChange={(next)=>{setCountry(next);if(phoneError)setPhoneError('');if(error)setError('');}} onLocalNumberChange={(local,e164)=>{setLocalPhone(local);setMobile(e164);if(phoneError)setPhoneError('');if(error)setError('');}}/>
        </>}
        {step==='otp'&&<>
          <OtpCodeBoxes value={otp} onChange={(next)=>{setOtp(next);if(error)setError('');}} disabled={busy}/>
          <button type="button" className="text-action" disabled={busy||resending||resendCooldown>0} onClick={()=>void resendLoginOtp()}>{resending?tx('Sending new code…'):resendCooldown>0?tx('Resend OTP ({{seconds}}s)', { seconds: resendCooldown }):tx('Resend OTP')}</button>
        </>}
        {statusMessage&&!error&&<p className="otp-status-note" role="status">{statusMessage}</p>}
        {error&&<p className="form-error" role="alert">{error}</p>}
        <Button type="submit" className="register-cta-btn" disabled={busy||(step==='mobile'&&!mobile.trim())||(step==='otp'&&otp.replace(/\D/g,'').length!==6)}>
          {busy?(step==='mobile'?tx('Sending OTP…'):tx('Verifying…')):step==='mobile'?tx('Send OTP'):tx('Verify & sign in')} <ArrowRight size={17}/>
        </Button>
        {step==='otp'&&<button type="button" className="back-link centered" onClick={()=>{setStep('mobile');setOtp('');setError('');setStatusMessage('');}}><ArrowLeft size={16}/> {tx('Change mobile number')}</button>}
        <p className="auth-foot">{tx('New to Daily Utility?')} <NavLink to="/register">{tx('Create an account')}</NavLink></p>
      </form>
    </div>
  </AuthLayout>;
}

function Register({onLogin}:{onLogin:(user:User)=>void}) {
  const [step,setStep]=useState<1|2|3>(1);
  const [role,setRole]=useState<'customer'|'worker'|''>('');
  const [country,setCountry]=useState<CountryOption>(DEFAULT_COUNTRY);
  const [localPhone,setLocalPhone]=useState('');
  const [mobile,setMobile]=useState('');
  const [phoneError,setPhoneError]=useState('');
  const [nameError,setNameError]=useState('');
  const [existingAccountMobile,setExistingAccountMobile]=useState('');
  const [otp,setOtp]=useState('');
  const [name,setName]=useState('');
  const [email,setEmail]=useState('');
  const [emailError,setEmailError]=useState('');
  const [location,setLocation]=useState('');
  const [experienceYears,setExperienceYears]=useState(1);
  const [idDocumentType,setIdDocumentType]=useState('Aadhaar Card');
  const [idDocumentNumber,setIdDocumentNumber]=useState('');
  const [identityDocument,setIdentityDocument]=useState<File|null>(null);
  const [additionalDocument,setAdditionalDocument]=useState<File|null>(null);
  const [profilePhoto,setProfilePhoto]=useState<File|null>(null);
  const [busy,setBusy]=useState(false);
  const [resending,setResending]=useState(false);
  const [resendCooldown,setResendCooldown]=useState(0);
  const [error,setError]=useState('');
  const [statusMessage,setStatusMessage]=useState('');
  const [selectedCategories,setSelectedCategories]=useState<string[]>([]);
  const submittingRef=useRef(false);
  const navigate=useNavigate();
  const routeLocation=useLocation();
  const servicesQuery=useServices();
  const workerCategories=[...new Set((servicesQuery.data||[]).map((service)=>service.worker_category||service.category).filter(Boolean))];
  const progress=step===1?33:step===2?66:100;

  useEffect(()=>{
    if(!selectedCategories.length&&workerCategories.length)setSelectedCategories(workerCategories.slice(0,1));
  },[workerCategories.length,selectedCategories.length]);
  useEffect(()=>{
    if(servicesQuery.error)setError(servicesQuery.error instanceof Error?servicesQuery.error.message:'Could not load worker service categories.');
  },[servicesQuery.error]);
  useEffect(()=>{
    if(resendCooldown<=0)return undefined;
    const timer=window.setTimeout(()=>setResendCooldown((seconds)=>Math.max(0,seconds-1)),1000);
    return ()=>window.clearTimeout(timer);
  },[resendCooldown]);

  const validateEmailUnique=async(rawEmail:string):Promise<boolean>=>{
    const cleaned=rawEmail.trim().toLowerCase();
    if(!cleaned){
      setEmailError('');
      return true;
    }
    if(!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleaned)){
      setEmailError(tx('Enter a valid email address'));
      return false;
    }
    try{
      const check=await api<{available:boolean;message?:string|null}>('/auth/check-email',{method:'POST',body:{email:cleaned}});
      if(!check.available){
        setEmailError(check.message||tx('This email address is already registered to another account.'));
        return false;
      }
      setEmailError('');
      return true;
    }catch(cause){
      setEmailError(cause instanceof Error?cause.message:tx('Could not validate email address.'));
      return false;
    }
  };

  const handleFileSelection=(file:File|undefined|null,kind:'doc'|'photo',setter:(value:File|null)=>void)=>{
    if(!file){setter(null);return;}
    if(file.size>5*1024*1024){
      setError(tx('Uploaded files must be 5 MB or smaller.'));
      return;
    }
    const ext=(file.name.split('.').pop()||'').toLowerCase();
    const allowed=kind==='photo'?['jpg','jpeg','png','webp']:['jpg','jpeg','png','pdf'];
    if(!allowed.includes(ext)){
      setError(tx(kind==='photo'?'Upload a JPG, JPEG, PNG, or WebP profile photo.':'Upload a JPG, JPEG, PNG, or PDF verification document.'));
      return;
    }
    setError('');
    setter(file);
  };

  const sendRegistrationOtp=async(event:React.FormEvent)=>{
    event.preventDefault();
    if(busy||submittingRef.current)return;
    if(!role){setError(tx('Choose Customer or Professional to continue.'));return;}
    const phoneErr=validatePhoneForCountry(country,localPhone);
    if(phoneErr){
      setPhoneError(tx(phoneErr));
      return;
    }
    const normalized=`${country.dial}${localPhone.replace(/\D/g,'')}`;
    setPhoneError('');
    setMobile(normalized);
    submittingRef.current=true;
    setBusy(true);
    setError('');
    setExistingAccountMobile('');
    setStatusMessage('');
    try{
      await api('/auth/otp/send',{method:'POST',body:{mobile:normalized,purpose:'register'}});
      setOtp('');
      setStep(2);
      setResendCooldown(45);
      setStatusMessage(tx('Verification code sent via SMS.'));
    }catch(cause){
      const msg=cause instanceof Error?cause.message:tx('Could not send a code.');
      if((cause instanceof ApiError&&cause.status===409)||/already (registered|exists)/i.test(msg)){
        setExistingAccountMobile(normalized);
        setError('');
      }else{
        setError(msg);
      }
    }finally{
      submittingRef.current=false;
      setBusy(false);
    }
  };

  const resendCode=async()=>{
    if(busy||resending||resendCooldown>0)return;
    setResending(true);
    setError('');
    try{
      await api('/auth/otp/send',{method:'POST',body:{mobile:normalizeMobileInput(mobile),purpose:'register'}});
      setOtp('');
      setResendCooldown(45);
      setStatusMessage(tx('A new verification code has been sent.'));
      toast.success(tx('A new verification code has been sent.'));
    }catch(cause){
      setError(cause instanceof Error?cause.message:tx('Could not resend verification code.'));
    }finally{
      setResending(false);
    }
  };

  const verifyRegistrationOtp=async(event:React.FormEvent)=>{
    event.preventDefault();
    if(submittingRef.current||busy)return;
    const cleanOtp=otp.replace(/\D/g,'');
    if(!/^\d{6}$/.test(cleanOtp)){
      setError(tx('Enter the 6-digit verification code sent to your mobile number.'));
      return;
    }
    submittingRef.current=true;
    setBusy(true);
    setError('');
    try{
      const verified=await api<{verified:boolean;message?:string}>('/auth/otp/verify',{method:'POST',body:{
        mobile:normalizeMobileInput(mobile),purpose:'register',otp:cleanOtp,
      }});
      if(!verified?.verified){
        throw new Error(verified?.message||'Mobile verification could not be completed.');
      }
      setStatusMessage(tx('Mobile number verified. Complete your profile details below.'));
      setStep(3);
    }catch(cause){
      setError(cause instanceof Error?cause.message:tx('Verification code could not be confirmed.'));
    }finally{
      submittingRef.current=false;
      setBusy(false);
    }
  };

  const finish=async(event:React.FormEvent)=>{
    event.preventDefault();
    if(submittingRef.current||busy)return;
    if(!role){setError(tx('Choose Customer or Professional to continue.'));setStep(1);return;}
    const nameCheck=nameSchema.safeParse(name);
    if(!nameCheck.success){
      setNameError(tx(nameCheck.error.issues[0]?.message||'Enter your full name (at least 2 characters).'));
      return;
    }
    setNameError('');
    const cleanEmail=email.trim().toLowerCase();
    if(cleanEmail){
      const emailOk=await validateEmailUnique(cleanEmail);
      if(!emailOk)return;
    }else{
      setEmailError('');
    }
    if(role==='worker'){
      if(!selectedCategories.length){setError(tx('Select at least one service category.'));return;}
      if(!idDocumentType.trim()){setError(tx('Select a government-approved identity document type.'));return;}
      if(idDocumentNumber.trim().length<4){setError(tx('Enter a valid identity document number.'));return;}
      if(!identityDocument){setError(tx('Upload your government-approved identity document (JPG, PNG, or PDF).'));return;}
    }
    const cleanOtp=otp.replace(/\D/g,'');
    submittingRef.current=true;
    setBusy(true);
    setError('');
    try{
      let result:{access_token:string;user:User};
      if(role==='worker'){
        const body=new FormData();
        body.append('mobile',normalizeMobileInput(mobile));
        body.append('purpose','register');
        body.append('otp',cleanOtp);
        body.append('name',name.trim());
        if(cleanEmail)body.append('email',cleanEmail);
        body.append('location',location.trim());
        body.append('category',selectedCategories[0]);
        body.append('categories',JSON.stringify(selectedCategories));
        body.append('experience_years',String(experienceYears));
        body.append('id_document_type',idDocumentType.trim());
        body.append('id_document_number',idDocumentNumber.trim());
        body.append('identity_document',identityDocument!);
        if(additionalDocument)body.append('additional_document',additionalDocument);
        if(profilePhoto)body.append('profile_photo',profilePhoto);
        result=await api<{access_token:string;user:User}>('/auth/register/worker',{method:'POST',body});
      }else{
        result=await api<{access_token:string;user:User}>('/auth/register',{method:'POST',body:{
          mobile:normalizeMobileInput(mobile),
          purpose:'register',
          otp:cleanOtp,
          name:name.trim(),
          email:cleanEmail||null,
          role,
          location:location.trim(),
        }});
      }
      if(!result.access_token)throw new Error('Authentication token was missing from registration response.');
      setAccessToken(result.access_token);
      onLogin(result.user);
      navigate('/', { replace: true });
    }catch(cause){
      const msg=cause instanceof Error?cause.message:tx('Could not create your account.');
      if(/email/i.test(msg)&&/already/i.test(msg)){
        setEmailError(msg);
      }else{
        setError(msg);
      }
    }finally{
      submittingRef.current=false;
      setBusy(false);
    }
  };

  const handleBack=()=>{
    setError('');
    setPhoneError('');
    setNameError('');
    setExistingAccountMobile('');
    setStatusMessage('');
    if(step===1){
      if(routeLocation.key!=='default')navigate(-1);
      else navigate('/login',{replace:true});
      return;
    }
    setStep((current)=>(current===3?2:1));
  };

  return <AuthLayout className="register-split" showArtBadges={false} image="worker-illustration.webp" title={<>{tx('Good people.')}<br/><em>{tx('Better days.')}</em></>} copy={tx('Get reliable help for home, or find meaningful work in your community.')}>
    <div className="register-form-pane">
      <form className="auth-form register-form" onSubmit={step===1?sendRegistrationOtp:step===2?verifyRegistrationOtp:finish}>
        <div className="auth-brand"><img src={photo('logo.webp')} alt=""/><span>Daily Utility</span></div>
        <div className="progress-label"><span>{tx('ACCOUNT SETUP · STEP {{step}} OF 3', { step })}</span><b>{progress}%</b></div>
        <div className="progress-track"><i style={{width:`${progress}%`}}/></div>
        <h1>{step===1?tx('How will you use Daily Utility?'):step===2?tx('Verify your mobile.'):tx('Complete your profile.')}</h1>
        <p>{step===1?tx('Choose your account type and enter your mobile number.'):step===2?tx('Enter the 6-digit verification code sent to {{mobile}}.', { mobile }):tx('Add your account details to finish setup.')}</p>
        {step===1&&<>
          <div className="role-options register-role-cards" role="radiogroup" aria-label={tx('Account type')}>
            <button type="button" role="radio" aria-checked={role==='customer'} className={role==='customer'?'chosen':''} onClick={()=>{setRole('customer');setError('');setExistingAccountMobile('');}}>
              <span className="role-icon"><Home size={20}/></span>
              <span className="role-card-copy">
                <b>{tx('I need home services')}</b>
                <small>{tx('Book trusted help in your neighbourhood.')}</small>
              </span>
              <span className="role-check-indicator" aria-hidden="true">{role==='customer'&&<Check size={14}/>}</span>
            </button>
            <button type="button" role="radio" aria-checked={role==='worker'} className={role==='worker'?'chosen':''} onClick={()=>{setRole('worker');setError('');setExistingAccountMobile('');}}>
              <span className="role-icon"><Wrench size={20}/></span>
              <span className="role-card-copy">
                <b>{tx('I’m a professional')}</b>
                <small>{tx('Find local jobs for your skills.')}</small>
              </span>
              <span className="role-check-indicator" aria-hidden="true">{role==='worker'&&<Check size={14}/>}</span>
            </button>
          </div>
          <CountryPhoneInput label={tx('Mobile number')} country={country} localNumber={localPhone} required error={phoneError} disabled={busy} onCountryChange={(next)=>{setCountry(next);setOtp('');setExistingAccountMobile('');if(phoneError)setPhoneError('');if(error)setError('');}} onLocalNumberChange={(local,e164)=>{setLocalPhone(local);setMobile(e164);setOtp('');setExistingAccountMobile('');if(phoneError)setPhoneError('');if(error)setError('');}}/>
          {existingAccountMobile&&<div className="duplicate-account-alert" role="alert">
            <div>
              <strong>{tx('Account Already Exists')}</strong>
              <p>{tx('This mobile number is already registered. Please sign in using OTP.')}</p>
            </div>
            <NavLink className="button button-primary" to="/login" state={{mobile:existingAccountMobile}}>{tx('Sign In')}</NavLink>
          </div>}
        </>}
        {step===2&&<>
          <OtpCodeBoxes value={otp} onChange={(next)=>{setOtp(next);if(error)setError('');}} disabled={busy||resending}/>
          <button type="button" className="text-action" disabled={busy||resending||resendCooldown>0} onClick={()=>void resendCode()}>{resending?tx('Sending new code…'):resendCooldown>0?tx('Resend OTP ({{seconds}}s)', { seconds: resendCooldown }):tx('Resend OTP')}</button>
        </>}
        {step===3&&<>
          <div className="selected-role-summary" role="status">
            <span>{tx('Account type')}: <b>{role==='worker'?tx('Professional'):tx('Customer')}</b> · {mobile} ({tx('Verified')})</span>
          </div>
          <div>
            <Input label={role==='worker'?tx('Full legal name'):tx('Full name')} autoComplete="name" required minLength={2} maxLength={160} value={name} aria-invalid={Boolean(nameError)} onChange={(event)=>{setName(event.target.value);if(nameError)setNameError('');}} placeholder={tx('Your full legal name')}/>
            {nameError&&<p className="form-error field-inline-error" role="alert">{nameError}</p>}
          </div>
          <div className="email-unique-field">
            <Input label={tx('Email address (optional)')} type="email" autoComplete="email" spellCheck={false} value={email} onChange={(event)=>{setEmail(event.target.value);if(emailError)setEmailError('');}} onBlur={()=>{if(email.trim())void validateEmailUnique(email);}} placeholder="you@example.com"/>
            {emailError&&<p className="form-error field-inline-error" role="alert">{emailError}</p>}
          </div>
          <Input label={role==='worker'?tx('Service city / area'):tx('Address / area (optional)')} value={location} onChange={(event)=>setLocation(event.target.value)} placeholder={tx('e.g., RS Puram, Coimbatore')}/>
          {role==='worker'&&<>
            <section className="professional-verification-section">
              <div className="professional-verification-header">
                <span className="eyebrow">{tx('PROFESSIONAL VERIFICATION')}</span>
                <h3>{tx('Professional Verification')}</h3>
                <p>{tx('Submit government-approved identity documents for private Admin review. Your account stays Offline until approved.')}</p>
              </div>
              <label className="field">
                <span>{tx('Government-approved identity document type')}</span>
                <select value={idDocumentType} onChange={(event)=>setIdDocumentType(event.target.value)} required>
                  <option value="Aadhaar Card">{tx('Aadhaar Card')}</option>
                  <option value="PAN Card">{tx('PAN Card')}</option>
                  <option value="Passport">{tx('Passport')}</option>
                  <option value="Driving Licence">{tx('Driving Licence')}</option>
                  <option value="Voter ID">{tx('Voter ID')}</option>
                </select>
              </label>
              <Input label={tx('Identity document number')} required minLength={4} value={idDocumentNumber} onChange={(event)=>setIdDocumentNumber(event.target.value)} placeholder={tx('Enter document number')}/>
              <label className="verification-upload-field">
                <span>{tx('Identity document upload (JPG, PNG, PDF · max 5 MB)')} *</span>
                <span className="verification-upload-box">
                  <Upload size={16}/>
                  <span>{identityDocument?`${identityDocument.name} (${Math.ceil(identityDocument.size/1024)} KB)`:tx('Choose identity document file')}</span>
                </span>
                <input type="file" required accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" onChange={(event)=>handleFileSelection(event.target.files?.[0],'doc',setIdentityDocument)}/>
              </label>
              <label className="verification-upload-field">
                <span>{tx('Additional verification document (optional · certificate or trade license)')}</span>
                <span className="verification-upload-box">
                  <FileText size={16}/>
                  <span>{additionalDocument?`${additionalDocument.name} (${Math.ceil(additionalDocument.size/1024)} KB)`:tx('Choose additional document (optional)')}</span>
                </span>
                <input type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" onChange={(event)=>handleFileSelection(event.target.files?.[0],'doc',setAdditionalDocument)}/>
              </label>
              <label className="verification-upload-field">
                <span>{tx('Profile photo (optional · JPG, PNG, WebP)')}</span>
                <span className="verification-upload-box">
                  <Camera size={16}/>
                  <span>{profilePhoto?`${profilePhoto.name} (${Math.ceil(profilePhoto.size/1024)} KB)`:tx('Choose profile photo (optional)')}</span>
                </span>
                <input type="file" accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp" onChange={(event)=>handleFileSelection(event.target.files?.[0],'photo',setProfilePhoto)}/>
              </label>
            </section>
            <section className="registration-worker-categories">
              <label className="field"><span>{tx('Primary service')}</span><select aria-label={tx('Primary worker service')} value={selectedCategories[0]||''} onChange={(event)=>setSelectedCategories((current)=>[event.target.value,...current.filter((item)=>item!==event.target.value)])}><option value="">{tx('Select a service')}</option>{workerCategories.map((category)=><option key={category} value={category}>{tx(category)}</option>)}</select></label>
              <fieldset className="worker-category-options"><legend>{tx('Other services you provide')}</legend>{workerCategories.map((category)=><label key={category}><input type="checkbox" checked={selectedCategories.includes(category)} onChange={(event)=>setSelectedCategories((current)=>event.target.checked?[...current,category]:current.filter((item)=>item!==category))}/>{tx(category)}</label>)}</fieldset>
              <Input label={tx('Years of experience')} type="number" min={0} max={60} value={experienceYears} onChange={(event)=>setExperienceYears(Math.max(0,Number(event.target.value)||0))}/>
            </section>
          </>}
        </>}
        {statusMessage&&!error&&<p className="otp-status-note" role="status">{statusMessage}</p>}
        {error&&<p className="form-error" role="alert">{error}</p>}
        <Button type="submit" className="register-cta-btn" disabled={busy||(step===1&&(!role||!mobile.trim()))||(step===2&&otp.replace(/\D/g,'').length!==6)}>
          {busy?(step===3?tx('Creating account…'):step===2?tx('Verifying…'):tx('Sending verification code…')):step===1?tx('Send Verification Code'):step===2?tx('Verify OTP'):tx('Create account')} <ArrowRight size={17}/>
        </Button>
        <button type="button" className="back-link centered" onClick={handleBack}><ArrowLeft size={16}/> {tx('Back')}</button>
        <p className="auth-foot">{tx('Already registered?')} <NavLink to="/login">{tx('Sign in')}</NavLink></p>
      </form>
    </div>
  </AuthLayout>;
}
function AuthLayout({image,title,copy,children,className='',showArtBadges=true}:{image:string;title:React.ReactNode;copy:string;children:React.ReactNode;className?:string;showArtBadges?:boolean}) { return <div className={`auth-layout ${className}`.trim()}><div className="auth-floating-controls"><LanguageToggle /><ThemeToggle /></div><section className="auth-art"><div className="auth-art-brand"><img src={photo('logo.webp')} alt=""/> Daily Utility</div><img className="auth-illustration" src={photo(image)} alt=""/><div className="auth-promise"><span className="eyebrow">{tx('LOCAL CARE, MADE PERSONAL')}</span><h2>{title}</h2><p>{copy}</p>{showArtBadges&&<div><span><ShieldCheck/> {tx('Verified professionals')}</span><span><Star/> {tx('Community rated')}</span></div>}</div></section>{children}</div>; }
function Onboarding() { const navigate=useNavigate(); return <div className="onboarding"><div className="auth-floating-controls"><LanguageToggle /><ThemeToggle /></div><img src={photo('onboarding.webp')} alt={tx('A comfortable home')}/><span className="eyebrow">DAILY UTILITY</span><h1>{tx('Your home,')}<br/>{tx('our responsibility.')}</h1><p>{tx('Thoughtful, trusted help for everyday life. Find your local professional in just a few taps.')}</p><Button onClick={()=>navigate('/login')}>{tx('Let’s get started')} <ArrowRight/></Button><button onClick={()=>navigate('/login')}>{tx('I already have an account')}</button></div>; }
function EmptyState({title,detail,action}:{title:string;detail:string;action?:React.ReactNode}) {return <div className="empty-state"><span><Sparkles/></span><h2>{tx(title)}</h2><p>{tx(detail)}</p>{action}</div>;}
function SkeletonList() {return <div className="skeleton-list" aria-label="Loading bookings"><i/><i/><i/></div>;}

export default App;
