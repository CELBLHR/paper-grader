import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { Spin } from 'antd';
import { api, getSource } from './api';

interface AuthState {
  authed: boolean;
  ready: boolean;
  login: (password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthCtx = createContext<AuthState | null>(null);
const KEY = 'grader.authed';

export function AuthProvider({ children }: { children: ReactNode }) {
  const [authed, setAuthed] = useState(() => {
    try {
      return localStorage.getItem(KEY) === '1';
    } catch {
      return false;
    }
  });
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let alive = true;
    if (getSource() === 'mock' || !authed) {
      setReady(true);
      return;
    }
    // 真实模式：本地标记只是快路径，仍要向 /api/me 复核一次
    api
      .me()
      .then((ok) => {
        if (!alive || ok) return;
        localStorage.removeItem(KEY);
        setAuthed(false);
      })
      .catch(() => {
        // 真实模式下连 /api/me 都打不通时不保留“已登录”假象，回到登录页
        if (!alive) return;
        localStorage.removeItem(KEY);
        setAuthed(false);
      })
      .finally(() => alive && setReady(true));
    return () => {
      alive = false;
    };
  }, [authed]);

  const login = useCallback(async (password: string) => {
    await api.login(password);
    try {
      localStorage.setItem(KEY, '1');
    } catch {
      /* ignore */
    }
    setAuthed(true);
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      try {
        localStorage.removeItem(KEY);
      } catch {
        /* ignore */
      }
      setAuthed(false);
    }
  }, []);

  const value = useMemo(
    () => ({ authed, ready, login, logout }),
    [authed, ready, login, logout],
  );
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthCtx);
  if (!ctx) throw new Error('useAuth 必须在 AuthProvider 内使用');
  return ctx;
}

export function Splash() {
  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'grid',
        placeItems: 'center',
        background: '#f4f5f7',
      }}
    >
      <Spin size="large" />
    </div>
  );
}
