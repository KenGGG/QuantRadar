import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Alert, Button, Card, Form, Input, Spin, Typography } from 'antd';
import { LockOutlined, UserOutlined } from '@ant-design/icons';
import './auth.css';

type Session = {
  authenticated: boolean;
  username: string | null;
  auth_required: boolean;
  is_lan: boolean;
};

async function authRequest<T>(path: string, body?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch('/api/v2/auth/' + path, {
    method: body ? 'POST' : 'GET',
    credentials: 'same-origin',
    cache: 'no-store',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) {
    throw new Error(
      typeof result?.detail === 'string' ? result.detail : '无法连接认证服务，请重试。',
    );
  }
  return result as T;
}

export default function AuthGate({ children }: { children: (status: ReactNode) => ReactNode }) {
  const [session, setSession] = useState<Session>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);

  const expire = useCallback(() => {
    setSession((previous) =>
      previous?.auth_required && previous.authenticated
        ? { ...previous, authenticated: false, username: null }
        : previous,
    );
  }, []);

  useEffect(() => {
    const originalFetch = window.fetch;
    const observe: typeof fetch = async (input, init) => {
      const response = await originalFetch.call(window, input, init);
      if (response.status === 401) {
        const url = new URL(input instanceof Request ? input.url : input, location.href);
        if (
          url.origin === location.origin &&
          url.pathname.startsWith('/api/') &&
          !url.pathname.startsWith('/api/v2/auth/')
        )
          expire();
      }
      return response;
    };
    // Existing pages have independent fetch clients. Observe their responses at the gate.
    window.fetch = observe;
    return () => {
      if (window.fetch === observe) window.fetch = originalFetch;
    };
  }, [expire]);

  useEffect(() => {
    const controller = new AbortController();
    authRequest<Session>('me', undefined, controller.signal)
      .then((result) => {
        if (
          typeof result.auth_required !== 'boolean' ||
          typeof result.authenticated !== 'boolean'
        ) {
          throw new Error('认证服务返回了无效的会话。');
        }
        if (!controller.signal.aborted) setSession(result);
      })
      .catch((failure: Error) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [attempt]);

  async function submit(path: 'login' | 'logout', body: object) {
    setBusy(true);
    setError('');
    try {
      const result = await authRequest<Pick<Session, 'authenticated' | 'username'>>(path, body);
      setSession(
        (previous) =>
          previous && {
            ...previous,
            authenticated: result.authenticated,
            username: result.username ?? null,
          },
      );
    } catch (failure) {
      setError(String(failure instanceof Error ? failure.message : failure));
    } finally {
      setBusy(false);
    }
  }

  if (session && (!session.auth_required || session.authenticated)) {
    return (
      <>
        {children(
          <div className="qr-auth-status">
            {session.auth_required ? (
              <>
                <span>管理员 {session.username} ·</span>
                <Button
                  type="link"
                  size="small"
                  loading={busy}
                  onClick={() => void submit('logout', {})}
                >
                  退出登录
                </Button>
                {error && <span role="alert">{error}</span>}
              </>
            ) : (
              <span>本机直连</span>
            )}
          </div>,
        )}
      </>
    );
  }

  return (
    <main className="qr-auth-screen">
      <Card className="qr-auth-card">
        <div className="qr-auth-brand">
          QuantRadar<span>2</span>
        </div>
        <Typography.Title level={3}>家庭局域网访问 · 管理员登录</Typography.Title>
        {error && <Alert showIcon type="error" message={error} />}
        {session ? (
          <Form
            layout="vertical"
            initialValues={{ username: 'admin' }}
            onFinish={({ username, password }) =>
              void submit('login', { username: username.trim(), password })
            }
          >
            <Form.Item
              name="username"
              label="用户名"
              rules={[{ required: true, whitespace: true, message: '请输入用户名' }]}
            >
              <Input autoComplete="username" prefix={<UserOutlined />} />
            </Form.Item>
            <Form.Item
              name="password"
              label="密码"
              rules={[{ required: true, message: '请输入密码' }]}
            >
              <Input.Password autoComplete="current-password" prefix={<LockOutlined />} />
            </Form.Item>
            <Button type="primary" htmlType="submit" loading={busy} block>
              登录
            </Button>
          </Form>
        ) : error ? (
          <Button
            onClick={() => {
              setError('');
              setAttempt(attempt + 1);
            }}
          >
            重新连接
          </Button>
        ) : (
          <Spin tip="正在检查登录状态">
            <div style={{ minHeight: 72 }} />
          </Spin>
        )}
      </Card>
    </main>
  );
}
