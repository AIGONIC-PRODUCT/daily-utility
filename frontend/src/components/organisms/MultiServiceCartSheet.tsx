import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, CalendarDays, Clock3, MapPin, Minus, Plus, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { api, getCurrentCoordinates, reverseGeocodeAddress } from '../../services/api';
import { useCartStore } from '../../features/cart/cart-store';
import { Button, Input } from '../ui/primitives';
import { tx } from '../../i18n';

const money = (amount: number) => `₹${amount.toLocaleString('en-IN')}`;

export function MultiServiceCartSheet({ onDone }: { onDone: () => void }) {
  const navigate = useNavigate();
  const { items, updateQty, removeItem, clearCart } = useCartStore();
  const [bookingType, setBookingType] = useState<'scheduled' | 'instant'>('scheduled');
  const [date, setDate] = useState('');
  const [address, setAddress] = useState('');
  const [instructions, setInstructions] = useState('');
  const [coords, setCoords] = useState<{ latitude: number | null; longitude: number | null }>({ latitude: null, longitude: null });
  const [busy, setBusy] = useState(false);
  const [locating, setLocating] = useState(false);
  const [error, setError] = useState('');

  const subtotal = items.reduce((sum, item) => sum + (item.service.is_free ? 0 : item.service.base_price * item.quantity), 0);
  const total = subtotal;

  const captureGps = async () => {
    setError('');
    setLocating(true);
    let detectedCoords: { latitude: number; longitude: number } | null = null;
    try {
      detectedCoords = await getCurrentCoordinates();
      setCoords(detectedCoords);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not fetch GPS location.');
      setLocating(false);
      return;
    }
    try {
      const detectedAddress = await reverseGeocodeAddress(detectedCoords.latitude, detectedCoords.longitude);
      setAddress(detectedAddress);
      toast.success(tx('Current location added successfully'));
    } catch {
      setError(tx('Your GPS location was detected, but the address could not be retrieved. Please enter your service address manually.'));
    } finally {
      setLocating(false);
    }
  };

  const checkout = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!items.length) return;
    setBusy(true);
    setError('');
    try {
      const res = await api<{ bookings: Array<{ id: string }>; count: number }>('/bookings/batch', {
        method: 'POST',
        body: {
          booking_type: bookingType,
          ...(bookingType === 'scheduled' ? { scheduled_at: new Date(date).toISOString() } : {}),
          address,
          latitude: coords.latitude,
          longitude: coords.longitude,
          instructions,
          items: items.map((i) => ({ service_id: i.service.id, quantity: i.quantity })),
        },
      });
      clearCart();
      toast.success(tx(`Created ${res.count} booking${res.count > 1 ? 's' : ''} across matching specialists.`));
      onDone();
      navigate('/bookings');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not complete multi-service booking.');
    } finally {
      setBusy(false);
    }
  };

  if (!items.length) {
    return (
      <div className="empty-state">
        <h2>{tx('Your service cart is empty')}</h2>
        <p>{tx('Add multiple services from the catalogue to book them together in one flow.')}</p>
        <Button onClick={() => { onDone(); navigate('/services'); }}>{tx('Browse services')}</Button>
      </div>
    );
  }

  return (
    <form className="sheet-form" onSubmit={(e) => void checkout(e)}>
      <div className="cart-items-list">
        {items.map(({ service, quantity }) => (
          <div className="cart-item-row" key={service.id}>
            <div>
              <b>{tx(service.name)}</b>
              <small>{tx(service.category)} · {service.is_free ? tx('Free') : money(service.base_price)}</small>
            </div>
            <div className="cart-qty-controls">
              <button type="button" aria-label="Decrease quantity" onClick={() => updateQty(service.id, quantity - 1)}><Minus size={14} /></button>
              <span>{quantity}</span>
              <button type="button" aria-label="Increase quantity" onClick={() => updateQty(service.id, quantity + 1)}><Plus size={14} /></button>
              <button type="button" aria-label="Remove item" onClick={() => removeItem(service.id)}><Trash2 size={14} /></button>
            </div>
          </div>
        ))}
      </div>

      <div className="booking-mode-toggle" role="group" aria-label={tx('Booking time')}>
        <button type="button" className={bookingType === 'scheduled' ? 'selected' : ''} onClick={() => setBookingType('scheduled')}><CalendarDays size={16} /> {tx('Schedule')}</button>
        <button type="button" className={bookingType === 'instant' ? 'selected' : ''} onClick={() => setBookingType('instant')}><Clock3 size={16} /> {tx('Book now')}</button>
      </div>

      {bookingType === 'scheduled' && <Input label="Preferred date and time" type="datetime-local" required value={date} onChange={(e) => setDate(e.target.value)} />}
      <Input label="Service address (required)" required placeholder="Street, area, city" value={address} onChange={(e) => setAddress(e.target.value)} />
      <Input label="Notes for professionals (optional)" placeholder="Gate code, parking or problem notes" value={instructions} onChange={(e) => setInstructions(e.target.value)} />

      <div className="booking-location-tools">
        <Button kind="secondary" type="button" disabled={locating} onClick={() => void captureGps()}>
          <MapPin size={16} /> {locating ? tx('Getting GPS…') : tx('Attach GPS location')}
        </Button>
      </div>

      <div className="cart-total-summary">
        <span>{tx('Estimated total')} ({items.length} {tx('services')})</span>
        <strong>{money(total)}</strong>
      </div>
      {error && <p role="alert" className="form-error">{error}</p>}
      <Button type="submit" disabled={busy}>
        {busy ? tx('Submitting bookings…') : tx('Confirm multi-service booking')} <ArrowRight size={16} />
      </Button>
    </form>
  );
}
