import { useEffect } from 'react';
import {
  createHashRouter,
  Navigate,
  useLocation,
  useNavigate,
} from 'react-router-dom';
import { Button } from 'antd';
import { Splash, useAuth } from './auth';
import { AppShell } from './components/AppShell';
import { LoginPage } from './pages/Login';
import { BatchListPage } from './pages/BatchList';
import { NewBatchPage } from './pages/NewBatch';
import { IdentifyPage } from './pages/Identify';
import { BoardPage } from './pages/Board';
import { ReportPage } from './pages/Report';
import { RubricListPage } from './pages/RubricList';
import { RubricImportPage } from './pages/RubricImport';
import { RubricDetailPage } from './pages/RubricDetail';

function RequireAuth() {
  const { authed, ready } = useAuth();
  const location = useLocation();
  if (!ready) return <Splash />;
  if (!authed) return <Navigate to="/login" replace state={{ from: location }} />;
  return <AppShell />;
}

function NotFound() {
  return (
    <div className="card" style={{ padding: 60, textAlign: 'center', marginTop: 40 }}>
      <div style={{ fontSize: 34, fontWeight: 700, letterSpacing: '-0.03em' }}>404</div>
      <div style={{ color: '#667080', margin: '8px 0 20px' }}>这个页面不存在，或者链接已经失效。</div>
      <Button type="primary" href="#/">
        回到批次列表
      </Button>
    </div>
  );
}

function LogoutPage() {
  const { logout } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    let alive = true;
    void (async () => {
      try {
        await logout();
      } finally {
        if (alive) navigate('/login', { replace: true });
      }
    })();
    return () => {
      alive = false;
    };
    // 只在进入退出路由时执行一次；logout 是稳定的 useCallback
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return <Splash />;
}

export const router = createHashRouter([
  { path: '/login', element: <LoginPage /> },
  { path: '/logout', element: <LogoutPage /> },
  {
    element: <RequireAuth />,
    children: [
      { index: true, element: <BatchListPage /> },
      { path: 'batches/new', element: <NewBatchPage /> },
      { path: 'batches/:bid', element: <BoardPage /> },
      { path: 'batches/:bid/identify', element: <IdentifyPage /> },
      { path: 'batches/:bid/teams/:code', element: <ReportPage /> },
      { path: 'batches/:bid/teams/:code/review', element: <ReportPage reviewMode /> },
      { path: 'rubrics', element: <RubricListPage /> },
      { path: 'rubrics/import', element: <RubricImportPage /> },
      { path: 'rubrics/:rid', element: <RubricDetailPage /> },
    ],
  },
  { path: '*', element: <NotFound /> },
]);
