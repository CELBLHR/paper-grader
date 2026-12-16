import { useEffect } from 'react';
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { Dropdown, Tooltip } from 'antd';
import {
  AppstoreOutlined,
  BookOutlined,
  CloudServerOutlined,
  DatabaseOutlined,
  LogoutOutlined,
} from '@ant-design/icons';
import { getSource, setSource } from '../api';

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
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const source = getSource();
  // 数据源切换是开发/演示用的开关，正式环境不面向老师显示
  const showSourceSwitch =
    import.meta.env.DEV || import.meta.env.VITE_SHOW_SOURCE_SWITCH === '1';

  // 路由切换回到顶部（HashRouter 下同文档导航会保留滚动位置）
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);

  const isRubrics = pathname.startsWith('/rubrics');
  const isReport = /^\/batches\/[^/]+\/teams\/[^/]+(?:\/review)?$/.test(pathname);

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
    <div className="app-frame">
      <header className="topbar">
        <div className="topbar-left">
          <Link to="/" className="topbar-brand" title="回到批次">
            <BrandMark />
            <div className="topbar-brand-text">
              <div className="topbar-brand-name">评阅台</div>
              <div className="topbar-brand-sub">技术报告批改</div>
            </div>
          </Link>
          <nav className="topbar-nav" aria-label="主导航">
            <Link
              to="/"
              className={`topbar-nav-link${!isRubrics ? ' active' : ''}`}
            >
              <AppstoreOutlined />
              <span>批次</span>
            </Link>
            <Link
              to="/rubrics"
              className={`topbar-nav-link${isRubrics ? ' active' : ''}`}
            >
              <BookOutlined />
              <span>评分细则</span>
            </Link>
          </nav>
        </div>
        <div className="topbar-right">
          {showSourceSwitch && (
            <Dropdown menu={sourceMenu} trigger={['click']} placement="bottomRight">
              <button className="topbar-source" type="button">
                <i className={`source-dot ${source === 'real' ? 'real' : ''}`} />
                <span>{source === 'mock' ? '演示数据' : '正式数据'}</span>
              </button>
            </Dropdown>
          )}
          <Tooltip title="退出登录">
            <button
              className="topbar-logout"
              type="button"
              onClick={() => navigate('/logout')}
            >
              <LogoutOutlined />
              <span>退出</span>
            </button>
          </Tooltip>
        </div>
      </header>

      <main className="app-main">
        {isReport ? (
          <Outlet />
        ) : (
          <div className="page">
            <Outlet />
          </div>
        )}
      </main>
    </div>
  );
}
