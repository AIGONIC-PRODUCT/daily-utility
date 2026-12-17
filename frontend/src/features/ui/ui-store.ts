import { create } from 'zustand';

interface UiState { activeRole: 'customer' | 'worker'; setActiveRole: (role: 'customer' | 'worker') => void; }
export const useUiStore = create<UiState>((set) => ({ activeRole: 'customer', setActiveRole: (activeRole) => set({ activeRole }) }));
