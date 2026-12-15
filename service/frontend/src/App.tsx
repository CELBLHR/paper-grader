import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { Button } from 'antd';
import { Splash, useAuth } from './auth';
import { AppShell } from './components/AppShell';
import { LoginPage } from './pages/Login';
import { BatchListPage } from './pages/BatchList';
import { NewBatchPage } from './pages/NewBatch';
import { IdentifyPage } from './pages/Identify';
import { BoardPage } from './pages/Board';
import { ReportPage } from './pages/Report';
import { ManualReviewPage } from './pages/ManualReview';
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

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<RequireAuth />}>
        <Route path="/" element={<BatchListPage />} />
        <Route path="/batches/new" element={<NewBatchPage />} />
        <Route path="/batches/:bid" element={<BoardPage />} />
        <Route path="/batches/:bid/identify" element={<IdentifyPage />} />
        <Route path="/batches/:bid/teams/:code" element={<ReportPage />} />
        <Route path="/batches/:bid/teams/:code/review" element={<ManualReviewPage />} />
        <Route path="/rubrics" element={<RubricListPage />} />
        <Route path="/rubrics/import" element={<RubricImportPage />} />
        <Route path="/rubrics/:rid" element={<RubricDetailPage />} />
      </Route>
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
