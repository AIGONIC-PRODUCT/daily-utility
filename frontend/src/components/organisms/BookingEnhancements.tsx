import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import { AlertTriangle, Camera, CheckCircle2, KeyRound, MessageSquare, Send } from 'lucide-react';
import { toast } from 'sonner';
import { API_URL, api, getAccessToken } from '../../services/api';
import { Button, Input, Status, Surface } from '../ui/primitives';
import { tx } from '../../i18n';
import type { Booking, User } from '../../features/types';

interface BookingMessageItem {
  id: string;
  booking_id?: string;
  sender_id: string;
  sender_name: string;
  sender_role: string;
  message: string;
  read_at?: string | null;
  is_unread?: boolean;
  created_at: string;
}

export function BookingEnhancements({
  booking,
  user,
  onUpdated,
  onBookingUpdated,
  messageSignal = 0,
  chatFocusSignal = 0,
  onUnreadCountChange,
  section = 'all',
}: {
  booking: Booking;
  user?: User | null;
  onUpdated: () => Promise<void>;
  onBookingUpdated?: (updated: Booking) => void;
  messageSignal?: number;
  chatFocusSignal?: number;
  onUnreadCountChange?: (count: number) => void;
  section?: 'all' | 'verification' | 'bottom';
}) {
  const includeVerification = section === 'all' || section === 'verification';
  const includeBottom = section === 'all' || section === 'bottom';
  const [arrivalOtpInput, setArrivalOtpInput] = useState('');
  const [completionOtpInput, setCompletionOtpInput] = useState('');
  const [otpBusy, setOtpBusy] = useState<'arrival' | 'completion' | ''>('');
  const [arrivalOtpError, setArrivalOtpError] = useState('');
  const [completionOtpError, setCompletionOtpError] = useState('');
  const otpSubmitLockRef = useRef(false);

  // Before / After Work Photos
  const [phase, setPhase] = useState<'before' | 'after'>('before');
  const [caption, setCaption] = useState('');
  const [materials, setMaterials] = useState('');
  const [photoBusy, setPhotoBusy] = useState(false);

  // Messages
  const [messages, setMessages] = useState<BookingMessageItem[]>([]);
  const [msgText, setMsgText] = useState('');
  const [msgBusy, setMsgBusy] = useState(false);
  const chatInputRef = useRef<HTMLInputElement>(null);
  const chatListRef = useRef<HTMLDivElement>(null);

  // Complaint / Dispute
  const [complaintOpen, setComplaintOpen] = useState(false);
  const [complaintKind, setComplaintKind] = useState<'complaint' | 'dispute'>('complaint');
  const [complaintDesc, setComplaintDesc] = useState('');
  const [complaintBusy, setComplaintBusy] = useState(false);

  const canChat = !['pending', 'assigned'].includes(booking.status) && Boolean(booking.worker_id || booking.worker_details || user?.role === 'agency');
  const canSendMessage = canChat && booking.status !== 'cancelled';

  const loadMessages = () => {
    if (!canChat) {
      setMessages([]);
      onUnreadCountChange?.(0);
      return;
    }
    api<BookingMessageItem[]>(`/bookings/${encodeURIComponent(booking.id)}/messages`)
      .then((rows) => {
        setMessages(rows);
        const unread = rows.filter((m) => m.is_unread).length;
        onUnreadCountChange?.(unread);
      })
      .catch(() => undefined);
  };

  const markMessagesRead = () => {
    if (!canChat) return;
    api<{ unread_count: number }>(`/bookings/${encodeURIComponent(booking.id)}/messages/read`, { method: 'POST' })
      .then(() => {
        setMessages((prev) => prev.map((m) => ({ ...m, is_unread: false })));
        onUnreadCountChange?.(0);
      })
      .catch(() => undefined);
  };

  useEffect(() => {
    setArrivalOtpInput('');
    setCompletionOtpInput('');
    setArrivalOtpError('');
    setCompletionOtpError('');
  }, [booking.id]);

  useEffect(() => {
    if (includeBottom && getAccessToken()) loadMessages();
  }, [booking.id, booking.status, booking.worker_id, messageSignal, includeBottom]);

  useEffect(() => {
    if (!includeBottom || !getAccessToken() || !canChat) return undefined;
    const timer = window.setInterval(() => {
      loadMessages();
    }, 4000);
    return () => window.clearInterval(timer);
  }, [booking.id, booking.status, booking.worker_id, canChat, includeBottom]);

  useEffect(() => {
    if (includeBottom && chatFocusSignal > 0 && canChat) {
      chatInputRef.current?.focus();
      markMessagesRead();
    }
  }, [chatFocusSignal, canChat, includeBottom]);

  useEffect(() => {
    if (chatListRef.current) {
      chatListRef.current.scrollTop = chatListRef.current.scrollHeight;
    }
  }, [messages.length]);

  const verifyArrivalOtp = async (e: FormEvent) => {
    e.preventDefault();
    if (otpBusy || otpSubmitLockRef.current) return;
    const code = arrivalOtpInput.replace(/\D/g, '').trim();
    if (!/^\d{4}$/.test(code)) {
      setArrivalOtpError('Enter the exact 4-digit numeric Arrival OTP from the customer.');
      return;
    }
    otpSubmitLockRef.current = true;
    setOtpBusy('arrival');
    setArrivalOtpError('');
    try {
      const updated = await api<Booking>(`/bookings/${encodeURIComponent(booking.id)}/verify-otp`, {
        method: 'POST',
        body: { otp: code, kind: 'booking' },
      });
      if (!updated || updated.status !== 'in_progress' || (!updated.booking_otp_verified && !updated.verified)) {
        throw new Error(updated?.message || 'Booking status did not update to In Progress. Please refresh and try again.');
      }
      setArrivalOtpInput('');
      onBookingUpdated?.(updated);
      try {
        await onUpdated();
      } catch {
        // Keep the confirmed booking state returned by verify-otp if background refresh fails transiently.
      }
      toast.success(updated.message || tx('Arrival OTP verified. Service is now In Progress.'));
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : tx('Invalid Arrival OTP.');
      setArrivalOtpError(message);
      toast.error(message);
    } finally {
      otpSubmitLockRef.current = false;
      setOtpBusy('');
    }
  };

  const verifyCompletionOtp = async (e: FormEvent) => {
    e.preventDefault();
    if (otpBusy || otpSubmitLockRef.current) return;
    const code = completionOtpInput.replace(/\D/g, '').trim();
    if (!/^\d{4}$/.test(code)) {
      setCompletionOtpError('Enter the exact 4-digit numeric Completion OTP from the customer.');
      return;
    }
    otpSubmitLockRef.current = true;
    setOtpBusy('completion');
    setCompletionOtpError('');
    try {
      const updated = await api<Booking>(`/bookings/${encodeURIComponent(booking.id)}/verify-otp`, {
        method: 'POST',
        body: { otp: code, kind: 'completion' },
      });
      if (!updated || updated.status !== 'completed' || (!updated.completion_otp_verified && !updated.verified)) {
        throw new Error(updated?.message || 'Booking status did not update to Completed. Please refresh and try again.');
      }
      setCompletionOtpInput('');
      onBookingUpdated?.(updated);
      try {
        await onUpdated();
      } catch {
        // Keep the confirmed booking state returned by verify-otp if background refresh fails transiently.
      }
      toast.success(updated.message || tx('Job completed with Completion OTP verification.'));
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : tx('Invalid Completion OTP.');
      setCompletionOtpError(message);
      toast.error(message);
    } finally {
      otpSubmitLockRef.current = false;
      setOtpBusy('');
    }
  };

  const uploadWorkPhoto = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setPhotoBusy(true);
    try {
      const form = new FormData();
      form.append('phase', phase);
      form.append('caption', caption);
      form.append('materials_used', materials);
      form.append('file', file);
      const res = await fetch(`${API_URL}/bookings/${encodeURIComponent(booking.id)}/work-photos`, {
        method: 'POST',
        credentials: 'include',
        headers: { Authorization: `Bearer ${getAccessToken()}` },
        body: form,
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Could not upload work photo.');
      }
      setCaption('');
      setMaterials('');
      await onUpdated();
      toast.success(`${phase === 'before' ? 'Before' : 'After'} work photo uploaded.`);
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Upload failed.');
    } finally {
      setPhotoBusy(false);
      e.target.value = '';
    }
  };

  const sendMessage = async (e: FormEvent) => {
    e.preventDefault();
    if (!msgText.trim()) return;
    setMsgBusy(true);
    try {
      await api(`/bookings/${encodeURIComponent(booking.id)}/messages`, {
        method: 'POST',
        body: { message: msgText.trim() },
      });
      setMsgText('');
      loadMessages();
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not send message.');
    } finally {
      setMsgBusy(false);
    }
  };

  const submitComplaint = async (e: FormEvent) => {
    e.preventDefault();
    setComplaintBusy(true);
    try {
      await api('/complaints', {
        method: 'POST',
        body: {
          booking_id: booking.id,
          kind: complaintKind,
          category: complaintKind === 'dispute' ? 'Billing & Work' : 'Service quality',
          severity: 'medium',
          description: complaintDesc.trim(),
        },
      });
      setComplaintDesc('');
      setComplaintOpen(false);
      toast.success('Report submitted to Daily Utility support & agency team.');
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not submit report.');
    } finally {
      setComplaintBusy(false);
    }
  };

  const reportNoShow = async () => {
    try {
      await api(`/bookings/${encodeURIComponent(booking.id)}/no-show`, {
        method: 'POST',
        body: { reason: `${user?.role || 'User'} reported no-show` },
      });
      await onUpdated();
      toast.info('No-show logged and agency notified.');
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : 'Could not log no-show.');
    }
  };

  const beforePhotos = (booking.work_photos || []).filter((p) => p.phase === 'before');
  const afterPhotos = (booking.work_photos || []).filter((p) => p.phase === 'after');
  const apiOrigin = API_URL.replace(/\/api$/, '');

  const isAssignedWorker = user?.role === 'worker' && (!booking.worker_id || booking.worker_id === user.id);
  const showWorkerArrivalSection = isAssignedWorker && (
    booking.status === 'arrived' || Boolean(booking.booking_otp_verified)
  );
  const showWorkerCompletionSection = isAssignedWorker && (
    booking.status === 'in_progress' || Boolean(booking.completion_otp_verified)
  );
  const showCustomerArrivalSection = (user?.role === 'customer' || user?.role === 'agency') && (
    Boolean(booking.booking_otp) || Boolean(booking.booking_otp_verified)
  );
  const showSecurityCard = Boolean(
    showCustomerArrivalSection
    || showWorkerArrivalSection
    || showWorkerCompletionSection,
  );
  const showGalleryCard = Boolean(user?.role === 'worker' || beforePhotos.length > 0 || afterPhotos.length > 0);
  const showChatCard = Boolean(getAccessToken() && (canChat || messages.length > 0));
  const showSafetyCard = Boolean(getAccessToken());

  const renderVerification = includeVerification && showSecurityCard;
  const renderBottom = includeBottom && (showGalleryCard || showChatCard || showSafetyCard);
  if (!renderVerification && !renderBottom) return null;

  return (
    <div className="booking-enhancements-stack">
      {renderVerification && (
        <Surface className="otp-trust-card" aria-label={tx('Arrival Verification')}>
          <div className="section-header">
            <div>
              <span className="eyebrow">{tx('TRUST & VERIFICATION')}</span>
              <h2><KeyRound size={17} /> {tx(showWorkerArrivalSection ? 'Arrival Verification' : 'Booking security codes')}</h2>
            </div>
            {(isAssignedWorker && showWorkerArrivalSection) && (
              <Status value={booking.booking_otp_verified ? 'verified' : 'pending'} />
            )}
          </div>
          {showCustomerArrivalSection && (
            <div className="otp-codes-grid">
              <div className="otp-code-card">
                <div className="otp-code-header">
                  <small>{tx('Arrival OTP')}</small>
                  <Status value={booking.booking_otp_verified ? 'verified' : 'pending'} />
                </div>
                {booking.booking_otp_verified ? (
                  <p className="otp-verified-note" role="status">
                    <CheckCircle2 size={15} /> {tx('Arrival OTP: Verified')}
                  </p>
                ) : (
                  <>
                    <strong>{booking.booking_otp}</strong>
                    <small className="otp-code-hint">
                      {tx('Share this code with the worker when they arrive at your location.')}
                    </small>
                  </>
                )}
              </div>
            </div>
          )}
          {isAssignedWorker && booking.status === 'arrived' && !booking.booking_otp_verified && (
            <div className="otp-worker-block">
              <p className="otp-code-hint">
                {tx('Enter the 4-digit Arrival OTP provided by the customer to confirm your arrival and start the service.')}
              </p>
              <form className="otp-verify-form" onSubmit={(e) => void verifyArrivalOtp(e)}>
                <Input
                  label="Arrival OTP"
                  inputMode="numeric"
                  pattern="\d{4}"
                  maxLength={4}
                  placeholder="4-digit code"
                  value={arrivalOtpInput}
                  onChange={(e) => {
                    setArrivalOtpInput(e.target.value.replace(/\D/g, '').slice(0, 4));
                    if (arrivalOtpError) setArrivalOtpError('');
                  }}
                  error={arrivalOtpError || undefined}
                  disabled={otpBusy !== ''}
                  required
                />
                <Button type="submit" disabled={otpBusy !== ''}>
                  {otpBusy === 'arrival' ? tx('Verifying…') : tx('Verify OTP')}
                </Button>
              </form>
            </div>
          )}
          {isAssignedWorker && booking.booking_otp_verified && (
            <p className="otp-verified-note" role="status">
              <CheckCircle2 size={15} /> {tx('Arrival OTP: Verified')}
            </p>
          )}
          {isAssignedWorker && booking.status === 'in_progress' && !booking.completion_otp_verified && (
            <div className="otp-worker-block" style={{ marginTop: 14 }}>
              <p className="otp-code-hint">
                {tx('Once the service is finished, verify the customer’s 4-digit Completion OTP to complete the job.')}
              </p>
              <form className="otp-verify-form" onSubmit={(e) => void verifyCompletionOtp(e)}>
                <Input
                  label="Customer Completion OTP"
                  inputMode="numeric"
                  pattern="\d{4}"
                  maxLength={4}
                  placeholder="4-digit code"
                  value={completionOtpInput}
                  onChange={(e) => {
                    setCompletionOtpInput(e.target.value.replace(/\D/g, '').slice(0, 4));
                    if (completionOtpError) setCompletionOtpError('');
                  }}
                  error={completionOtpError || undefined}
                  disabled={otpBusy !== ''}
                  required
                />
                <Button type="submit" disabled={otpBusy !== ''}>
                  {otpBusy === 'completion' ? tx('Verifying…') : tx('Verify & complete job')}
                </Button>
              </form>
            </div>
          )}
          {isAssignedWorker && booking.completion_otp_verified && (
            <p className="otp-verified-note" role="status">
              <CheckCircle2 size={15} /> {tx('Completion OTP verified.')}
            </p>
          )}
        </Surface>
      )}

      {includeBottom && showGalleryCard && (
        <Surface className="work-gallery-card">
          <span className="eyebrow">{tx('WORK DOCUMENTATION')}</span>
          <h2><Camera size={17} /> {tx('Before & After work gallery')}</h2>
          {user?.role === 'worker' && ['arrived', 'in_progress', 'completed'].includes(booking.status) && (
            <div className="gallery-upload-box">
              <div className="booking-mode-toggle">
                <button type="button" className={phase === 'before' ? 'selected' : ''} onClick={() => setPhase('before')}>{tx('Before work')}</button>
                <button type="button" className={phase === 'after' ? 'selected' : ''} onClick={() => setPhase('after')}>{tx('After work')}</button>
              </div>
              <div className="profile-edit-grid">
                <Input label="Work description" placeholder="Describe condition or fix" value={caption} onChange={(e) => setCaption(e.target.value)} />
                <Input label="Materials used" placeholder="e.g., 1x PVC elbow, sealant tape" value={materials} onChange={(e) => setMaterials(e.target.value)} />
              </div>
              <label className="document-upload">
                <span>{photoBusy ? tx('Uploading photo…') : tx(`Upload ${phase} photo (JPG, PNG, WebP)`)}</span>
                <input type="file" accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp" disabled={photoBusy} onChange={(e) => void uploadWorkPhoto(e)} />
              </label>
            </div>
          )}

          {(beforePhotos.length > 0 || afterPhotos.length > 0) && (
            <div className="before-after-grid">
              <div>
                <h3>{tx('Before')}</h3>
                {beforePhotos.length === 0 ? <small>{tx('No before photos yet.')}</small> : beforePhotos.map((p) => (
                  <figure className="work-photo-item" key={p.id}>
                    <img src={p.url.startsWith('/api') ? `${apiOrigin}${p.url}` : p.url} alt={p.caption || 'Before work'} loading="lazy" />
                    <figcaption><b>{p.caption || tx('Before service')}</b>{p.materials_used && <small>{tx('Materials')}: {p.materials_used}</small>}</figcaption>
                  </figure>
                ))}
              </div>
              <div>
                <h3>{tx('After')}</h3>
                {afterPhotos.length === 0 ? <small>{tx('No after photos yet.')}</small> : afterPhotos.map((p) => (
                  <figure className="work-photo-item" key={p.id}>
                    <img src={p.url.startsWith('/api') ? `${apiOrigin}${p.url}` : p.url} alt={p.caption || 'After work'} loading="lazy" />
                    <figcaption><b>{p.caption || tx('After service')}</b>{p.materials_used && <small>{tx('Materials')}: {p.materials_used}</small>}</figcaption>
                  </figure>
                ))}
              </div>
            </div>
          )}
        </Surface>
      )}

      {includeBottom && showChatCard && (
        <div id="booking-chat">
        <Surface className="booking-chat-card">
          <div className="section-header">
            <div>
              <span className="eyebrow">{tx('SECURE COMMUNICATION')}</span>
              <h2><MessageSquare size={17} /> {user?.role === 'worker' ? tx('Customer messages') : tx('Booking messages')}</h2>
            </div>
            {messages.some((m) => m.is_unread) && (
              <span className="chat-unread-pill" role="status">
                {messages.filter((m) => m.is_unread).length} {tx('unread')}
              </span>
            )}
          </div>
          <div className="booking-messages-list" ref={chatListRef} aria-live="polite">
            {messages.length === 0 ? <small>{tx('No messages yet. Coordinate arrival or access details safely here.')}</small> : messages.map((m) => (
              <div className={`booking-msg-row ${m.sender_id === user?.id ? 'mine' : ''}`} key={m.id}>
                <div className="booking-msg-meta">
                  <b>{m.sender_name} <small>({tx(m.sender_role)})</small></b>
                  <time dateTime={m.created_at}>{new Date(m.created_at).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}</time>
                </div>
                <p>{m.message}</p>
              </div>
            ))}
          </div>
          {canSendMessage ? (
            <form className="chat-compose" onSubmit={(e) => void sendMessage(e)}>
              <input
                ref={chatInputRef}
                aria-label={tx('Write a message…')}
                placeholder={tx('Write a message…')}
                value={msgText}
                onFocus={markMessagesRead}
                onChange={(e) => setMsgText(e.target.value)}
                disabled={msgBusy}
              />
              <Button type="submit" kind="quiet" aria-label={tx('Send message')} disabled={msgBusy}><Send size={16} /></Button>
            </form>
          ) : (
            <small className="payment-choice-note" role="status">
              {booking.status === 'cancelled'
                ? tx('New messages are disabled because this booking was cancelled.')
                : tx('Chat opens once a worker accepts this booking.')}
            </small>
          )}
        </Surface>
        </div>
      )}

      {includeBottom && showSafetyCard && (
        <Surface className="booking-safety-actions">
          <div className="profile-edit-actions">
            {['assigned', 'accepted', 'on_the_way', 'arrived'].includes(booking.status) && (
              <Button kind="secondary" type="button" onClick={() => void reportNoShow()}>
                <AlertTriangle size={15} /> {tx('Report no-show')}
              </Button>
            )}
            <Button kind="secondary" type="button" onClick={() => setComplaintOpen((v) => !v)}>
              {tx(complaintOpen ? 'Close report form' : 'Report issue / raise dispute')}
            </Button>
          </div>
          {complaintOpen && (
            <form className="sheet-form" style={{ marginTop: 14 }} onSubmit={(e) => void submitComplaint(e)}>
              <div className="booking-mode-toggle">
                <button type="button" className={complaintKind === 'complaint' ? 'selected' : ''} onClick={() => setComplaintKind('complaint')}>{tx('Service complaint')}</button>
                <button type="button" className={complaintKind === 'dispute' ? 'selected' : ''} onClick={() => setComplaintKind('dispute')}>{tx('Billing / job dispute')}</button>
              </div>
              <Input label="Describe the issue" required minLength={5} value={complaintDesc} onChange={(e) => setComplaintDesc(e.target.value)} placeholder="Provide details so our agency team can review quickly" />
              <Button type="submit" disabled={complaintBusy}>{complaintBusy ? tx('Submitting…') : tx('Submit report')}</Button>
            </form>
          )}
        </Surface>
      )}
    </div>
  );
}
