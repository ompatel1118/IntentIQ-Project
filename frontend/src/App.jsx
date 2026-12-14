import { useEffect, useState } from 'react'
import Dashboard from './pages/Dashboard.jsx'
import { api, clearAccessToken, setAccessToken } from './services/api.js'

const initialValues = { name: '', email: '', password: '', confirmPassword: '' }

function Brand({ compact = false }) {
  return (
    <a className={`brand${compact ? ' brand--compact' : ''}`} href="#home" aria-label="IntentIQ home">
      <span className="brand-mark" aria-hidden="true"><span /></span>
      <span className="brand-name">Intent<span>IQ</span></span>
    </a>
  )
}

function EyeIcon({ visible }) {
  return visible ? (
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3l18 18M10.6 10.6a2 2 0 002.8 2.8" /><path d="M9.9 5.2A10.7 10.7 0 0112 5c5.2 0 8.5 5.1 9 6-.3.6-1.5 2.5-3.7 3.9M6.2 6.2C4.1 7.6 2.8 9.7 3 11c.5.9 3.8 6 9 6 1 0 1.9-.2 2.7-.5" /></svg>
  ) : (
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12s3.3-6 9-6 9 6 9 6-3.3 6-9 6-9-6-9-6z" /><circle cx="12" cy="12" r="2.5" /></svg>
  )
}

function WelcomePanel({ mode }) {
  const isSignup = mode === 'signup'
  return (
    <aside className="welcome-panel" aria-label="IntentIQ introduction">
      <div className="welcome-art" aria-hidden="true">
        <span className="art-orbit art-orbit--one" />
        <span className="art-orbit art-orbit--two" />
        <span className="art-sphere art-sphere--large" />
        <span className="art-sphere art-sphere--small" />
        <span className="art-sphere art-sphere--tiny" />
        <svg className="art-ribbon" viewBox="0 0 720 520" preserveAspectRatio="none">
          <path d="M-40 405C105 300 168 455 303 345S510 160 760 230" />
          <path d="M-70 445C100 350 170 500 333 390S540 205 770 270" />
        </svg>
      </div>
      <div className="welcome-content">
        <Brand />
        <div className="welcome-copy" key={mode}>
          <div className="eyebrow"><span /> INTELLIGENCE, IN MOTION</div>
          <h1>{isSignup ? <>Make your next<br />move <em>informed.</em></> : <>See the signal.<br />Make your move.</>}</h1>
          <p>{isSignup
            ? 'Build a clearer picture of your market and bring your team into focus.'
            : 'Turn business signals into a clearer path to your next opportunity.'}</p>
        </div>
        <div className="welcome-footer"><span className="footer-rule" />Turning Business Signals Into Intelligent Decisions.</div>
      </div>
      <div className="welcome-glow" aria-hidden="true" />
    </aside>
  )
}

function Field({ id, label, type = 'text', value, onChange, error, placeholder, autoComplete, trailing, ...props }) {
  return (
    <div className={`field${error ? ' field--error' : ''}`}>
      <label htmlFor={id}>{label}</label>
      <div className="input-wrap">
        <input
          id={id}
          name={id}
          type={type}
          value={value}
          onChange={onChange}
          placeholder={placeholder}
          autoComplete={autoComplete}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? `${id}-error` : undefined}
          {...props}
        />
        {trailing}
      </div>
      {error && <p className="field-error" id={`${id}-error`} role="alert">{error}</p>}
    </div>
  )
}

function LoginScreen({ onAuthenticated, sessionMessage }) {
  const [mode, setMode] = useState('login')
  const [values, setValues] = useState(initialValues)
  const [errors, setErrors] = useState({})
  const [message, setMessage] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [visible, setVisible] = useState({ password: false, confirmPassword: false })
  const isSignup = mode === 'signup'

  function switchMode(nextMode) {
    setMode(nextMode)
    setErrors({})
    setMessage('')
    setValues(initialValues)
    setVisible({ password: false, confirmPassword: false })
  }

  function updateValue(event) {
    const { name, value } = event.target
    setValues((current) => ({ ...current, [name]: value }))
    setErrors((current) => ({
      ...current,
      [name]: '',
      ...(['password', 'confirmPassword'].includes(name) ? { confirmPassword: '' } : {}),
    }))
    setMessage('')
  }

  function validate() {
    const nextErrors = {}
    if (isSignup && values.name.trim().length < 2) nextErrors.name = 'Enter your name (at least 2 characters).'
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(values.email.trim())) nextErrors.email = 'Enter a valid email address.'
    if (isSignup && Array.from(values.password).length < 12) nextErrors.password = 'Use at least 12 characters for your password.'
    if (isSignup && !values.confirmPassword) nextErrors.confirmPassword = 'Confirm your password.'
    else if (isSignup && values.confirmPassword !== values.password) nextErrors.confirmPassword = 'Your passwords do not match.'
    setErrors(nextErrors)
    return Object.keys(nextErrors).length === 0
  }

  function handleSubmit(event) {
    event.preventDefault()
    setMessage('')
    if (!validate()) return
    setSubmitting(true)
    const request = isSignup
      ? api.register({ display_name: values.name.trim(), email: values.email.trim(), password: values.password })
      : api.login({ email: values.email.trim(), password: values.password })
    request
      .then((session) => {
        setAccessToken(session.access_token)
        setValues(initialValues)
        onAuthenticated(session)
      })
      .catch((error) => setMessage(error.message || 'Authentication failed. Please try again.'))
      .finally(() => setSubmitting(false))
  }

  function passwordToggle(field, label) {
    return (
      <button
        className="password-toggle"
        type="button"
        onClick={() => setVisible((current) => ({ ...current, [field]: !current[field] }))}
        aria-label={`${visible[field] ? 'Hide' : 'Show'} ${label.toLowerCase()}`}
        aria-pressed={visible[field]}
      >
        <EyeIcon visible={visible[field]} />
      </button>
    )
  }

  return (
    <main className={`auth-page${isSignup ? ' auth-page--signup' : ''}`}>
      <div className="auth-shell" data-mode={mode}>
        <WelcomePanel mode={mode} />
        <section className="form-panel" aria-label={isSignup ? 'Create an IntentIQ account' : 'Sign in to IntentIQ'}>
          <div className="mobile-brand"><Brand compact /></div>
          <div className="form-content" key={mode}>
            <div className="form-heading">
              <span className="form-kicker">{isSignup ? 'GET STARTED' : 'WELCOME BACK'}</span>
              <h2>{isSignup ? 'Create your account' : 'Sign in to your account'}</h2>
              <p>{isSignup ? 'Start making sense of your business signals.' : 'Enter your details to continue to IntentIQ.'}</p>
            </div>

            <form className="auth-form" onSubmit={handleSubmit} noValidate>
              {isSignup && <Field id="name" label="Full name" value={values.name} onChange={updateValue} error={errors.name} placeholder="Alex Morgan" autoComplete="name" required />}
              <Field id="email" label="Work email" type="email" value={values.email} onChange={updateValue} error={errors.email} placeholder="you@company.com" autoComplete="email" required />
              <Field id="password" label="Password" type={visible.password ? 'text' : 'password'} value={values.password} onChange={updateValue} error={errors.password} placeholder={isSignup ? 'At least 12 characters' : 'Your password'} autoComplete={isSignup ? 'new-password' : 'current-password'} minLength={isSignup ? 12 : undefined} required trailing={passwordToggle('password', 'password')} />
              {isSignup && <Field id="confirmPassword" label="Confirm password" type={visible.confirmPassword ? 'text' : 'password'} value={values.confirmPassword} onChange={updateValue} error={errors.confirmPassword} placeholder="Re-enter your password" autoComplete="new-password" required trailing={passwordToggle('confirmPassword', 'confirm password')} />}

              {!isSignup && <div className="form-options"><span className="session-duration">Sessions expire after 12 hours.</span><span className="future-link" title="Password recovery is not implemented yet">Forgot password?</span></div>}

              <button className="submit-button" type="submit" disabled={submitting}>
                <span>{submitting ? (isSignup ? 'Creating account…' : 'Signing in…') : (isSignup ? 'Create account' : 'Sign in')}</span>
                <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 10h11M10 5l5 5-5 5" /></svg>
              </button>
              {sessionMessage && <p className="form-notice" role="status">{sessionMessage}</p>}
              {message && <p className="form-notice form-notice--error" role="alert">{message}</p>}
              <p className="auth-switch">
                {isSignup ? 'Already have an account?' : 'New to IntentIQ?'}{' '}
                <a href={isSignup ? '#login' : '#signup'} onClick={(event) => { event.preventDefault(); switchMode(isSignup ? 'login' : 'signup') }}>
                  {isSignup ? 'Sign in' : 'Create an account'}
                </a>
              </p>
            </form>
          </div>
          <div className="form-bottom"><span className="secure-dot" /> Passwords are hashed by the API and never saved in this browser.</div>
        </section>
      </div>
      <p className="page-caption">INTENTIQ <span>·</span> BUSINESS SIGNALS, CLEARER DECISIONS</p>
    </main>
  )
}

export default function App() {
  const [session, setSession] = useState(null)
  const [sessionMessage, setSessionMessage] = useState('')

  useEffect(() => {
    function handleSessionExpired() {
      clearAccessToken()
      setSession(null)
      setSessionMessage('Your session expired. Sign in again to continue.')
    }
    window.addEventListener('intentiq:session-expired', handleSessionExpired)
    return () => window.removeEventListener('intentiq:session-expired', handleSessionExpired)
  }, [])

  useEffect(() => {
    if (!session?.expires_at) return undefined
    const delay = Math.max(Date.parse(session.expires_at) - Date.now(), 0)
    const timer = window.setTimeout(() => {
      clearAccessToken()
      setSession(null)
      setSessionMessage('Your session expired. Sign in again to continue.')
    }, delay)
    return () => window.clearTimeout(timer)
  }, [session])

  async function signOut() {
    try { await api.logout() } catch { /* Clear the browser token even if the API is unreachable. */ }
    clearAccessToken()
    setSession(null)
    setSessionMessage('You signed out.')
  }

  return session
    ? <Dashboard user={session.user} onLogout={signOut} />
    : <LoginScreen onAuthenticated={(nextSession) => { setSession(nextSession); setSessionMessage('') }} sessionMessage={sessionMessage} />
}
