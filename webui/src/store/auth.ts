'use client';

import { create } from 'zustand';
import { persist, createJSONStorage } from 'zustand/middleware';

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
export const authStorage = createJSONStorage(() =>
  typeof window !== 'undefined' &&
  (localStorage.getItem(REMEMBER_KEY) === '1' || sessionStorage.getItem(REMEMBER_KEY) === '1')
    ? localStorage
    : sessionStorage
);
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