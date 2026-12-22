import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { Service } from '../types';

export interface CartItem {
  service: Service;
  quantity: number;
}

interface CartState {
  items: CartItem[];
  compareIds: number[];
  wishlistIds: number[];
  recentSearches: string[];
  addItem: (service: Service) => void;
  removeItem: (serviceId: number) => void;
  updateQty: (serviceId: number, quantity: number) => void;
  clearCart: () => void;
  toggleCompare: (serviceId: number) => void;
  toggleWishlist: (serviceId: number) => void;
  addRecentSearch: (query: string) => void;
}

export const useCartStore = create<CartState>()(
  persist(
    (set, get) => ({
      items: [],
      compareIds: [],
      wishlistIds: [],
      recentSearches: [],
      addItem: (service) => {
        const current = get().items;
        const existing = current.find((i) => i.service.id === service.id);
        if (existing) {
          set({ items: current.map((i) => (i.service.id === service.id ? { ...i, quantity: Math.min(10, i.quantity + 1) } : i)) });
        } else {
          set({ items: [...current, { service, quantity: 1 }] });
        }
      },
      removeItem: (serviceId) => set({ items: get().items.filter((i) => i.service.id !== serviceId) }),
      updateQty: (serviceId, quantity) => {
        if (quantity <= 0) {
          set({ items: get().items.filter((i) => i.service.id !== serviceId) });
        } else {
          set({ items: get().items.map((i) => (i.service.id === serviceId ? { ...i, quantity: Math.min(10, quantity) } : i)) });
        }
      },
      clearCart: () => set({ items: [] }),
      toggleCompare: (serviceId) => {
        const ids = get().compareIds;
        if (ids.includes(serviceId)) {
          set({ compareIds: ids.filter((id) => id !== serviceId) });
        } else {
          set({ compareIds: [...ids.slice(-2), serviceId] });
        }
      },
      toggleWishlist: (serviceId) => {
        const ids = get().wishlistIds;
        if (ids.includes(serviceId)) {
          set({ wishlistIds: ids.filter((id) => id !== serviceId) });
        } else {
          set({ wishlistIds: [...ids, serviceId] });
        }
      },
      addRecentSearch: (query) => {
        const q = query.trim();
        if (!q) return;
        const next = [q, ...get().recentSearches.filter((item) => item.toLowerCase() !== q.toLowerCase())].slice(0, 6);
        set({ recentSearches: next });
      },
    }),
    { name: 'worker-connect.cart' },
  ),
);
