import {
  Alert,
  Button,
  Center,
  Flexbox,
  Input,
  InputPassword,
  Segmented,
  Text,
  cssVar,
} from '@lobehub/ui';
import { type FormEvent, useState } from 'react';
import { useAuthStore } from '../store/authStore';
import { BrandMark } from './BrandMark';

type AuthMode = 'login' | 'register';

export function AuthPage() {
  const { login, register, isLoading, error, clearError } = useAuthStore();

  const [mode, setMode] = useState<AuthMode>('login');
  const [identifier, setIdentifier] = useState('');
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [inviteCode, setInviteCode] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  const switchMode = (nextMode: AuthMode) => {
    setMode(nextMode);
    setLocalError(null);
    clearError();
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setLocalError(null);
    clearError();

    try {
      if (mode === 'login') {
        if (!identifier.trim() || !password) {
          setLocalError('请输入用户名或邮箱以及密码');
          return;
        }
        await login({
          identifier: identifier.trim(),
          password,
        });
      } else {
        if (username.trim().length < 2) {
          setLocalError('用户名至少需要 2 个字符');
          return;
        }
        if (!email.trim()) {
          setLocalError('请输入有效的邮箱地址');
          return;
        }
        if (password.length < 6) {
          setLocalError('密码至少需要 6 个字符');
          return;
        }
        await register({
          username: username.trim(),
          email: email.trim(),
          password,
          invite_code: inviteCode.trim() ? inviteCode.trim() : null,
        });
      }
    } catch {
      // Error is stored in authStore.error
    }
  };

  const displayError = localError || error;

  return (
    <Center
      className="ds-auth-shell"
      style={{
        height: '100dvh',
        width: '100vw',
        padding: '24px 16px',
        paddingTop: 'max(24px, env(safe-area-inset-top))',
        paddingBottom: 'max(24px, env(safe-area-inset-bottom))',
        position: 'relative',
        overflow: 'hidden',
        background: cssVar.colorBgLayout,
      }}
    >
      <div
        aria-hidden
        className="ds-aurora-blob"
        style={{
          width: 320,
          height: 320,
          top: '-8%',
          left: '-6%',
          background: 'radial-gradient(circle, rgba(79,140,255,0.55), transparent 70%)',
        }}
      />
      <div
        aria-hidden
        className="ds-aurora-blob"
        style={{
          width: 280,
          height: 280,
          right: '-4%',
          bottom: '8%',
          background: 'radial-gradient(circle, rgba(123,97,255,0.42), transparent 70%)',
          animationDelay: '3s',
        }}
      />

      <Flexbox
        as="form"
        className="ds-auth-card"
        gap={18}
        style={{
          background: cssVar.colorBgContainer,
          border: `1px solid ${cssVar.colorBorderSecondary}`,
          boxShadow: cssVar.boxShadowSecondary,
        }}
        onSubmit={(e) => void handleSubmit(e)}
      >
        <Flexbox align="center" gap={10}>
          <Center
            style={{
              width: 56,
              height: 56,
              borderRadius: 16,
              background: cssVar.colorPrimaryBg,
            }}
          >
            <BrandMark size={40} />
          </Center>
          <Text as="h1" style={{ fontSize: 22, fontWeight: 650, margin: 0, letterSpacing: '-0.02em' }}>
            DeepSeek Chat
          </Text>
          <Text style={{ fontSize: 13, color: cssVar.colorTextSecondary, textAlign: 'center' }}>
            {mode === 'login' ? '登录以继续你的对话与文件工作台' : '创建账号，开启多模态对话'}
          </Text>
        </Flexbox>

        <Segmented
          block
          options={[
            { label: '登录', value: 'login' },
            { label: '注册', value: 'register' },
          ]}
          size="middle"
          value={mode}
          variant="filled"
          onChange={(value) => switchMode(value)}
        />

        {displayError && (
          <Alert
            closable
            title={displayError}
            type="error"
            onClose={() => {
              setLocalError(null);
              clearError();
            }}
          />
        )}

        <Flexbox gap={12}>
          {mode === 'login' ? (
            <Input
              autoComplete="username"
              placeholder="用户名或邮箱"
              size="large"
              value={identifier}
              onChange={(e) => setIdentifier(e.target.value)}
            />
          ) : (
            <>
              <Input
                autoComplete="username"
                placeholder="用户名"
                size="large"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
              <Input
                autoComplete="email"
                placeholder="邮箱"
                size="large"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </>
          )}

          <InputPassword
            autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
            placeholder="密码"
            size="large"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />

          {mode === 'register' && (
            <Input
              autoComplete="off"
              placeholder="邀请码（如已开启）"
              size="large"
              value={inviteCode}
              onChange={(e) => setInviteCode(e.target.value)}
            />
          )}
        </Flexbox>

        <Button
          block
          htmlType="submit"
          loading={isLoading}
          size="large"
          variant="primary"
        >
          {mode === 'login' ? '登录' : '注册并进入'}
        </Button>

        <Text style={{ fontSize: 12, color: cssVar.colorTextTertiary, textAlign: 'center' }}>
          流式对话 · 断线续传 · 文件与交互卡片
        </Text>
      </Flexbox>
    </Center>
  );
}
