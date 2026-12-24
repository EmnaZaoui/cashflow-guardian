import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api, tokens } from '../lib/api';

const Ctx = createContext(null);
export const useAuth = () => useContext(Ctx);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [company, setCompany] = useState(null);
  const [loading, setLoading] = useState(!!tokens.access());

  const apply = useCallback((d) => {
    setUser(d.user);
    setCompany(d.company);
  }, []);

  const refresh = useCallback(async () => {
    const d = await api.get('/auth/me');
    apply(d);
    return d;
  }, [apply]);

  useEffect(() => {
    if (!tokens.access()) return;
    refresh()
      .catch(() => tokens.clear())
      .finally(() => setLoading(false));
  }, [refresh]);

  useEffect(() => {
    const out = () => {
      setUser(null);
      setCompany(null);
    };
    window.addEventListener('cg:logout', out);
    return () => window.removeEventListener('cg:logout', out);
  }, []);

  const login = async (email, password) => {
    const d = await api.post('/auth/login', { email, password }, { auth: false });
    tokens.set(d.access_token, d.refresh_token);
    apply(d);
  };

  const register = async (payload) => {
    const d = await api.post('/auth/register', payload, { auth: false });
    tokens.set(d.access_token, d.refresh_token);
    apply(d);
  };

  const logout = () => {
    tokens.clear();
    setUser(null);
    setCompany(null);
  };

  const value = useMemo(
    () => ({
      user, company, loading, login, register, logout, refresh,
      isAdmin: user?.role === 'ADMIN',
      canWrite: user?.role === 'ADMIN' || user?.role === 'FINANCIAL_MANAGER',
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [user, company, loading, refresh]
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}