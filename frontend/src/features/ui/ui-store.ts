import { create } from 'zustand';

export type PaymentPeriod = 'today' | 'week' | 'month';

interface UiState {
  activeRole: 'customer' | 'worker';
  setActiveRole: (role: 'customer' | 'worker') => void;
  paymentPeriod: PaymentPeriod;
  setPaymentPeriod: (period: PaymentPeriod) => void;
}
export const useUiStore = create<UiState>((set) => ({
  activeRole: 'customer',
  setActiveRole: (activeRole) => set({ activeRole }),
  paymentPeriod: 'today',
  setPaymentPeriod: (paymentPeriod) => set({ paymentPeriod }),
}));
