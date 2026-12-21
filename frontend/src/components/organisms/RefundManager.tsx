import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../services/api';
import { Button, Status } from '../ui/primitives';

type RefundRecord = {
  id: string;
  amount_paise: number;
  status: string;
  reason: string;
  created_at: string;
};

const formatINR = (paise: number) => new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
}).format(paise / 100);

export function RefundManager({ bookingId, invoiceTotal, onRefundChange }: {
  bookingId: string;
  invoiceTotal: number;
  onRefundChange: () => Promise<void>;
}) {
  const queryClient = useQueryClient();
  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState('');
  const [idempotencyKey, setIdempotencyKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const refundsQuery = useQuery({
    queryKey: ['payment-refunds', bookingId],
    queryFn: () => api<RefundRecord[]>(`/payments/${encodeURIComponent(bookingId)}/refunds`),
  });
  const refunds = refundsQuery.data || [];
  const alreadyRefundedOrPending = refunds
    .filter((refund) => refund.status !== 'failed')
    .reduce((total, refund) => total + refund.amount_paise, 0);
  const remainingPaise = Math.max(0, Math.round(invoiceTotal * 100) - alreadyRefundedOrPending);

  const submitRefund = async () => {
    const rupees = amount.trim() ? Number(amount) : null;
    const paise = rupees === null ? null : Math.round(rupees * 100);
    if (rupees !== null && (!Number.isFinite(rupees) || Math.abs(rupees * 100 - (paise || 0)) > 0.0001 || rupees < 1 || (paise || 0) > remainingPaise)) {
      setError('Enter an amount between ₹1.00 and the remaining refundable balance.');
      return;
    }
    if (!reason.trim()) {
      setError('Enter a reason for the refund.');
      return;
    }
    const key = idempotencyKey || window.crypto.randomUUID();
    setIdempotencyKey(key);
    setBusy(true);
    setError('');
    try {
      await api<RefundRecord>(`/payments/${encodeURIComponent(bookingId)}/refunds`, {
        method: 'POST',
        headers: { 'Idempotency-Key': key },
        body: { amount_paise: paise, reason: reason.trim() },
      });
      setIdempotencyKey('');
      setAmount('');
      setReason('');
      await queryClient.invalidateQueries({ queryKey: ['payment-refunds', bookingId] });
      await onRefundChange();
    } catch (cause) {
      setError(cause instanceof Error
        ? `${cause.message} If the request timed out, retry without changing the amount or reason.`
        : 'Could not submit the refund. Retry without changing the amount or reason.');
    } finally {
      setBusy(false);
    }
  };

  return <section className="refund-manager" aria-labelledby="refund-manager-title">
    <h3 id="refund-manager-title">Manage refunds</h3>
    <p>Refunds are initiated by the agency and processed through Razorpay. Remaining refundable: <b>{formatINR(remainingPaise)}</b>.</p>
    <label className="field">
      <span>Refund amount in INR (leave blank to refund the remaining balance)</span>
      <input type="number" min="1" max={(remainingPaise / 100).toFixed(2)} step="0.01" value={amount} onChange={(event) => { setAmount(event.target.value); setIdempotencyKey(''); }} />
    </label>
    <label className="field">
      <span>Reason</span>
      <input value={reason} maxLength={240} onChange={(event) => { setReason(event.target.value); setIdempotencyKey(''); }} />
    </label>
    <Button disabled={busy || remainingPaise < 100 || Boolean(refundsQuery.isLoading) || refunds.some((refund) => refund.status === 'pending')} onClick={() => void submitRefund()}>
      {busy ? 'Submitting refund…' : idempotencyKey ? 'Retry refund safely' : 'Submit refund'}
    </Button>
    {refunds.some((refund) => refund.status === 'pending') && <p role="status">A refund is awaiting provider confirmation. Wait for its status before starting another.</p>}
    {error && <p role="alert" className="form-error">{error}</p>}
    {refundsQuery.error && <p role="alert" className="form-error">{refundsQuery.error instanceof Error ? refundsQuery.error.message : 'Could not load refund history.'}</p>}
    {refunds.length > 0 && <ul className="refund-history">{refunds.map((refund) => <li key={refund.id}>
      <span><b>{formatINR(refund.amount_paise)}</b><small>{refund.reason} · {new Date(refund.created_at).toLocaleString()}</small></span>
      <Status value={refund.status}/>
    </li>)}</ul>}
  </section>;
}
