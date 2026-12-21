import { create } from 'zustand';
import { createJSONStorage, persist } from 'zustand/middleware';
import { setAccessToken } from '../../services/api';
import type { User } from '../types';

interface AuthState {
  user: User | null;
  setUser: (user: User) => void;
  clearUser: () => void;
  setSession: (user: User, token: string) => void;
  clearSession: () => void;
}

export const useAuthStore = create<AuthState>()(persist((set) => ({
  user: null,
  setUser: (user) => set({ user }),
  clearUser: () => set({ user: null }),
  setSession: (user, token) => {
    setAccessToken(token);
    set({ user });
  },
  clearSession: () => {
    setAccessToken('');
    set({ user: null });
  },
}), { name: 'worker-connect.user', storage: createJSONStorage(() => localStorage) }));
