import { useEffect, useState } from 'react';
import { Banknote } from 'lucide-react';
import { api } from '../../services/api';
import { Button, Status, Surface } from '../ui/primitives';
import { tx } from '../../i18n';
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
  gross_earnings: number;
  today_earnings: number;
  weekly_earnings: number;
  monthly_earnings: number;
  commission_rate: number;
  commission_amount: number;
  net_earnings: number;
  paid_out_or_requested: number;
  eligible_for_payout: number;
}

const money = (amount: number) => `₹${amount.toLocaleString('en-IN')}`;

export function WorkerExtrasPanel({ jobs = [] }: { jobs?: Booking[] }) {
  const [summary, setSummary] = useState<PayoutSummary | null>(null);
  const [payouts, setPayouts] = useState<PayoutItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [period, setPeriod] = useState<'week' | 'month'>('week');

  const completedJobsCount = jobs.filter((job) => ['completed', 'closed'].includes(job.status)).length;
  const paidJobsCount = jobs.filter((job) => job.payment_status === 'paid').length;

  useEffect(() => {
    let active = true;
    api<{ summary: PayoutSummary; payouts: PayoutItem[] }>('/worker/payouts')
      .then((res) => {
        if (!active) return;
        setSummary(res.summary);
        setPayouts(res.payouts || []);
      })
      .catch(() => undefined)
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [jobs.length, completedJobsCount, paidJobsCount]);

  const now = new Date();
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (period === 'week') {
    const daysSinceMonday = (start.getDay() + 6) % 7;
    start.setDate(start.getDate() - daysSinceMonday);
  } else {
    start.setDate(1);
  }

  const completedJobsWithPayment = jobs.filter((job) => ['completed', 'closed'].includes(job.status));
  const paidJobs = completedJobsWithPayment.filter((job) => {
    const jobDate = new Date(job.date);
    return job.payment_status === 'paid' && jobDate >= start && jobDate <= now;
  });
  const periodTotal = paidJobs.reduce((sum, job) => sum + job.amount, 0);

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

  return (
    <section className="worker-payments-section" aria-label={tx('Payments')}>
      <Surface className="worker-payout-panel worker-earnings-report">
        <div className="section-header report-heading">
          <div>
            <h2><Banknote size={18} /> {tx('Payments')}</h2>
            <p>{tx('Only customer-confirmed or provider-verified payments are included.')}</p>
          </div>
          <b>{money(periodTotal)}</b>
        </div>

        {summary && (
          <div className="earnings-mini-grid">
            <div><small>{tx("Today's earnings")}</small><b>{money(summary.today_earnings)}</b></div>
            <div><small>{tx('This week')}</small><b>{money(summary.weekly_earnings)}</b></div>
            <div><small>{tx('This month')}</small><b>{money(summary.monthly_earnings)}</b></div>
            <div><small>{tx('Platform commission')} ({summary.commission_rate}%)</small><b>-{money(summary.commission_amount)}</b></div>
            <div><small>{tx('Net verified earnings')}</small><b>{money(summary.net_earnings)}</b></div>
            <div><small>{tx('Eligible for payout')}</small><b>{money(summary.eligible_for_payout)}</b></div>
          </div>
        )}

        <div className="report-controls" role="group" aria-label={tx('Earnings report period')}>
          <Button kind={period === 'week' ? 'primary' : 'secondary'} aria-pressed={period === 'week'} onClick={() => setPeriod('week')}>{tx('This week')}</Button>
          <Button kind={period === 'month' ? 'primary' : 'secondary'} aria-pressed={period === 'month'} onClick={() => setPeriod('month')}>{tx('This month')}</Button>
          <Button kind="secondary" onClick={downloadReport}>{tx('Download CSV')}</Button>
        </div>
        <small>{tx('{{count}} paid jobs', { count: paidJobs.length })}</small>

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
                  <small>{job.code} · {new Date(job.date).toLocaleDateString('en-IN', { dateStyle: 'medium' })}</small>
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
