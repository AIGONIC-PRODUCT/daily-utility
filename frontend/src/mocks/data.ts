import type { Booking, Service } from '../features/types';

export const mockServices: Service[] = [
  { id: 1, name: 'Deep Home Cleaning', category: 'Housekeeping', description: 'Thorough kitchen, bathroom and living-space cleaning with family-safe supplies.', base_price: 49, duration: '2–3 hrs', rating: 4.9, review_count: 312 },
  { id: 2, name: 'Pipe & Faucet Fix', category: 'Plumbing', description: 'Leak checks, faucet repairs and clear pricing before work begins.', base_price: 39, duration: '1–2 hrs', rating: 4.8, review_count: 186 },
  { id: 3, name: 'Electrical Repair', category: 'Electrical', description: 'Safe fixes for switches, lighting, wiring and breaker issues.', base_price: 45, duration: '1–2 hrs', rating: 4.9, review_count: 204 },
  { id: 4, name: 'AC Service & Repair', category: 'Appliance Repair', description: 'AC diagnosis, filter care and cooling performance checks.', base_price: 52, duration: '1–2 hrs', rating: 4.8, review_count: 147 },
  { id: 5, name: 'At-home Mechanic', category: 'Mechanic', description: 'Convenient maintenance and inspection at your home.', base_price: 60, duration: '1 hr', rating: 4.7, review_count: 92 },
  { id: 6, name: 'Home Tutor', category: 'Tutors', description: 'One-to-one support for school subjects and exam preparation.', base_price: 35, duration: '1 hr', rating: 4.9, review_count: 129 },
  { id: 7, name: 'Elder Care Visit', category: 'Elder Care', description: 'Respectful, dependable support for everyday home routines.', base_price: 58, duration: '2 hrs', rating: 5, review_count: 81 },
  { id: 8, name: 'Emergency Home Help', category: 'Emergency', description: 'Rapid-response support for urgent home issues.', base_price: 75, duration: '30–60 min', rating: 4.8, review_count: 72 },
];

export const mockJobs: Booking[] = [
  { id: 'demo-4821', code: '#WC-4821', customer_id: 'customer-demo', customer: 'Priya Sundaram', service_id: 4, service: 'AC Repair', category: 'Appliance Repair', status: 'assigned', date: '2026-12-10T10:30:00+05:30', address: 'Flat 3B, Lotus Enclave, 2nd Main Rd, Gandhi Nagar, Adyar, Chennai - 600020', instructions: '1.5 Ton split AC indoor unit water leakage; clear the drain line and check cooling pressure.', amount: 650 },
  { id: 'demo-4824', code: '#WC-4824', customer_id: 'customer-demo-2', customer: 'Arjun Natarajan', service_id: 4, service: 'Washing Machine Repair', category: 'Appliance Repair', status: 'assigned', date: '2026-12-10T14:00:00+05:30', address: 'Velachery, Chennai', instructions: 'Inspect the spin cycle and drainage.', amount: 550 },
];

export const serviceCategories = ['All', 'Housekeeping', 'Plumbing', 'Electrical', 'Appliance Repair', 'Mechanic', 'Tutors', 'Elder Care', 'Emergency'];
