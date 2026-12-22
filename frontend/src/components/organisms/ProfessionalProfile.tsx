import { useEffect, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, Award, BadgeCheck, BriefcaseBusiness, CheckCircle2, Clock3, ShieldCheck, Star, UserRound } from 'lucide-react';
import { api } from '../../services/api';
import { Button, Status, Surface } from '../ui/primitives';
import i18n, { tx } from '../../i18n';

interface PublicWorkerService {
  id: number;
  name: string;
  category: string;
  subcategory?: string;
  base_price: number;
}

interface PublicWorkerReview {
  id: string;
  rating: number;
  comment: string;
  reviewer_name: string;
  created_at: string;
}

export interface PublicWorkerProfileData {
  id: string;
  name: string;
  category: string;
  categories: string[];
  skills?: string;
  bio?: string;
  experience_years: number;
  location?: string;
  working_hours?: string;
  availability?: string;
  avatar_url?: string | null;
  verified: boolean;
  verification_status: string;
  background_verified: boolean;
  id_verified: boolean;
  admin_approved: boolean;
  rating: number | null;
  review_count: number;
  completed_jobs_count: number;
  services: PublicWorkerService[];
  reviews: PublicWorkerReview[];
}

function initials(name?: string) {
  return (name || 'P').split(' ').map((part) => part[0]).filter(Boolean).slice(0, 2).join('').toUpperCase();
}

function formatReviewDate(iso: string, lang: string) {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '';
  return parsed.toLocaleDateString(lang === 'en' ? 'en-IN' : lang, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  });
}

export function ProfessionalProfile() {
  useTranslation();
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const [profile, setProfile] = useState<PublicWorkerProfileData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [avatarBroken, setAvatarBroken] = useState(false);

  useEffect(() => {
    if (!id) return;
    let active = true;
    setLoading(true);
    setError('');
    setAvatarBroken(false);
    api<PublicWorkerProfileData>(`/workers/${encodeURIComponent(id)}/profile`)
      .then((data) => {
        if (!active) return;
        setProfile(data);
      })
      .catch((cause) => {
        if (!active) return;
        setProfile(null);
        setError(cause instanceof Error ? cause.message : tx('Could not load professional profile.'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [id]);

  const handleBack = () => {
    if (location.key !== 'default') {
      navigate(-1);
    } else {
      navigate('/bookings');
    }
  };

  if (loading) {
    return (
      <div className="screen-stack pro-profile-screen" role="status" aria-live="polite">
        <header className="pro-profile-header">
          <button type="button" className="icon-button pro-back-btn" aria-label={tx('Back')} onClick={handleBack}>
            <ArrowLeft size={19} />
          </button>
          <h1>{tx('Professional Profile')}</h1>
        </header>
        <Surface className="pro-profile-card pro-loading-card">
          <p>{tx('Loading professional details…')}</p>
        </Surface>
      </div>
    );
  }

  if (error || !profile) {
    return (
      <div className="screen-stack pro-profile-screen">
        <header className="pro-profile-header">
          <button type="button" className="icon-button pro-back-btn" aria-label={tx('Back')} onClick={handleBack}>
            <ArrowLeft size={19} />
          </button>
          <h1>{tx('Professional Profile')}</h1>
        </header>
        <Surface className="pro-profile-card pro-loading-card">
          <h2>{tx('Profile unavailable')}</h2>
          <p role="alert">{error || tx('Professional profile not found.')}</p>
          <Button type="button" kind="secondary" onClick={handleBack}>{tx('Go back')}</Button>
        </Surface>
      </div>
    );
  }

  const isVerified = Boolean(profile.verified && profile.verification_status === 'Approved');
  const hasPhoto = Boolean(profile.avatar_url) && !avatarBroken;
  const hasReviews = profile.review_count > 0 && profile.rating !== null;
  const hasExperience = typeof profile.experience_years === 'number' && profile.experience_years > 0;
  const skillTags = (profile.skills || '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);

  return (
    <div className="screen-stack pro-profile-screen" data-testid="professional-profile-page">
      <header className="pro-profile-header">
        <button type="button" className="icon-button pro-back-btn" aria-label={tx('Back')} onClick={handleBack}>
          <ArrowLeft size={19} />
        </button>
        <h1>{tx('Professional Profile')}</h1>
      </header>

      <Surface className="pro-profile-card" aria-label={tx('Professional summary')}>
        <div className="pro-profile-photo-box">
          {hasPhoto ? (
            <img
              src={profile.avatar_url!}
              alt={profile.name}
              className="pro-profile-photo"
              onError={() => setAvatarBroken(true)}
            />
          ) : (
            <div className="pro-profile-avatar-fallback" aria-label={profile.name} data-testid="pro-avatar-fallback">
              <UserRound size={32} aria-hidden="true" />
              <span>{initials(profile.name)}</span>
            </div>
          )}
        </div>

        <div className="pro-profile-identity">
          <div className="pro-name-row">
            <h2>{profile.name}</h2>
            {isVerified && (
              <span className="pro-verified-check" title={tx('Verified professional')} aria-label={tx('Verified professional')} data-testid="pro-verified-checkmark">
                <BadgeCheck size={20} />
              </span>
            )}
          </div>
          <p className="pro-specialty">{profile.category || tx('Daily Utility professional')}</p>
          {isVerified ? (
            <span className="pro-verification-pill is-verified" data-testid="pro-verification-badge">
              <ShieldCheck size={14} /> {tx('Background & ID Verified')}
            </span>
          ) : profile.verification_status === 'Pending' ? (
            <span className="pro-verification-pill is-pending" data-testid="pro-verification-badge">
              <Clock3 size={14} /> {tx('Verification Pending')}
            </span>
          ) : (
            <span className="pro-verification-pill is-unverified" data-testid="pro-verification-badge">
              {tx('Not Verified')}
            </span>
          )}
        </div>
      </Surface>

      <section className="pro-stats-row" aria-label={tx('Professional statistics')}>
        <div className="pro-stat-card" data-testid="pro-stat-rating">
          <div className="pro-stat-value">
            {hasReviews ? (
              <>
                <strong>{profile.rating!.toFixed(1)}</strong>
                <Star size={16} className="pro-stat-star" fill="currentColor" aria-hidden="true" />
              </>
            ) : (
              <span className="pro-stat-empty">{tx('No ratings yet')}</span>
            )}
          </div>
          <small>
            {tx('Rating')}
            {hasReviews ? ` (${profile.review_count})` : ''}
          </small>
        </div>

        <div className="pro-stat-card" data-testid="pro-stat-jobs">
          <div className="pro-stat-value">
            <strong>{profile.completed_jobs_count}</strong>
          </div>
          <small>{tx('Jobs Done')}</small>
        </div>

        <div className="pro-stat-card" data-testid="pro-stat-experience">
          <div className="pro-stat-value">
            {hasExperience ? (
              <strong>{tx('{{count}} yrs', { count: profile.experience_years })}</strong>
            ) : (
              <span className="pro-stat-empty">{tx('Not specified')}</span>
            )}
          </div>
          <small>{tx('Experience')}</small>
        </div>
      </section>

      <div className="pro-sections-stack">
        <Surface className="pro-detail-section">
          <h3><UserRound size={17} /> {tx('About Professional')}</h3>
          <p className="pro-bio-text">
            {profile.bio?.trim()
              ? profile.bio
              : tx('No bio provided yet.')}
          </p>
          {(profile.location || profile.working_hours) && (
            <div className="pro-meta-chips">
              {profile.location && <span>{tx('Service Area')}: <b>{profile.location}</b></span>}
              {profile.working_hours && <span>{tx('Working hours')}: <b>{profile.working_hours}</b></span>}
            </div>
          )}
        </Surface>

        <Surface className="pro-detail-section">
          <h3><BriefcaseBusiness size={17} /> {tx('Services Offered')}</h3>
          {profile.categories.length > 0 && (
            <div className="pro-category-pills">
              {profile.categories.map((cat) => (
                <span className="pro-category-pill" key={cat}>{tx(cat)}</span>
              ))}
            </div>
          )}
          {skillTags.length > 0 && (
            <p className="pro-skills-line">
              <small>{tx('Specialties')}:</small> {skillTags.join(' · ')}
            </p>
          )}
          {profile.services.length > 0 ? (
            <ul className="pro-services-list">
              {profile.services.map((service) => (
                <li key={service.id}>
                  <button type="button" className="pro-service-item" onClick={() => navigate(`/service/${service.id}`)}>
                    <span>
                      <b>{tx(service.name)}</b>
                      <small>{tx(service.category)}</small>
                    </span>
                    <strong>₹{service.base_price.toLocaleString('en-IN')}</strong>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="pro-empty-copy">{tx('No active services listed yet.')}</p>
          )}
        </Surface>

        <Surface className="pro-detail-section">
          <div data-testid="pro-verification-details">
            <h3><Award size={17} /> {tx('Verification Details')}</h3>
            <dl className="pro-verification-list">
              <div>
                <dt>{tx('Background Verification')}</dt>
                <dd>
                  {profile.background_verified ? (
                    <span className="pro-check-status is-verified"><CheckCircle2 size={14} /> {tx('Verified')}</span>
                  ) : (
                    <Status value={profile.verification_status === 'Pending' ? 'pending' : 'unverified'} />
                  )}
                </dd>
              </div>
              <div>
                <dt>{tx('ID Verification')}</dt>
                <dd>
                  {profile.id_verified ? (
                    <span className="pro-check-status is-verified"><CheckCircle2 size={14} /> {tx('Verified')}</span>
                  ) : (
                    <Status value={profile.verification_status === 'Pending' ? 'pending' : 'unverified'} />
                  )}
                </dd>
              </div>
              <div>
                <dt>{tx('Admin Approval')}</dt>
                <dd>
                  <Status value={profile.admin_approved ? 'Approved' : profile.verification_status || 'Pending'} />
                </dd>
              </div>
            </dl>
          </div>
        </Surface>

        <Surface className="pro-detail-section">
          <div data-testid="pro-customer-reviews">
            <h3><Star size={17} /> {tx('Customer Reviews')}</h3>
            {profile.reviews.length === 0 ? (
              <p className="pro-empty-copy">{tx('No customer reviews yet.')}</p>
            ) : (
              <ul className="pro-reviews-list">
                {profile.reviews.map((item) => (
                  <li key={item.id} className="pro-review-item">
                    <div className="pro-review-top">
                      <b>{item.reviewer_name}</b>
                      <span className="pro-review-stars" aria-label={tx('{{rating}} out of 5 stars', { rating: item.rating })}>
                        <Star size={13} fill="currentColor" aria-hidden="true" /> {item.rating.toFixed(1)}
                      </span>
                    </div>
                    {item.comment && <p>{item.comment}</p>}
                    <small>{formatReviewDate(item.created_at, i18n.language)}</small>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </Surface>
      </div>
    </div>
  );
}
