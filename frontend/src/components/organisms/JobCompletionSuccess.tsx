import { useEffect, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ArrowRight, Check, FileText, LayoutDashboard } from 'lucide-react';
import { api } from '../../services/api';
import { useAuthStore } from '../../features/auth/auth-store';
import { Button, Status, Surface } from '../ui/primitives';
import i18n, { tx } from '../../i18n';
import type { Booking } from '../../features/types';

function formatCompletionDate(iso: string | null, lang: string) {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '—';
  return parsed.toLocaleDateString(lang === 'en' ? 'en-GB' : lang, {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  });
}

function formatCompletionTime(iso: string | null) {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '—';
  return parsed
    .toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', hour12: true })
    .replace(/\b(am|pm)\b/i, (match) => match.toUpperCase());
}

export function JobCompletionSuccess() {
  useTranslation();
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const { user } = useAuthStore();
  const initialBooking = (location.state as { booking?: Booking } | null)?.booking ?? null;
  const [booking, setBooking] = useState<Booking | null>(initialBooking);
  const [loading, setLoading] = useState(!initialBooking);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!id) return;
    let active = true;
    const loadBooking = async () => {
      try {
        const result = await api<Booking>(`/bookings/${encodeURIComponent(id)}`);
        if (!active) return;
        setBooking(result);
        setError('');
      } catch (cause) {
        if (!active) return;
        setError(cause instanceof Error ? cause.message : tx('Could not load completed booking details.'));
      } finally {
        if (active) setLoading(false);
      }
    };
    void loadBooking();
    const timer = window.setInterval(() => {
      void loadBooking();
    }, 6000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [id]);

  useEffect(() => {
    if (!user || !id) return;
    if (user.role !== 'worker') {
      navigate(`/booking/${encodeURIComponent(id)}`, { replace: true });
      return;
    }
    if (!booking) return;
    if (!['completed', 'closed'].includes(booking.status)) {
      navigate(`/booking/${encodeURIComponent(id)}`, { replace: true });
      return;
    }
    if (booking.worker_id && booking.worker_id !== user.id) {
      navigate('/', { replace: true });
    }
  }, [booking, id, navigate, user]);

  if (loading && !booking) {
    return (
      <div className="screen-stack job-completion-screen" role="status" aria-live="polite">
        <Surface className="job-completion-loading">
          <h1>{tx('Loading completed job summary…')}</h1>
          <p>{tx('Fetching confirmed booking details.')}</p>
        </Surface>
      </div>
    );
  }

  if (error && !booking) {
    return (
      <div className="screen-stack job-completion-screen">
        <Surface className="job-completion-loading">
          <h1>{tx('Job summary unavailable')}</h1>
          <p role="alert">{error}</p>
          <div className="job-completion-actions">
            <Button type="button" onClick={() => navigate('/')}>{tx('Back to Dashboard')}</Button>
          </div>
        </Surface>
      </div>
    );
  }

  if (!booking || !['completed', 'closed'].includes(booking.status)) {
    return null;
  }

  const eventsReversed = booking.events ? [...booking.events].reverse() : [];
  const completionEvent =
    eventsReversed.find((event) => event.to_status === 'completed')
    || eventsReversed.find((event) => event.to_status === 'closed');
  const completedIso = booking.completed_at || completionEvent?.created_at || null;

  const effectivePaymentStatus = booking.payment_status || 'not_initiated';
  const isPaid = ['paid', 'partially_refunded', 'refunded'].includes(effectivePaymentStatus);
  const paymentStatusBadgeKey = isPaid
    ? 'paid'
    : effectivePaymentStatus === 'processing'
      ? 'payment_processing'
      : 'payment_pending';
  const paymentStatusText = isPaid
    ? tx('Paid')
    : effectivePaymentStatus === 'processing'
      ? tx('Payment Processing')
      : tx('Payment Pending');

  const invoiceGenerated = isPaid && booking.invoice_status === 'generated' && Boolean(booking.invoice_number);

  const handleBackToDashboard = () => {
    void queryClient.invalidateQueries({ queryKey: ['worker-dashboard'] });
    void queryClient.invalidateQueries({ queryKey: ['bookings'] });
    navigate('/');
  };

  const handleViewJobDetails = () => {
    navigate(`/booking/${encodeURIComponent(booking.id)}`);
  };

  return (
    <div className="screen-stack job-completion-screen" data-testid="job-completion-success">
      <div className="job-completion-hero">
        <div className="job-completion-badge-wrap" aria-hidden="true">
          <div className="job-completion-check-ring">
            <div className="job-completion-check-core">
              <Check size={38} strokeWidth={2.75} />
            </div>
          </div>
        </div>
        <Status value="completed" />
        <h1>{tx('Job Completed Successfully!')}</h1>
        <p>{tx('The service has been successfully completed. Job details have been updated.')}</p>
      </div>

      <Surface className="job-completion-summary" aria-label={tx('Completed job summary')}>
        <dl className="job-completion-summary-grid">
          <div className="job-completion-row">
            <dt>{tx('Job ID')}</dt>
            <dd><strong>{booking.code || booking.id}</strong></dd>
          </div>
          <div className="job-completion-row">
            <dt>{tx('Customer Name')}</dt>
            <dd>{booking.customer_details?.name || booking.customer || tx('Customer')}</dd>
          </div>
          <div className="job-completion-row">
            <dt>{tx('Service Type')}</dt>
            <dd>{booking.service}</dd>
          </div>
          <div className="job-completion-row">
            <dt>{tx('Completion Date')}</dt>
            <dd>{formatCompletionDate(completedIso, i18n.language)}</dd>
          </div>
          <div className="job-completion-row">
            <dt>{tx('Completion Time')}</dt>
            <dd>{formatCompletionTime(completedIso)}</dd>
          </div>
          <div className="job-completion-row">
            <dt>{tx('Payment Status')}</dt>
            <dd>
              <span className={`status status-${paymentStatusBadgeKey.replaceAll('_', '-')}`} data-testid="completion-payment-status">
                {paymentStatusText}
              </span>
            </dd>
          </div>
          {invoiceGenerated && booking.invoice_number && (
            <div className="job-completion-row" data-testid="completion-invoice-row">
              <dt>{tx('Invoice Number')}</dt>
              <dd><strong>{booking.invoice_number}</strong></dd>
            </div>
          )}
        </dl>
      </Surface>

      <div className="job-completion-actions">
        <Button type="button" className="job-completion-btn" onClick={handleBackToDashboard}>
          <LayoutDashboard size={18} />
          <span>{tx('Back to Dashboard')}</span>
        </Button>
        <Button type="button" kind="secondary" className="job-completion-btn" onClick={handleViewJobDetails}>
          <FileText size={18} />
          <span>{tx('View Job Details')}</span>
          <ArrowRight size={16} />
        </Button>
      </div>
    </div>
  );
}
