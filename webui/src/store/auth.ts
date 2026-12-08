'use client';

import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export interface User {
  id: string;
  username: string;
  email: string;
  role: string;
}

export interface AuthState {
  user: User | null;
  accessToken: string | null;
  refreshToken: string | null;
  isAuthenticated: boolean;
  login: (accessToken: string, refreshToken: string, user: User) => void;
  logout: () => void;
  setUser: (user: User) => void;
  updateUser: (user: Partial<User>) => void;
}

/**
 * Where the auth record lives.
 *
 * The API key is a bearer credential: anything in localStorage survives the
 * tab and is readable by any script on the origin. By default it goes to
 * sessionStorage -- gone when the tab closes. "Remember me" on the login page
 * opts in to localStorage, which is the only way it survives a restart.
 *
 * A true fix needs an httpOnly cookie set by a server, which this static
 * Next export does not have; this is the honest client-side bound.
 */
export const REMEMBER_KEY = 'jebat-remember';

function backingStore(): Storage {
  return typeof window !== 'undefined' && localStorage.getItem(REMEMBER_KEY) === '1'
    ? localStorage
    : sessionStorage;
}

/**
 * Read/write through the current backing store.
 *
 * The choice is made per operation: `createJSONStorage(() => ...)` would
 * evaluate its getter once at module load, before the login checkbox could
 * ever set the flag -- "remember me" then silently persisted nowhere.
 */
export const authStorage = {
  getItem: (name: string) => {
    const raw = backingStore().getItem(name);
    if (!raw) return null;
    try {
      return JSON.parse(raw) as { state: AuthState; version?: number };
    } catch {
      return null;
    }
  },
  setItem: (name: string, value: unknown) => backingStore().setItem(name, JSON.stringify(value)),
  removeItem: (name: string) => {
    // Clear both: the record may have been written under either choice.
    sessionStorage.removeItem(name);
    localStorage.removeItem(name);
  },
};

export function setRemember(remember: boolean): void {
  localStorage.setItem(REMEMBER_KEY, remember ? '1' : '0');
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      user: null,
      accessToken: null,
      refreshToken: null,
      isAuthenticated: false,
      login: (accessToken, refreshToken, user) =>
        set({
          accessToken,
          refreshToken,
          user,
          isAuthenticated: true,
        }),
      logout: () =>
        set({
          user: null,
          accessToken: null,
          refreshToken: null,
          isAuthenticated: false,
        }),
      setUser: (user) => set({ user }),
      updateUser: (user) => set((state) => ({ user: { ...state.user!, ...user } })),
    }),
    {
      name: 'jebat-auth',
      storage: authStorage,
      partialize: (state) => ({
        accessToken: state.accessToken,
        refreshToken: state.refreshToken,
        user: state.user,
        isAuthenticated: state.isAuthenticated,
      }),
    }
  )
);