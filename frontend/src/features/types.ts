export type AccountRole = 'customer' | 'worker' | 'agency';

export interface SavedLocation {
  latitude: number | null;
  longitude: number | null;
  address: string;
  updated_at?: string | null;
}

export interface User {
  id: string;
  name: string;
  email?: string | null;
  mobile?: string;
  role: AccountRole;
  location?: string;
  saved_location?: SavedLocation | null;
  worker_profile?: {
    category?: string;
    categories?: string[];
    location?: string;
    skills?: string;
    experience_years?: number;
    verification_status?: string;
    daily_pay?: number;
    availability?: string;
    is_available?: boolean;
    service_radius_km?: number;
    working_hours?: string;
    bio?: string;
    rejection_reason?: string | null;
    id_document_type?: string | null;
    id_document_number?: string | null;
    reviewed_by?: string | null;
    reviewed_at?: string | null;
    profile_photo_url?: string | null;
  };
}

export interface ServiceSubcategory {
  id: string;
  name: string;
  slug: string;
  description: string;
}

export interface ServiceCategory {
  id: string;
  name: string;
  slug: string;
  description: string;
  image_key: string;
  sort_order: number;
  service_count: number;
  subcategories: ServiceSubcategory[];
}

export interface PromotionalCampaign {
  id: string;
  title: string;
  subtitle: string;
  badge: string;
  discount_text: string;
  target_category?: string | null;
}

export interface DiscoveredWorker {
  id: string;
  name: string;
  category: string;
  categories: string[];
  skills: string;
  experience_years: number;
  availability: string;
  is_available: boolean;
  location: string;
  working_hours: string;
  bio: string;
  rating: number;
  review_count: number;
  distance_km?: number | null;
  verified: boolean;
}

export interface Service {
  id: number;
  name: string;
  category: string;
  subcategory?: string;
  description: string;
  base_price: number;
  is_free?: boolean;
  is_featured?: boolean;
  offer_label?: string | null;
  discount_percent?: number;
  duration?: string;
  rating?: number;
  review_count?: number;
  worker_category?: string;
  booking_type?: 'scheduled' | 'instant';
}

export interface BookingWorkPhoto {
  id: string;
  phase: 'before' | 'after';
  caption: string;
  materials_used: string;
  url: string;
  created_at: string;
}

export interface Booking {
  id: string;
  code: string;
  customer_id: string;
  customer?: string;
  worker_id?: string;
  worker?: string;
  worker_verification_status?: string | null;
  worker_details?: {
    name: string;
    category: string;
    verified: boolean;
    verification_status?: string | null;
    rating?: number | null;
    review_count?: number;
    experience_years?: number;
    phone?: string | null;
    avatar_url?: string | null;
    vehicle_details?: string | null;
  } | null;
  customer_details?: {
    name: string;
    address: string;
    phone?: string | null;
  } | null;
  unread_message_count?: number;
  service_id?: number;
  service: string;
  category?: string;
  worker_category?: string;
  status: 'pending' | 'assigned' | 'accepted' | 'on_the_way' | 'arrived' | 'in_progress' | 'completed' | 'closed' | 'cancelled';
  booking_type?: 'scheduled' | 'instant';
  priority?: 'normal' | 'priority';
  estimated_duration_minutes?: number;
  booking_otp?: string | null;
  completion_otp?: string | null;
  booking_otp_verified?: boolean;
  booking_otp_verified_at?: string | null;
  completion_otp_verified?: boolean;
  completion_otp_verified_at?: string | null;
  verified?: boolean;
  booking_id?: string;
  otp_kind?: string;
  message?: string;
  no_show_reported_by?: string | null;
  offer_expires_at?: string | null;
  date: string;
  scheduled_at?: string | null;
  address: string;
  instructions?: string;
  amount: number;
  base_amount?: number;
  approved_addons_amount?: number;
  service_amount?: number;
  platform_fee_amount?: number | null;
  platform_fee_saved_at?: string | null;
  platform_fee_confirmed?: boolean;
  platform_fee_confirmed_at?: string | null;
  total_payable?: number;
  payment_status?: string;
  payment_method?: string | null;
  payment_confirmed_at?: string | null;
  invoice_status?: 'not_generated' | 'generated';
  invoice_number?: string | null;
  completed_at?: string | null;
  items?: Array<{ id: string; service_id: number; service_name: string; quantity: number; unit_price: number; duration: string }>;
  work_photos?: BookingWorkPhoto[];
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
  location?: { latitude: number; longitude: number; accuracy_m?: number | null; distance_km?: number | null; eta_minutes?: number | null; updated_at?: string } | null;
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
