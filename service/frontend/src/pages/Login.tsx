import { useState } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { Alert, Button, Input } from 'antd';
import { ArrowRightOutlined, LockOutlined } from '@ant-design/icons';
import { useAuth } from '../auth';
import { BrandMark } from '../components/AppShell';
import { ApiError, getSource } from '../api';

export function LoginPage() {
  const { authed, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const isMock = getSource() === 'mock';

  if (authed) return <Navigate to="/" replace />;

  const submit = async () => {
    if (!password || loading) return;
    setLoading(true);
    setError('');
    try {
      await login(password);
      const from = (location.state as { from?: { pathname?: string } } | null)?.from?.pathname;
      navigate(from && from.startsWith('/') ? from : '/', { replace: true });
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '登录失败，请稍后再试');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="login">
      <section className="login-art">
        <div className="login-brand">
          <BrandMark />
          <div>
            <div style={{ fontSize: 15, fontWeight: 700, lineHeight: 1.2 }}>评阅台</div>
            <div style={{ fontSize: 11, color: '#7f8a9c', letterSpacing: '0.04em', marginTop: 2 }}>
              参赛技术报告 · 自动批改与复核
            </div>
          </div>
        </div>

        <div className="login-headline">
          <h1>
            把六 GB 的材料，
            <br />
            变成一份<em>能复核</em>的成绩单。
          </h1>
          <p>
            上传安装包与队号名单，系统识别每队的主报告，逐篇批改并做三道硬校验，
            最后产出可追溯的评分报告、汇总表与打包文件。
          </p>

          <div className="login-steps">
            <div className="login-step">
              <span className="idx">01</span>
              <div>
                <b>上传与识别</b>
                <span>只读压缩包目录，不解压</span>
              </div>
            </div>
            <div className="login-step">
              <span className="idx">02</span>
              <div>
                <b>人工确认</b>
                <span>唯一决策点，可改选主报告</span>
              </div>
            </div>
            <div className="login-step">
              <span className="idx">03</span>
              <div>
                <b>批改与导出</b>
                <span>后台运行，可离开页面</span>
              </div>
            </div>
          </div>

          <div className="login-art-foot">
            <span>2026 · 逆向工程与创新设计竞赛</span>
            <span style={{ color: '#3a4354' }}>|</span>
            <span>内部使用，材料不外传</span>
          </div>
        </div>

        <div className="login-sheet" aria-hidden>
          <div className="sheet-title">《技术报告》评分报告</div>
          <div className="sheet-sub">C001 · 示例学校</div>
          <div style={{ marginTop: 12 }}>
            <div className="sheet-row">
              <span>A 技术方案</span>
              <b>27 / 40</b>
            </div>
            <div className="sheet-row">
              <span>B 创新性</span>
              <b>17 / 30</b>
            </div>
            <div className="sheet-row">
              <span>C 应用价值</span>
              <b>8 / 10</b>
            </div>
            <div className="sheet-row" style={{ borderBottom: 0 }}>
              <span>D 撰写质量</span>
              <b>8 / 20</b>
            </div>
          </div>
          <div className="sheet-score">
            <b>60</b>
            <span>/ 100 · 硬校验通过</span>
          </div>
        </div>
      </section>

      <section className="login-form-wrap">
        <div className="login-form">
          <div className="login-mobile-brand">
            <BrandMark />
            <span>评阅台</span>
          </div>
          <div className="kicker">主办方操作台</div>
          <h2>登录</h2>
          <div className="desc">输入共享口令进入工作台。口令由赛事负责人发放。</div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void submit();
            }}
          >
            <Input.Password
              size="large"
              prefix={<LockOutlined style={{ color: '#a3aab4' }} />}
              placeholder="口令"
              value={password}
              autoFocus
              status={error ? 'error' : undefined}
              onChange={(e) => {
                setPassword(e.target.value);
                if (error) setError('');
              }}
            />

            {error && (
              <Alert
                type="error"
                showIcon
                message={error}
                style={{ marginTop: 12, borderRadius: 8 }}
              />
            )}

            <Button
              type="primary"
              htmlType="submit"
              block
              size="large"
              className="submit"
              loading={loading}
              icon={<ArrowRightOutlined />}
              iconPosition="end"
            >
              进入工作台
            </Button>
          </form>

          <div className="login-hint">
            {isMock ? (
              <>
                <span style={{ flex: 1 }}>
                  演示口令 <code>demo2026</code>　·　当前为演示数据模式
                </span>
                <Button
                  type="link"
                  size="small"
                  style={{ padding: 0, height: 'auto' }}
                  onClick={() => setPassword('demo2026')}
                >
                  填入
                </Button>
              </>
            ) : (
              <span>真实后端模式 · 口令由赛事负责人发放</span>
            )}
          </div>

          <div className="login-foot">
            <span>会话有效期 12 小时</span>
            <span>接口版本 2026-12</span>
          </div>
        </div>
      </section>
    </div>
  );
}
