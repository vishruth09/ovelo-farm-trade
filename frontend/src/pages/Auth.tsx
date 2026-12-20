import { useId, useState, type FormEvent, type InputHTMLAttributes, type ReactNode } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { AuthLayout } from "../components/AuthLayout";
import { GoogleButton } from "../components/GoogleButton";
import { ErrorBox, Field, Notice } from "../components/ui";
import { Icon } from "../components/Icon";
import { useT } from "../i18n";
import { api, ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";
import type { Role } from "../lib/types";

interface GoogleState {
  credential: string;
  remember?: boolean;
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const PHONE_RE = /^\+?[0-9][0-9\s()-]{6,19}$/;

/** Labelled input with an optional leading icon, trailing control and an error/hint line linked for screen readers. */
function AuthInput({
  label,
  icon,
  trailing,
  error,
  hint,
  ...rest
}: { label: string; icon?: ReactNode; trailing?: ReactNode; error?: string | null; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  const note = error || hint;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className={`input-wrap ${icon ? "has-icon" : ""} ${trailing ? "has-toggle" : ""}`}>
        {icon && <span className="in-icon">{icon}</span>}
        <input id={id} aria-invalid={error ? true : undefined} aria-describedby={note ? `${id}-d` : undefined} {...rest} />
        {trailing}
      </div>
      {note && (
        <small id={`${id}-d`} className={error ? "field-error" : "muted"} role={error ? "alert" : undefined}>
          {note}
        </small>
      )}
    </div>
  );
}

function PasswordField(props: { label: string; error?: string | null; hint?: string } & InputHTMLAttributes<HTMLInputElement>) {
  const t = useT();
  const [show, setShow] = useState(false);
  return (
    <AuthInput
      {...props}
      type={show ? "text" : "password"}
      icon={<LockIcon />}
      trailing={
        <button type="button" className="pw-toggle" onClick={() => setShow((s) => !s)} aria-label={show ? t("auth.hidePassword") : t("auth.showPassword")} aria-pressed={show}>
          {show ? <EyeOffIcon /> : <EyeIcon />}
        </button>
      }
    />
  );
}

function SubmitButton({ busy, children }: { busy: boolean; children: string }) {
  return (
    <button type="submit" className="auth-submit" disabled={busy} aria-busy={busy || undefined}>
      {busy ? <span className="spinner" aria-hidden /> : null}
      <span>{children}</span>
      {!busy && <ArrowIcon />}
    </button>
  );
}

function OrDivider() {
  const t = useT();
  return (
    <div className="auth-or" role="separator">
      <span>{t("auth.or")}</span>
    </div>
  );
}

export function LoginPage() {
  const t = useT();
  const { login, googleSignIn } = useAuth();
  const nav = useNavigate();
  const loc = useLocation() as { state?: { from?: string; reset?: boolean } };
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(true);
  const [errs, setErrs] = useState<{ identifier?: string; password?: string }>({});
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const done = () => nav(loc.state?.from || "/", { replace: true });

  const validate = () => {
    const id = identifier.trim();
    const e: typeof errs = {};
    if (!id) e.identifier = t("auth.errIdentifierRequired");
    else if (id.includes("@") ? !EMAIL_RE.test(id) : !PHONE_RE.test(id)) e.identifier = t("auth.errIdentifierFormat");
    if (!password) e.password = t("auth.errPasswordRequired");
    setErrs(e);
    return !e.identifier && !e.password;
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !validate()) return;
    setBusy(true);
    setErr(null);
    try {
      await login(identifier.trim(), password, remember);
      done();
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  const onGoogle = async (credential: string) => {
    setErr(null);
    try {
      await googleSignIn(credential, undefined, remember);
      done();
    } catch (e) {
      // New Google account: send them to sign-up to choose what they are; the token is reused there.
      if (e instanceof ApiError && e.code === "registration_required") nav("/register", { state: { google: { credential, remember } satisfies GoogleState } });
      else setErr(e);
    }
  };
  return (
    <AuthLayout>
      <div className="auth-head">
        <h1>
          {t("auth.loginTitle")}{" "}
          <br />
          <em>{t("auth.loginTitle2")}</em>
        </h1>
        <p>{t("auth.loginSub")}</p>
      </div>
      {loc.state?.reset && <Notice tone="success">{t("auth.resetDone")}</Notice>}
      <form onSubmit={submit} className="auth-form" noValidate>
        <AuthInput
          label={t("auth.identifier")}
          icon={<UserIcon />}
          name="username"
          autoComplete="username"
          inputMode="email"
          autoCapitalize="none"
          spellCheck={false}
          value={identifier}
          onChange={(e) => {
            setIdentifier(e.target.value);
            if (errs.identifier) setErrs({ ...errs, identifier: undefined });
          }}
          placeholder={t("auth.identifierEg")}
          error={errs.identifier}
        />
        <PasswordField
          label={t("auth.password")}
          name="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => {
            setPassword(e.target.value);
            if (errs.password) setErrs({ ...errs, password: undefined });
          }}
          placeholder={t("auth.passwordEg")}
          error={errs.password}
        />
        <div className="auth-options">
          <label className="remember">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
            {t("auth.remember")}
          </label>
          <Link to="/forgot-password">{t("auth.forgot")}</Link>
        </div>
        <ErrorBox error={err} />
        <SubmitButton busy={busy}>{t("auth.signIn")}</SubmitButton>
      </form>
      <OrDivider />
      <GoogleButton mode="signin" onCredential={onGoogle} />
      <p className="auth-alt">
        {t("auth.noAccountQ")} <Link to="/register">{t("auth.createAccount")}</Link>
      </p>
    </AuthLayout>
  );
}

const ROLE_CHOICES: { role: Role; icon: string }[] = [
  { role: "farm_owner", icon: "🏡" },
  { role: "buyer", icon: "🛒" },
  { role: "seller", icon: "🏪" },
  { role: "veterinarian", icon: "🩺" },
  { role: "worker", icon: "👷" },
];

function RolePicker({ roles, onToggle }: { roles: Role[]; onToggle: (r: Role) => void }) {
  const t = useT();
  return (
    <fieldset className="role-chips">
      <legend>{t("auth.iAm")}</legend>
      <div className="role-chip-row">
        {ROLE_CHOICES.map(({ role, icon }) => (
          <label key={role} className={`role-chip ${roles.includes(role) ? "selected" : ""}`} title={t(`role.${role}.desc`)}>
            <input type="checkbox" className="sr-only" checked={roles.includes(role)} onChange={() => onToggle(role)} />
            <Icon e={icon} size={18} /> {t(`role.${role}`)}
          </label>
        ))}
      </div>
      <small aria-live="polite">{roles.includes("worker") ? t("auth.workerNote") : t("auth.staffNote")}</small>
    </fieldset>
  );
}

export function RegisterPage() {
  const t = useT();
  const { register, googleSignIn } = useAuth();
  const nav = useNavigate();
  const loc = useLocation() as { state?: { google?: GoogleState } };
  const [google, setGoogle] = useState<GoogleState | null>(loc.state?.google ?? null);
  const [f, setF] = useState({ full_name: "", email: "", phone: "", password: "" });
  const [usePhone, setUsePhone] = useState(false);
  const [roles, setRoles] = useState<Role[]>(["farm_owner"]);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const toggle = (r: Role) => setRoles((rs) => (rs.includes(r) ? rs.filter((x) => x !== r) : [...rs, r]));
  const finish = () => nav(roles.includes("farm_owner") ? "/farms/new" : "/", { replace: true });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (!roles.length) return setErr(new Error(t("auth.chooseRole")));
    setBusy(true);
    setErr(null);
    try {
      if (google) {
        await googleSignIn(google.credential, roles, google.remember ?? true);
      } else {
        await register({
          full_name: f.full_name,
          email: !usePhone && f.email ? f.email : undefined,
          phone: usePhone && f.phone ? f.phone : undefined,
          password: f.password,
          roles,
        });
      }
      finish();
    } catch (e) {
      // An expired/invalid Google token: fall back to the normal form.
      if (google && e instanceof ApiError && e.status === 401) setGoogle(null);
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  const onGoogle = async (credential: string) => {
    if (!roles.length) {
      setGoogle({ credential });
      return setErr(new Error(t("auth.chooseRole")));
    }
    setErr(null);
    try {
      await googleSignIn(credential, roles); // existing accounts simply sign in; roles are only used for new ones
      finish();
    } catch (e) {
      setErr(e);
    }
  };

  return (
    <AuthLayout>
      <div className="auth-head">
        <h1>{t("auth.registerTitle")}</h1>
        <p>{google ? t("auth.googleContinue") : t("auth.registerSub")}</p>
      </div>
      <form onSubmit={submit} className="auth-form">
        <RolePicker roles={roles} onToggle={toggle} />
        {!google && (
          <>
            <Field label={t("auth.fullName")} required autoComplete="name" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} placeholder={t("auth.fullNameEg")} />
            {usePhone ? (
              <Field label={t("auth.phone")} type="tel" required autoComplete="tel" placeholder="+91XXXXXXXXXX" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />
            ) : (
              <Field label={t("auth.email")} type="email" required autoComplete="email" placeholder={t("auth.emailEg")} value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />
            )}
            <div className="auth-row-end">
              <button type="button" className="link-btn" onClick={() => setUsePhone((v) => !v)}>
                {usePhone ? t("auth.useEmail") : t("auth.usePhone")}
              </button>
            </div>
            <PasswordField label={t("auth.password")} autoComplete="new-password" required minLength={8} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} hint={t("auth.passwordHint")} />
          </>
        )}
        <ErrorBox error={err} />
        <SubmitButton busy={busy}>{google ? t("auth.finishSignup") : t("auth.createAccount")}</SubmitButton>
        {google && (
          <button type="button" className="link-btn auth-center" onClick={() => setGoogle(null)}>
            {t("auth.useFormInstead")}
          </button>
        )}
      </form>
      {!google && (
        <>
          <OrDivider />
          <GoogleButton mode="signup" onCredential={onGoogle} />
        </>
      )}
      <p className="auth-alt">
        {t("auth.haveAccountQ")} <Link to="/login">{t("auth.signIn")}</Link>
      </p>
    </AuthLayout>
  );
}

export function ForgotPasswordPage() {
  const t = useT();
  const nav = useNavigate();
  const [step, setStep] = useState<1 | 2>(1);
  const [identifier, setIdentifier] = useState("");
  const [code, setCode] = useState("");
  const [pw, setPw] = useState("");
  const [devCode, setDevCode] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const request = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setErr(null);
    try {
      const r = await api<{ detail: string; dev_code?: string }>("/auth/password-reset/request", { method: "POST", body: { identifier }, auth: false });
      setMsg(r.detail);
      setDevCode(r.dev_code || null);
      setStep(2);
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  const confirm = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setErr(null);
    try {
      await api("/auth/password-reset/confirm", { method: "POST", body: { identifier, code, new_password: pw }, auth: false });
      nav("/login", { replace: true, state: { reset: true } });
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <AuthLayout>
      <div className="auth-head">
        <h1>{t("auth.resetTitle")}</h1>
        <p>{step === 1 ? t("auth.resetSub") : msg}</p>
      </div>
      {step === 1 ? (
        <form onSubmit={request} className="auth-form">
          <AuthInput label={t("auth.identifier")} icon={<UserIcon />} required autoComplete="username" autoCapitalize="none" value={identifier} onChange={(e) => setIdentifier(e.target.value)} placeholder={t("auth.identifierEg")} />
          <ErrorBox error={err} />
          <SubmitButton busy={busy}>{t("auth.sendCode")}</SubmitButton>
        </form>
      ) : (
        <form onSubmit={confirm} className="auth-form">
          {devCode && <Notice tone="warn">{t("auth.devCode", { code: devCode })}</Notice>}
          <Field label={t("auth.code")} inputMode="numeric" autoComplete="one-time-code" required value={code} onChange={(e) => setCode(e.target.value)} />
          <PasswordField label={t("auth.newPassword")} autoComplete="new-password" minLength={8} required value={pw} onChange={(e) => setPw(e.target.value)} hint={t("auth.passwordHint")} />
          <ErrorBox error={err} />
          <SubmitButton busy={busy}>{t("auth.resetPassword")}</SubmitButton>
        </form>
      )}
      <p className="auth-alt">
        <Link to="/login">{t("auth.backToLogin")}</Link>
      </p>
    </AuthLayout>
  );
}

/* ---- minimal line icons (stroke = currentColor) ---- */
const iconProps = { width: 20, height: 20, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true };

function UserIcon() {
  return (
    <svg {...iconProps}>
      <rect x="3" y="5" width="18" height="14" rx="2.5" />
      <path d="m3.5 7 8.5 6 8.5-6" />
    </svg>
  );
}
function LockIcon() {
  return (
    <svg {...iconProps}>
      <rect x="4.5" y="10.5" width="15" height="10" rx="2.5" />
      <path d="M8 10.5V7.5a4 4 0 0 1 8 0v3" />
    </svg>
  );
}
function EyeIcon() {
  return (
    <svg {...iconProps}>
      <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  );
}
function EyeOffIcon() {
  return (
    <svg {...iconProps}>
      <path d="M10.6 5.1A10.4 10.4 0 0 1 12 5c6.4 0 10 7 10 7a17.6 17.6 0 0 1-3.2 4.2M6.6 6.6C3.7 8.5 2 12 2 12s3.6 7 10 7a9.8 9.8 0 0 0 5.4-1.6" />
      <path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" />
      <path d="m3 3 18 18" />
    </svg>
  );
}
function ArrowIcon() {
  return (
    <svg {...iconProps} width={18} height={18} className="btn-arrow">
      <path d="M5 12h14M13 6l6 6-6 6" />
    </svg>
  );
}
