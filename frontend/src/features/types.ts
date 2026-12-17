export type AccountRole = 'customer' | 'worker' | 'agency';

export interface User {
  id: string;
  name: string;
  email?: string | null;
  mobile?: string;
  role: AccountRole;
  location?: string;
  worker_profile?: { category?: string; categories?: string[]; location?: string; skills?: string; experience_years?: number; verification_status?: string; daily_pay?: number; availability?: string; is_available?: boolean };
}

export interface Service {
  id: number;
  name: string;
  category: string;
  description: string;
  base_price: number;
  is_free?: boolean;
  duration?: string;
  rating?: number;
  review_count?: number;
  worker_category?: string;
  booking_type?: 'scheduled' | 'instant';
}

export interface Booking {
  id: string;
  code: string;
  customer_id: string;
  customer?: string;
  worker_id?: string;
  worker?: string;
  worker_verification_status?: string | null;
  service_id?: number;
  service: string;
  category?: string;
  worker_category?: string;
  status: 'pending' | 'assigned' | 'accepted' | 'on_the_way' | 'arrived' | 'in_progress' | 'completed' | 'closed' | 'cancelled';
  booking_type?: 'scheduled' | 'instant';
  date: string;
  scheduled_at?: string;
  address: string;
  instructions?: string;
  amount: number;
  base_amount?: number;
  payment_status?: string;
  charges?: Array<{
    id: string;
    description: string;
    items: Array<{ name: string; quantity: number; unit_price: number }>;
    labour_amount: number;
    requested_amount: number;
    status: string;
    decision_note?: string | null;
  }>;
  events?: Array<{ event_type: string; from_status?: string | null; to_status?: string | null; note?: string; created_at: string }>;
  location?: { latitude: number; longitude: number; accuracy_m?: number | null; updated_at?: string } | null;
  service_location?: { latitude: number; longitude: number } | null;
}

export interface NotificationItem {
  id: string;
  title: string;
  message: string;
  created_at: string;
  read: boolean;
  kind?: string;
  booking_id?: string | null;
}
