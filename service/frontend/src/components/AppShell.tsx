import { useEffect } from 'react';
import { NavLink, Outlet, useLocation, useMatch, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Button, Dropdown, Tooltip } from 'antd';
import {
  AppstoreOutlined,
  BookOutlined,
  CheckOutlined,
  CloudServerOutlined,
  DatabaseOutlined,
  FileSearchOutlined,
  LogoutOutlined,
  PlusOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import { api, getSource, setSource } from '../api';
import { batchStatusMeta } from '../lib/status';
import { useAuth } from '../auth';
import { Pill } from './Pill';

export function BrandMark() {
  return (
    <span className="brand-mark">
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" aria-hidden>
        <path
          d="M6.5 3.5h7.2L18.5 8v12.5h-12z"
          stroke="currentColor"
          strokeWidth="1.7"
          strokeLinejoin="round"
        />
        <path d="M13.4 3.7V8.3h4.6" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" />
        <path
          d="m9 13.4 1.9 1.9 3.4-3.6"
          stroke="currentColor"
          strokeWidth="1.7"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </span>
  );
}

export function AppShell() {
  const match = useMatch('/batches/:bid/*');
  const bidParam = match?.params.bid;
  const bid = bidParam && bidParam !== 'new' ? bidParam : undefined;
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { logout } = useAuth();
  const source = getSource();
  // 数据源切换是开发/演示用的开关，正式环境不面向老师显示
  const showSourceSwitch =
    import.meta.env.DEV || import.meta.env.VITE_SHOW_SOURCE_SWITCH === '1';

  // 路由切换回到顶部（HashRouter 下同文档导航会保留滚动位置）
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);

  const batchQ = useQuery({
    queryKey: ['batch', bid],
    queryFn: () => api.getBatch(bid as string),
    enabled: Boolean(bid),
    staleTime: 5_000,
    // 侧边栏的状态徽标也要跟着动，否则批改结束了它还显示"批改中"
    refetchInterval: 10_000,
  });
  const batch = batchQ.data;
  const meta = batch ? batchStatusMeta(batch.status) : null;
  const needConfirm = batch && ['identified', 'uploaded', 'created'].includes(batch.status);

  const sourceMenu = {
    items: [
      {
        key: 'mock',
        icon: <DatabaseOutlined />,
        label: (
          <span>
            演示数据
            <span style={{ color: '#98a0aa', fontSize: 11, marginLeft: 6 }}>内置样例，可走全流程</span>
          </span>
        ),
      },
      {
        key: 'real',
        icon: <CloudServerOutlined />,
        label: (
          <span>
            正式数据
            <span style={{ color: '#98a0aa', fontSize: 11, marginLeft: 6 }}>连接正式服务</span>
          </span>
        ),
      },
    ],
    selectable: true,
    selectedKeys: [source],
    onClick: ({ key }: { key: string }) => {
      if (key !== source) setSource(key === 'real' ? 'real' : 'mock');
    },
  };

  return (
    <div className="shell">
      <aside className="sidebar">
        <NavLink to="/" className="brand">
          <BrandMark />
          <div className="brand-text">
            <div className="brand-name">评阅台</div>
            <div className="brand-sub">技术报告批改</div>
          </div>
        </NavLink>

        <nav className="nav">
          <div className="nav-label">工作台</div>
          <NavLink to="/" end className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
            <AppstoreOutlined />
            <span className="nav-text">批次总览</span>
          </NavLink>
          <NavLink to="/batches/new" className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
            <PlusOutlined />
            <span className="nav-text">新建批次</span>
          </NavLink>
          <NavLink to="/rubrics" className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
            <BookOutlined />
            <span className="nav-text">评分细则</span>
          </NavLink>
        </nav>

        {batch && (
          <div className="batch-context">
            <div className="ctx-label">当前批次</div>
            <div className="ctx-name" title={batch.name}>
              {batch.name}
            </div>
            <div className="ctx-meta">
              {meta && (
                <Pill tone={meta.tone} dot>
                  {meta.label}
                </Pill>
              )}
              <span className="mono faint" style={{ fontSize: 11 }}>
                {batch.id}
              </span>
            </div>
            <NavLink
              to={`/batches/${batch.id}`}
              end
              className={({ isActive }) => `ctx-link ${isActive ? 'active' : ''}`}
            >
              <UnorderedListOutlined style={{ fontSize: 13 }} />
              队列看板
            </NavLink>
            {needConfirm && (
              <NavLink
                to={`/batches/${batch.id}/identify`}
                className={({ isActive }) => `ctx-link ${isActive ? 'active' : ''}`}
              >
                <FileSearchOutlined style={{ fontSize: 13 }} />
                识别确认
                <span
                  style={{
                    marginLeft: 'auto',
                    fontSize: 10.5,
                    color: '#a65a06',
                    background: '#fcf2e2',
                    borderRadius: 999,
                    padding: '0 6px',
                  }}
                >
                  待办
                </span>
              </NavLink>
            )}
          </div>
        )}

        <div className="side-foot">
          {showSourceSwitch && (
            <Dropdown menu={sourceMenu} trigger={['click']} placement="topLeft">
              <button className="source-btn" type="button">
                <i className={`source-dot ${source === 'real' ? 'real' : ''}`} />
                <span>{source === 'mock' ? '演示数据' : '正式数据'}</span>
              </button>
            </Dropdown>
          )}
          <Tooltip title="退出登录" placement="right">
            <Button
              type="text"
              size="small"
              icon={<LogoutOutlined />}
              onClick={async () => {
                await logout();
                navigate('/login', { replace: true });
              }}
              style={{ justifyContent: 'flex-start', color: '#667080' }}
            >
              <span>退出</span>
            </Button>
          </Tooltip>
        </div>
      </aside>

      <div className="main">
        <div className="page">
          <Outlet />
        </div>
      </div>
    </div>
  );
}

export function SourceIndicator() {
  const source = getSource();
  return (
    <span className="faint small" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
      <CheckOutlined style={{ fontSize: 11, color: source === 'real' ? '#2f9e6b' : '#c69a3a' }} />
      {source === 'mock' ? '演示数据' : '正式数据'}
    </span>
  );
}
