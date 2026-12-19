import {
  Alert,
  Button,
  Divider,
  Flexbox,
  InputPassword,
  Modal,
  Select,
  Switch,
  Tag,
  Text,
  cssVar,
} from '@lobehub/ui';
import { KeyRound, LogOut } from 'lucide-react';
import { useEffect, useState } from 'react';
import { ApiError } from '../api/client';
import { useAuthStore } from '../store/authStore';
import { useChatStore } from '../store/chatStore';
import type { AllowedModel, AllowedReasoningEffort, AllowedTheme } from '../types/api';

interface SettingsModalProps {
  open: boolean;
  onClose: () => void;
}

const MODEL_OPTIONS = [
  { label: 'DeepSeek Flash (默认)', value: 'deepseek-flash' },
  { label: 'DeepSeek V4 Pro', value: 'deepseek-v4-pro' },
];

const EFFORT_OPTIONS = [
  { label: '低 (low)', value: 'low' },
  { label: '高 (high)', value: 'high' },
  { label: '最大 (max)', value: 'max' },
];

const THEME_OPTIONS = [
  { label: '浅色', value: 'light' },
  { label: '深色', value: 'dark' },
  { label: '跟随系统', value: 'auto' },
];

export function SettingsModal({ open, onClose }: SettingsModalProps) {
  const { user, theme, updateSettings, logout } = useAuthStore();
  const resetChat = useChatStore((s) => s.reset);

  const [apiKeyInput, setApiKeyInput] = useState('');
  const [clearApiKey, setClearApiKey] = useState(false);
  const [defaultModel, setDefaultModel] = useState<AllowedModel>('deepseek-flash');
  const [defaultThinking, setDefaultThinking] = useState(false);
  const [defaultEffort, setDefaultEffort] = useState<AllowedReasoningEffort>('high');
  const [selectedTheme, setSelectedTheme] = useState<AllowedTheme>(theme);

  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; message: string } | null>(
    null,
  );

  useEffect(() => {
    if (!open || !user) return;
    setApiKeyInput('');
    setClearApiKey(false);
    setFeedback(null);
    setDefaultModel(user.settings_json?.default_model ?? 'deepseek-flash');
    setDefaultThinking(Boolean(user.settings_json?.default_thinking ?? false));
    setDefaultEffort(user.settings_json?.default_reasoning_effort ?? 'high');
    setSelectedTheme(user.settings_json?.theme ?? theme);
  }, [open, user, theme]);

  const handleSave = async () => {
    setSaving(true);
    setFeedback(null);
    try {
      const payload: {
        custom_api_key?: string;
        theme: AllowedTheme;
        default_model: AllowedModel;
        default_thinking: boolean;
        default_reasoning_effort: AllowedReasoningEffort;
      } = {
        theme: selectedTheme,
        default_model: defaultModel,
        default_thinking: defaultThinking,
        default_reasoning_effort: defaultEffort,
      };

      if (clearApiKey) {
        payload.custom_api_key = '';
      } else if (apiKeyInput.trim()) {
        payload.custom_api_key = apiKeyInput.trim();
      }

      await updateSettings(payload);
      setApiKeyInput('');
      setClearApiKey(false);
      setFeedback({ type: 'success', message: '设置已保存' });
    } catch (err) {
      const msg = err instanceof ApiError ? err.detail : '保存设置失败';
      setFeedback({ type: 'error', message: msg });
    } finally {
      setSaving(false);
    }
  };

  const handleLogout = async () => {
    resetChat();
    await logout();
    onClose();
  };

  return (
    <Modal
      centered
      destroyOnHidden
      mask
      maskClosable
      confirmLoading={saving}
      footer={
        <Flexbox horizontal align="center" justify="space-between" style={{ width: '100%', gap: 12 }}>
          <Button danger icon={<LogOut size={15} />} variant="ghost" onClick={() => void handleLogout()}>
            退出登录
          </Button>
          <Flexbox horizontal gap={8}>
            <Button variant="outline" onClick={onClose}>
              关闭
            </Button>
            <Button loading={saving} variant="primary" onClick={() => void handleSave()}>
              保存设置
            </Button>
          </Flexbox>
        </Flexbox>
      }
      okText="保存设置"
      open={open}
      classNames={{
        body: 'ds-settings-panel',
      }}
      styles={{
        mask: { background: 'rgba(15, 23, 42, 0.55)', backdropFilter: 'blur(3px)' },
        body: {
          background: cssVar.colorBgContainer,
          maxHeight: 'min(70vh, 640px)',
          overflowY: 'auto',
        },
        header: { background: cssVar.colorBgContainer },
        footer: { background: cssVar.colorBgContainer },
      }}
      title="账号与偏好设置"
      width="min(520px, calc(100vw - 32px))"
      zIndex={1400}
      onCancel={onClose}
    >
      <Flexbox gap={20} style={{ paddingTop: 4 }}>
        {feedback && (
          <Alert
            closable
            title={feedback.message}
            type={feedback.type === 'success' ? 'success' : 'error'}
            onClose={() => setFeedback(null)}
          />
        )}

        <Flexbox gap={6}>
          <Text style={{ fontWeight: 600 }}>{user?.username}</Text>
          <Text style={{ fontSize: 13, color: cssVar.colorTextSecondary }}>{user?.email}</Text>
        </Flexbox>

        <Divider style={{ margin: 0 }} />

        <Flexbox gap={16}>
          <Flexbox gap={8}>
            <Flexbox horizontal align="center" gap={8}>
              <KeyRound size={15} style={{ color: cssVar.colorTextSecondary }} />
              <Text style={{ fontWeight: 500 }}>DeepSeek API Key（选填）</Text>
              {user?.has_custom_api_key && !clearApiKey && (
                <Tag color="blue" size="small">
                  已配置
                </Tag>
              )}
            </Flexbox>
            <InputPassword
              allowClear
              placeholder={
                user?.has_custom_api_key && !clearApiKey
                  ? '已保存，输入新值可覆盖；留空则保持不变'
                  : '留空则使用服务端默认 Key'
              }
              value={apiKeyInput}
              onChange={(e) => {
                setApiKeyInput(e.target.value);
                if (e.target.value) setClearApiKey(false);
              }}
            />
            {user?.has_custom_api_key && (
              <Button
                size="small"
                variant={clearApiKey ? 'primary' : 'outline'}
                onClick={() => {
                  setClearApiKey((v) => !v);
                  setApiKeyInput('');
                }}
              >
                {clearApiKey ? '将清除已保存的 Key（再点取消）' : '清除已保存的 Key'}
              </Button>
            )}
          </Flexbox>

          <Flexbox horizontal align="center" justify="space-between" gap={12} wrap="wrap">
            <Text>默认模型</Text>
            <Select
              options={MODEL_OPTIONS}
              style={{ width: 220, maxWidth: '100%' }}
              value={defaultModel}
              onChange={(val) => {
                if (val === 'deepseek-flash' || val === 'deepseek-v4-pro') {
                  setDefaultModel(val);
                }
              }}
            />
          </Flexbox>

          <Flexbox horizontal align="center" justify="space-between" gap={12}>
            <Flexbox gap={2} style={{ minWidth: 0, flex: 1 }}>
              <Text>默认开启深度思考</Text>
              <Text style={{ fontSize: 12, color: cssVar.colorTextSecondary }}>
                新建对话时默认启用推理思考模式
              </Text>
            </Flexbox>
            <Switch checked={defaultThinking} onChange={setDefaultThinking} />
          </Flexbox>

          <Flexbox horizontal align="center" justify="space-between" gap={12} wrap="wrap">
            <Text>默认思考强度</Text>
            <Select
              options={EFFORT_OPTIONS}
              style={{ width: 220, maxWidth: '100%' }}
              value={defaultEffort}
              onChange={(val) => {
                if (val === 'low' || val === 'high' || val === 'max') {
                  setDefaultEffort(val);
                }
              }}
            />
          </Flexbox>

          <Flexbox horizontal align="center" justify="space-between" gap={12} wrap="wrap">
            <Text>界面主题</Text>
            <Select
              options={THEME_OPTIONS}
              style={{ width: 220, maxWidth: '100%' }}
              value={selectedTheme}
              onChange={(val) => {
                if (val === 'light' || val === 'dark' || val === 'auto') {
                  setSelectedTheme(val);
                }
              }}
            />
          </Flexbox>
        </Flexbox>
      </Flexbox>
    </Modal>
  );
}
