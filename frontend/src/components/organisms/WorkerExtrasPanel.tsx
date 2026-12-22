import { useEffect, useRef, useState } from 'react';
import { Banknote } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { api } from '../../services/api';
import { Button, Status, Surface } from '../ui/primitives';
import { tx } from '../../i18n';
import { useUiStore, type PaymentPeriod } from '../../features/ui/ui-store';
import type { Booking } from '../../features/types';

interface PayoutItem {
  id: string;
  gross_amount: number;
  commission_rate: number;
  commission_amount: number;
  net_amount: number;
  period_label: string;
  status: string;
  reference_note: string;
  created_at: string;
}

interface PayoutSummary {
  period?: PaymentPeriod;
  period_earnings?: number;
  gross_earnings: number;
  today_earnings: number;
  weekly_earnings: number;
  monthly_earnings: number;
  commission_rate: number;
  commission_amount: number;
  net_earnings: number;
  paid_out_or_requested: number;
  eligible_for_payout: number;
  all_time_eligible_for_payout?: number;
  period_paid_jobs_count?: number;
}

const PERIOD_OPTIONS: Array<{ key: PaymentPeriod; label: string }> = [
  { key: 'today', label: 'Today' },
  { key: 'week', label: 'This Week' },
  { key: 'month', label: 'This Month' },
];

const money = (amount: number) => `₹${amount.toLocaleString('en-IN')}`;

function getPeriodRange(period: PaymentPeriod, referenceDate = new Date()) {
  const start = new Date(referenceDate.getFullYear(), referenceDate.getMonth(), referenceDate.getDate());
  let end: Date;
  if (period === 'today') {
    end = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 1);
  } else if (period === 'week') {
    const daysSinceMonday = (start.getDay() + 6) % 7;
    start.setDate(start.getDate() - daysSinceMonday);
    end = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 7);
  } else {
    start.setDate(1);
    end = new Date(start.getFullYear(), start.getMonth() + 1, 1);
  }
  return { start, end };
}

export function WorkerExtrasPanel({ jobs = [] }: { jobs?: Booking[] }) {
  useTranslation();
  const [summary, setSummary] = useState<PayoutSummary | null>(null);
  const [payouts, setPayouts] = useState<PayoutItem[]>([]);
  const [loading, setLoading] = useState(true);
  const period = useUiStore((state) => state.paymentPeriod);
  const setPeriod = useUiStore((state) => state.setPaymentPeriod);
  const requestVersionRef = useRef(0);

  const completedJobsCount = jobs.filter((job) => ['completed', 'closed'].includes(job.status)).length;
  const paidJobsCount = jobs.filter((job) => job.payment_status === 'paid').length;

  useEffect(() => {
    let active = true;
    const version = ++requestVersionRef.current;
    const controller = new AbortController();
    setLoading(true);
    api<{ summary: PayoutSummary; payouts: PayoutItem[] }>(
      `/worker/payouts?period=${encodeURIComponent(period)}`,
      { signal: controller.signal },
    )
      .then((res) => {
        if (!active || version !== requestVersionRef.current) return;
        setSummary(res.summary);
        setPayouts(res.payouts || []);
      })
      .catch((cause) => {
        if (!active || version !== requestVersionRef.current) return;
        if (cause instanceof DOMException && cause.name === 'AbortError') return;
        setSummary(null);
      })
      .finally(() => {
        if (active && version === requestVersionRef.current) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [period, jobs.length, completedJobsCount, paidJobsCount]);

  const now = new Date();
  const { start, end } = getPeriodRange(period, now);

  const completedJobsWithPayment = jobs.filter((job) => ['completed', 'closed'].includes(job.status));
  const paidJobs = completedJobsWithPayment.filter((job) => {
    const timestamp = job.payment_confirmed_at || job.completed_at || job.date;
    const jobDate = new Date(timestamp);
    return job.payment_status === 'paid' && !Number.isNaN(jobDate.getTime()) && jobDate >= start && jobDate < end;
  });

  const fallbackGross = paidJobs.reduce((sum, job) => sum + job.amount, 0);
  const commissionRate = summary?.commission_rate ?? 10;
  const fallbackCommission = Math.round(fallbackGross * (commissionRate / 100) * 100) / 100;
  const fallbackNet = Math.max(0, Math.round((fallbackGross - fallbackCommission) * 100) / 100);

  const periodVerifiedEarnings = summary?.period_earnings ?? (
    summary
      ? (period === 'today' ? summary.today_earnings : period === 'week' ? summary.weekly_earnings : summary.monthly_earnings)
      : fallbackGross
  );
  const periodCommission = summary ? summary.commission_amount : fallbackCommission;
  const periodNet = summary ? summary.net_earnings : fallbackNet;
  const periodEligible = summary ? summary.eligible_for_payout : fallbackNet;
  const displayedPaidJobsCount = summary?.period_paid_jobs_count ?? paidJobs.length;

  const downloadReport = () => {
    const escape = (value: string | number) => `"${String(value).replaceAll('"', '""')}"`;
    const lines = [
      ['Booking', 'Date', 'Service', 'Amount INR', 'Payment status'].map(escape).join(','),
      ...paidJobs.map((job) => [
        job.code,
        new Date(job.payment_confirmed_at || job.date).toISOString(),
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

  return (
    <section className="worker-payments-section" aria-label={tx('Payments')}>
      <Surface className="worker-payout-panel worker-earnings-report">
        <div className="section-header report-heading">
          <div>
            <h2><Banknote size={18} /> {tx('Payments')}</h2>
            <p>{tx('Only customer-confirmed or provider-verified payments are included.')}</p>
          </div>
          <div className="report-heading-total">
            <b data-testid="worker-period-total">{money(periodVerifiedEarnings)}</b>
            {loading && <small className="payments-updating-note" role="status">{tx('Updating…')}</small>}
          </div>
        </div>

        <div className="payments-period-toggle" role="group" aria-label={tx('Payment summary period')}>
          {PERIOD_OPTIONS.map((option) => (
            <button
              key={option.key}
              type="button"
              className={period === option.key ? 'selected' : ''}
              aria-pressed={period === option.key}
              onClick={() => setPeriod(option.key)}
            >
              {tx(option.label)}
            </button>
          ))}
        </div>

        <div className={`earnings-mini-grid ${loading ? 'is-loading' : ''}`} aria-busy={loading}>
          <div data-testid="metric-verified-earnings">
            <small>{tx('Total Verified Earnings')}</small>
            <b>{money(periodVerifiedEarnings)}</b>
          </div>
          <div data-testid="metric-platform-commission">
            <small>{tx('Platform Commission')} ({commissionRate}%)</small>
            <b>-{money(periodCommission)}</b>
          </div>
          <div data-testid="metric-net-earnings">
            <small>{tx('Net Verified Earnings')}</small>
            <b>{money(periodNet)}</b>
          </div>
          <div data-testid="metric-eligible-payout">
            <small>{tx('Eligible for Payout')}</small>
            <b>{money(periodEligible)}</b>
          </div>
        </div>

        <div className="report-controls">
          <small data-testid="period-paid-jobs-count">{tx('{{count}} paid jobs', { count: displayedPaidJobsCount })}</small>
          <Button kind="secondary" onClick={downloadReport}>{tx('Download CSV')}</Button>
        </div>

        {!loading && completedJobsWithPayment.length === 0 && payouts.length === 0 ? (
          <div className="worker-payments-empty" role="status">
            <strong>{tx('No payment records yet')}</strong>
            <small>{tx('Payments for completed service bookings will appear here.')}</small>
          </div>
        ) : (
          <ul className="refund-history">
            {completedJobsWithPayment.map((job) => (
              <li key={job.id}>
                <span>
                  <b>{job.service} · {money(job.amount)}</b>
                  <small>{job.code} · {new Date(job.payment_confirmed_at || job.date).toLocaleDateString('en-IN', { dateStyle: 'medium' })}</small>
                </span>
                <Status value={job.payment_status || 'unpaid'} />
              </li>
            ))}
            {payouts.map((p) => (
              <li key={p.id}>
                <span>
                  <b>{money(p.net_amount)} net</b>
                  <small>{p.period_label} · Gross {money(p.gross_amount)} · Commission {money(p.commission_amount)} · {new Date(p.created_at).toLocaleDateString('en-IN', { dateStyle: 'medium' })}</small>
                </span>
                <Status value={p.status} />
              </li>
            ))}
          </ul>
        )}
      </Surface>
    </section>
  );
}
