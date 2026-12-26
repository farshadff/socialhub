import { LockOutlined, UserOutlined } from '@ant-design/icons';
import {
  LoginForm,
  ProFormText,
  type ProFormInstance,
} from '@ant-design/pro-components';
import { Helmet, history, Navigate, useModel } from '@umijs/max';
import { Alert, Button } from 'antd';
import { createStyles } from 'antd-style';
import React, { startTransition, useEffect, useRef, useState } from 'react';
import {
  getCsrf,
  type LoginBody,
  login,
  toCurrentUser,
} from '@/services/socialhub/auth';
import { isApiError } from '@/services/socialhub/http';
import { applyFieldErrors } from '@/utils/applyFieldErrors';
import { ERROR_TEXT, errorText } from '@/utils/errorText';
import { getSafeRedirectUrl, HOME_PATH, sessionStarted } from '@/utils/session';

const useStyles = createStyles(({ token, css }) => ({
  layout: css`
    display: grid;
    grid-template-columns: 1fr 1fr;
    min-height: 100dvh;
    background: ${token.colorBgContainer};
    color: ${token.colorText};
    @media (max-width: ${token.screenMD}px) {
      grid-template-columns: minmax(0, 1fr);
    }
  `,
  form: css`
    display: grid;
    align-items: center;
    justify-items: center;
    padding: ${token.paddingLG}px;
    .ant-pro-form-login-top {
      text-align: start;
    }
    .ant-pro-form-login-header {
      justify-content: flex-start;
    }
    .ant-pro-form-login-title {
      letter-spacing: -0.04em;
      font-weight: 650;
    }
    .ant-pro-form-login-desc {
      font-size: ${token.fontSizeLG}px;
      margin-block: ${token.margin}px ${token.marginXL}px;
    }
    .ant-input-affix-wrapper,
    .ant-btn {
      min-height: 48px;
    }
    .ant-input-prefix {
      color: ${token.colorTextSecondary};
      margin-inline-end: ${token.marginSM}px;
    }
  `,
  artwork: css`
    background: ${token.colorPrimary} url('/sign-in.webp') center / cover
      no-repeat;
    @media (max-width: ${token.screenMD}px) {
      display: none;
    }
  `,
}));

const TEXT = {
  unreachable: "Can't reach the server. Check your connection and try again.",
  wrongCredentials: 'Wrong username or password.',
  sessionExpired: 'Your session expired. Reload the page.',
};

/** "Too many attempts. Try again in {n} minutes." from `Retry-After` seconds. */
export function rateLimitText(retryAfterSeconds: number | null): string {
  const minutes = Math.max(1, Math.ceil((retryAfterSeconds ?? 60) / 60));
  return `Too many attempts. Try again in ${minutes} ${
    minutes === 1 ? 'minute' : 'minutes'
  }.`;
}

type Problem =
  | { kind: 'unreachable' }
  | { kind: 'message'; text: string }
  | { kind: 'list'; texts: string[] };

const Login: React.FC = () => {
  const { styles } = useStyles();
  const { initialState, setInitialState } = useModel('@@initialState');
  const formRef = useRef<ProFormInstance<LoginBody>>(undefined);
  const [csrfReady, setCsrfReady] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [blockedUntil, setBlockedUntil] = useState<number | null>(null);

  const loadCsrf = async () => {
    setProblem(null);
    try {
      await getCsrf();
      setCsrfReady(true);
    } catch {
      setCsrfReady(false);
      setProblem({ kind: 'unreachable' });
    }
  };

  useEffect(() => {
    loadCsrf();
  }, []);

  // Re-enable the button once the rate-limit window passes.
  useEffect(() => {
    if (blockedUntil === null) return undefined;
    const timer = window.setTimeout(() => {
      setBlockedUntil(null);
      setProblem(null);
    }, Math.max(0, blockedUntil - Date.now()));
    return () => window.clearTimeout(timer);
  }, [blockedUntil]);

  if (initialState?.currentUser) {
    return <Navigate to={HOME_PATH} replace />;
  }

  const clearAndFocusPassword = () => {
    formRef.current?.setFieldValue('password', '');
    window.setTimeout(() => document.getElementById('password')?.focus(), 0);
  };

  const signIn = async (values: LoginBody) => {
    try {
      return await login(values);
    } catch (error) {
      // Django rotates the CSRF token; fetch a new one once and resubmit silently.
      // A second `csrf_failed` reaches the caller, which shows "Your session expired…".
      if (isApiError(error) && error.code === 'csrf_failed') {
        await getCsrf();
        return login(values);
      }
      throw error;
    }
  };

  const handleSubmit = async (values: LoginBody) => {
    setProblem(null);
    try {
      const { user } = await signIn(values);
      sessionStarted();
      startTransition(() => {
        setInitialState((state) =>
          state ? { ...state, currentUser: toCurrentUser(user) } : state,
        );
      });
      const redirect = new URL(window.location.href).searchParams.get(
        'redirect',
      );
      history.replace(getSafeRedirectUrl(redirect));
    } catch (error) {
      if (!isApiError(error)) {
        setProblem({ kind: 'message', text: errorText(error) });
        return;
      }
      switch (error.code) {
        case 'invalid_credentials':
          setProblem({ kind: 'message', text: TEXT.wrongCredentials });
          clearAndFocusPassword();
          return;
        case 'rate_limited':
          setProblem({
            kind: 'message',
            text: rateLimitText(error.retryAfter),
          });
          setBlockedUntil(Date.now() + (error.retryAfter ?? 60) * 1000);
          return;
        case 'csrf_failed':
          setProblem({ kind: 'message', text: TEXT.sessionExpired });
          return;
        case 'validation_error': {
          const unmatched = formRef.current
            ? applyFieldErrors(formRef.current, error)
            : [];
          if (unmatched.length) setProblem({ kind: 'list', texts: unmatched });
          return;
        }
        case 'network_error':
          setProblem({ kind: 'unreachable' });
          return;
        default:
          setProblem({
            kind: 'message',
            text: ERROR_TEXT[error.code] ?? errorText(error),
          });
      }
    }
  };

  let alert: React.ReactNode = null;
  if (problem?.kind === 'unreachable') {
    alert = (
      <Alert
        type="error"
        showIcon
        title={TEXT.unreachable}
        action={
          <Button size="small" onClick={loadCsrf}>
            Retry
          </Button>
        }
      />
    );
  } else if (problem?.kind === 'message') {
    alert = <Alert type="error" showIcon title={problem.text} />;
  } else if (problem?.kind === 'list') {
    alert = <Alert type="error" showIcon title={problem.texts.join(' ')} />;
  }

  return (
    <main className={styles.layout}>
      <Helmet>
        <title>Sign in · Social Hub</title>
      </Helmet>
      <div className={styles.form}>
        <LoginForm<LoginBody>
          formRef={formRef}
          containerStyle={{
            width: '100%',
            maxWidth: 400,
            padding: 0,
            height: 'auto',
          }}
          contentStyle={{ minWidth: 0, width: '100%' }}
          logo={<img alt="" src="/socialhub.svg" width={44} height={44} />}
          title="Social Hub"
          subTitle="Sign in to continue"
          submitter={{
            searchConfig: { submitText: 'Sign in' },
            submitButtonProps: {
              size: 'large',
              block: true,
              disabled: !csrfReady || blockedUntil !== null,
            },
          }}
          onFinish={async (values) => {
            await handleSubmit(values);
          }}
        >
          {alert ? <div style={{ marginBottom: 24 }}>{alert}</div> : null}
          <ProFormText
            name="username"
            label="Username"
            fieldProps={{
              size: 'large',
              prefix: <UserOutlined />,
              autoComplete: 'username',
              autoFocus: true,
            }}
            rules={[{ required: true, message: 'Enter your username' }]}
          />
          <ProFormText.Password
            name="password"
            label="Password"
            fieldProps={{
              size: 'large',
              prefix: <LockOutlined />,
              autoComplete: 'current-password',
            }}
            rules={[{ required: true, message: 'Enter your password' }]}
          />
        </LoginForm>
      </div>
      <div className={styles.artwork} aria-hidden="true" />
    </main>
  );
};

export default Login;
