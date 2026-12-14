import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../services/api.js'
import './dashboard.css'

const navItems = [
  { id: 'overview', label: 'Overview', mark: '◈' },
  { id: 'datasets', label: 'Datasets', mark: '▤' },
  { id: 'analytics', label: 'Analytics', mark: '⌁' },
  { id: 'intent', label: 'Intent & ML', mark: '✦' },
  { id: 'accounts', label: 'Accounts', mark: '◎' },
]

const blankAccount = {
  company_name: '', industry: '', website: '', employee_count: '',
  annual_revenue: '', country_region: '',
}

function formatDate(value) {
  if (!value) return '—'
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(value))
}

function formatNumber(value) {
  return value == null ? '—' : new Intl.NumberFormat().format(value)
}

function formatRevenue(value) {
  if (value == null) return '—'
  return String(value)
}

function ErrorBanner({ message, onRetry }) {
  if (!message) return null
  return <div className="dash-alert" role="alert"><span>{message}</span>{onRetry && <button onClick={onRetry}>Retry</button>}</div>
}

function MetricCard({ label, value, note, tone = '' }) {
  return <article className={`metric-card ${tone}`}><span className="metric-label">{label}</span><strong>{value}</strong>{note && <small>{note}</small>}</article>
}

function QualitySummary({ missing = {}, invalid = {} }) {
  const fields = [...new Set([...Object.keys(missing), ...Object.keys(invalid)])]
  const affected = fields.filter((field) => (missing[field] || 0) > 0 || (invalid[field] || 0) > 0)
  return <div className="quality-summary">
    <div className="quality-total"><span>Missing cells</span><strong>{formatNumber(Object.values(missing).reduce((sum, count) => sum + count, 0))}</strong></div>
    <div className="quality-total"><span>Invalid values</span><strong>{formatNumber(Object.values(invalid).reduce((sum, count) => sum + count, 0))}</strong></div>
    {affected.slice(0, 8).map((field) => <div className="quality-field" key={field}><b>{field}</b><span>{formatNumber(missing[field] || 0)} missing</span><span>{formatNumber(invalid[field] || 0)} invalid</span></div>)}
    {affected.length > 8 && <small className="muted">{affected.length - 8} additional fields have quality findings.</small>}
  </div>
}

function Distribution({ title, data }) {
  if (data == null) return <section className="dash-panel distribution-panel"><div className="panel-heading"><h3>{title}</h3></div><p className="muted">This field is not present in the selected dataset.</p></section>
  if (!data.items.length) return <section className="dash-panel distribution-panel"><div className="panel-heading"><h3>{title}</h3></div><p className="muted">No valid category values are available.</p></section>
  const maximum = Math.max(...data.items.map((item) => item.count), 1)
  return (
    <section className="dash-panel distribution-panel">
      <div className="panel-heading"><h3>{title}</h3><span>{formatNumber(data.distinct_values)} categories</span></div>
      <div className="distribution-list">
        {data.items.map((item) => <div className="distribution-row" key={item.value}>
          <div className="distribution-meta"><span title={item.value}>{item.value}</span><b>{formatNumber(item.count)}</b></div>
          <div className="bar-track"><span style={{ width: `${Math.max((item.count / maximum) * 100, 2)}%` }} /></div>
        </div>)}
      </div>
      {data.omitted_distinct_values > 0 && <small className="muted">{data.omitted_distinct_values} additional categories omitted by the API limit.</small>}
    </section>
  )
}

function AnalyticsContent({ analytics, loading }) {
  if (loading) return <div className="dash-loading" aria-live="polite">Loading dataset analytics…</div>
  if (!analytics) return <div className="dash-empty">Select a dataset to see its analytics.</div>
  const counts = analytics.record_counts
  const employee = analytics.employee_count
  const revenue = analytics.annual_revenue
  const website = analytics.website
  const completeness = analytics.profile_completeness
  return <>
    <div className="metric-grid analytics-metrics">
      <MetricCard label="Original rows" value={formatNumber(counts.original_rows)} note="CSV data rows" />
      <MetricCard label="Retained records" value={formatNumber(counts.retained_rows)} note={`${formatNumber(counts.duplicate_rows_removed)} exact duplicates removed`} tone="metric-violet" />
      <MetricCard label="Employee range" value={employee ? (employee.valid_count ? `${formatNumber(employee.minimum)} – ${formatNumber(employee.maximum)}` : 'No valid values') : 'Unavailable'} note={employee ? `${formatNumber(employee.valid_count)} valid · ${formatNumber(employee.missing_count)} missing · ${formatNumber(employee.invalid_count)} invalid` : 'Field not available'} />
      <MetricCard label="Annual revenue range" value={revenue ? (revenue.valid_count ? `${formatRevenue(revenue.minimum)} – ${formatRevenue(revenue.maximum)}` : 'No valid values') : 'Unavailable'} note={revenue ? `${formatNumber(revenue.valid_count)} valid · ${formatNumber(revenue.missing_count)} missing · ${formatNumber(revenue.invalid_count)} invalid · currency unspecified` : 'Field not available'} tone="metric-blue" />
      <MetricCard label="Website present" value={website ? formatNumber(website.present_count) : 'Unavailable'} note={website ? `${formatNumber(website.missing_count)} missing · ${formatNumber(website.invalid_count)} invalid` : 'Field not available'} />
      <MetricCard label="Profile completeness" value={completeness?.average == null ? 'Unavailable' : `${(completeness.average * 100).toFixed(1)}%`} note={completeness ? `${formatNumber(completeness.complete_records)} complete records · ${completeness.fields_available} fields available` : 'No canonical fields available'} tone="metric-violet" />
    </div>
    <div className="analytics-grid">
      <Distribution title="Industry distribution" data={analytics.industry_distribution} />
      <Distribution title="Country / region distribution" data={analytics.country_region_distribution} />
    </div>
    <section className="dash-panel quality-panel">
      <div className="panel-heading"><h3>Data quality</h3><span>Missing and invalid values from persisted records</span></div>
      {analytics.available_fields.length === 0
        ? <p className="muted">No supported canonical fields are available in this dataset.</p>
        : <div className="quality-grid">{analytics.available_fields.map((field) => <div className="quality-item" key={field}>
          <b>{field.replaceAll('_', ' ')}</b>
          <span>Missing <strong>{formatNumber(analytics.data_quality.missing_values[field] ?? 0)}</strong></span>
          <span>Invalid <strong>{formatNumber(analytics.data_quality.invalid_values[field] ?? 0)}</strong></span>
        </div>)}</div>}
    </section>
  </>
}

function AccountForm({ initial, saving, onCancel, onSave }) {
  const [values, setValues] = useState(() => ({
    ...blankAccount,
    ...Object.fromEntries(Object.entries(initial || {}).map(([key, value]) => [key, value == null ? '' : String(value)])),
  }))
  const [error, setError] = useState('')
  function change(event) { setValues((current) => ({ ...current, [event.target.name]: event.target.value })) }
  async function submit(event) {
    event.preventDefault()
    if (!values.company_name.trim()) { setError('Company name is required.'); return }
    const employeeInput = values.employee_count.trim()
    const employees = employeeInput === '' ? null : employeeInput.replace(/^0+(?=\d)/, '')
    const revenue = values.annual_revenue.trim() === '' ? null : values.annual_revenue.trim()
    if (employees !== null && (!/^\d+$/.test(employees) || employees.length > 19 || BigInt(employees) > 9223372036854775807n)) { setError('Employee count must be a whole number within the supported database range.'); return }
    if (revenue !== null && (!/^\+?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(revenue) || !Number.isFinite(Number(revenue)) || Number(revenue) < 0)) { setError('Annual revenue must be a finite nonnegative number.'); return }
    try {
      await onSave({
        company_name: values.company_name.trim(),
        industry: values.industry.trim() || null,
        website: values.website.trim() || null,
        employee_count: employees,
        annual_revenue: revenue,
        country_region: values.country_region.trim() || null,
      })
    } catch (reason) { setError(reason.message) }
  }
  return <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onCancel() }}>
    <section className="account-modal" role="dialog" aria-modal="true" aria-labelledby="account-form-title">
      <div className="panel-heading"><div><span className="section-kicker">ACCOUNT RECORD</span><h2 id="account-form-title">{initial ? 'Edit account' : 'Add account'}</h2></div><button className="icon-button" type="button" aria-label="Close form" onClick={onCancel}>×</button></div>
      <form className="account-form" onSubmit={submit}>
        {[
          ['company_name', 'Company name', 'text'], ['industry', 'Industry', 'text'], ['website', 'Website / domain', 'text'],
          ['employee_count', 'Employee count', 'text'], ['annual_revenue', 'Annual revenue', 'text'], ['country_region', 'Country / region', 'text'],
        ].map(([name, label, type]) => <label className="dash-field" key={name}>{label}<input name={name} type={type} inputMode={name === 'employee_count' ? 'numeric' : undefined} value={values[name]} onChange={change} required={name === 'company_name'} /></label>)}
        {error && <p className="inline-error" role="alert">{error}</p>}
        <div className="modal-actions"><button className="button-secondary" type="button" onClick={onCancel}>Cancel</button><button className="button-primary" disabled={saving}>{saving ? 'Saving…' : initial ? 'Save changes' : 'Create account'}</button></div>
      </form>
    </section>
  </div>
}

export default function Dashboard({ user, onLogout }) {
  const [active, setActive] = useState('overview')
  const [datasets, setDatasets] = useState([])
  const [datasetTotal, setDatasetTotal] = useState(0)
  const [accounts, setAccounts] = useState([])
  const [selectedId, setSelectedId] = useState('')
  const [dataset, setDataset] = useState(null)
  const [records, setRecords] = useState(null)
  const [analytics, setAnalytics] = useState(null)
  const [recordOffset, setRecordOffset] = useState(0)
  const [detailRetry, setDetailRetry] = useState(0)
  const [bootLoading, setBootLoading] = useState(true)
  const [detailLoading, setDetailLoading] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [connection, setConnection] = useState('checking')
  const [modalAccount, setModalAccount] = useState(null)
  const [accountSaving, setAccountSaving] = useState(false)
  const [busyAction, setBusyAction] = useState('')
  const [file, setFile] = useState(null)
  const [inspection, setInspection] = useState(null)
  const [cleanReport, setCleanReport] = useState(null)
  const [uploadBusy, setUploadBusy] = useState('')
  const [uploadError, setUploadError] = useState('')
  const [uploadSuccess, setUploadSuccess] = useState('')
  const [models, setModels] = useState([])
  const [predictions, setPredictions] = useState(null)
  const [mlBusy, setMlBusy] = useState('')
  const [demoBusy, setDemoBusy] = useState(false)

  const refresh = useCallback(async (preferredId = null) => {
    setBootLoading(true)
    setError('')
    try {
      const [healthResult, datasetResult, accountResult, modelResult] = await Promise.allSettled([
        api.health(),
        api.listDatasets(),
        api.listAccounts(),
        api.listModels(),
      ])
      if (healthResult.status === 'fulfilled') setConnection(healthResult.value.database?.status === 'connected' ? 'connected' : 'degraded')
      else setConnection('offline')
      if (datasetResult.status === 'rejected') throw datasetResult.reason
      if (accountResult.status === 'rejected') throw accountResult.reason
      const items = datasetResult.value.items || []
      setDatasets(items)
      setDatasetTotal(datasetResult.value.total)
      setAccounts(accountResult.value)
      if (modelResult.status === 'fulfilled') setModels(modelResult.value || [])
      const requested = preferredId == null ? selectedId : String(preferredId)
      const nextId = items.some((item) => String(item.id) === requested) ? requested : (items[0] ? String(items[0].id) : '')
      setSelectedId(nextId)
    } catch (reason) { setError(reason.message || 'Could not load workspace data.') }
    finally { setBootLoading(false) }
  }, [selectedId])

  useEffect(() => { refresh() }, []) // Initial workspace fetch only.

  useEffect(() => {
    if (!selectedId) { setDataset(null); setRecords(null); setAnalytics(null); return }
    let live = true
    setDetailLoading(true)
    setError('')
    Promise.all([api.getDataset(selectedId), api.getRecords(selectedId, 25, recordOffset), api.getAnalytics(selectedId)])
      .then(([nextDataset, nextRecords, nextAnalytics]) => {
        if (!live) return
        setDataset(nextDataset); setRecords(nextRecords); setAnalytics(nextAnalytics)
      })
      .catch((reason) => { if (live) { setError(reason.message || 'Could not load selected dataset.'); setDataset(null); setRecords(null); setAnalytics(null) } })
      .finally(() => { if (live) setDetailLoading(false) })
    return () => { live = false }
  }, [selectedId, recordOffset, detailRetry])

  const activeLabel = navItems.find((item) => item.id === active)?.label || 'Overview'
  const recordColumns = useMemo(() => {
    const first = records?.records?.[0]?.data
    return first ? Object.keys(first).slice(0, 8) : []
  }, [records])
  const retainedTotal = datasets.reduce((sum, item) => sum + item.cleaned_rows, 0)

  function announce(message) { setSuccess(message); setError(''); window.setTimeout(() => setSuccess(''), 4500) }
  async function saveAccount(payload, id) {
    setAccountSaving(true)
    try {
      if (id) await api.updateAccount(id, payload)
      else await api.createAccount(payload)
      setModalAccount(null)
      await refresh()
      announce(id ? 'Account changes saved.' : 'Account created.')
    } finally { setAccountSaving(false) }
  }
  async function removeAccount(account) {
    if (!window.confirm(`Delete ${account.company_name}? This cannot be undone.`)) return
    setBusyAction(`account-${account.id}`); setError('')
    try { await api.deleteAccount(account.id); await refresh(); announce('Account deleted.') }
    catch (reason) { setError(reason.message) }
    finally { setBusyAction('') }
  }
  async function removeDataset() {
    if (!dataset || !window.confirm(`Delete dataset “${dataset.original_filename}” and its stored records? This cannot be undone.`)) return
    setBusyAction(`dataset-${dataset.id}`); setError('')
    try {
      await api.deleteDataset(dataset.id)
      const remaining = datasets.filter((item) => item.id !== dataset.id)
      setDatasets(remaining); setDatasetTotal((total) => Math.max(0, total - 1))
      setSelectedId(remaining[0] ? String(remaining[0].id) : '')
      announce('Dataset and its records were deleted.')
    } catch (reason) { setError(reason.message) }
    finally { setBusyAction('') }
  }
  async function inspectFile() {
    if (!file) return
    setUploadBusy('inspect'); setUploadError(''); setUploadSuccess(''); setInspection(null); setCleanReport(null)
    try { setInspection(await api.inspectCsv(file)) }
    catch (reason) { setUploadError(reason.message) }
    finally { setUploadBusy('') }
  }
  async function cleanFile() {
    if (!file) return
    setUploadBusy('clean'); setUploadError(''); setUploadSuccess(''); setCleanReport(null)
    try { setCleanReport(await api.cleanCsv(file)) }
    catch (reason) { setUploadError(reason.message) }
    finally { setUploadBusy('') }
  }
  async function handleSeedDemo() {
    setDemoBusy(true); setError('')
    try {
      const result = await api.seedDemo()
      await refresh()
      announce(result.message)
    } catch (reason) {
      setError(reason.message || 'Could not load demo data.')
    } finally {
      setDemoBusy(false)
    }
  }
  async function handleTrainModel(payload) {
    setMlBusy('train'); setError('')
    try {
      const created = await api.trainModel(payload)
      setModels((current) => [created, ...current])
      announce(`Trained model “${created.name}” on ${formatNumber(created.training_rows)} rows.`)
      return created
    } catch (reason) {
      setError(reason.message || 'Model training failed.')
      return null
    } finally {
      setMlBusy('')
    }
  }
  async function handlePredictDataset(modelId, targetDatasetId) {
    setMlBusy('predict'); setError('')
    try {
      const result = await api.predictDataset(modelId, targetDatasetId)
      setPredictions(result)
      announce(`Scored ${formatNumber(result.total_scored)} dataset records with SHAP explanations.`)
    } catch (reason) {
      setError(reason.message || 'Prediction failed.')
    } finally {
      setMlBusy('')
    }
  }
  async function handlePredictAccounts(modelId) {
    setMlBusy('predict'); setError('')
    try {
      const result = await api.predictAccounts(modelId)
      setPredictions(result)
      announce(`Scored ${formatNumber(result.total_scored)} account records with SHAP explanations.`)
    } catch (reason) {
      setError(reason.message || 'Account scoring failed.')
    } finally {
      setMlBusy('')
    }
  }
  async function handleDeleteModel(model) {
    if (!window.confirm(`Delete trained model “${model.name}”?`)) return
    setMlBusy(`delete-${model.id}`); setError('')
    try {
      await api.deleteModel(model.id)
      setModels((current) => current.filter((item) => item.id !== model.id))
      if (predictions?.model_id === model.id) setPredictions(null)
      announce('Trained model deleted.')
    } catch (reason) {
      setError(reason.message || 'Could not delete model.')
    } finally {
      setMlBusy('')
    }
  }
  async function importFile() {
    if (!file || !cleanReport) return
    setUploadBusy('import'); setUploadError(''); setUploadSuccess('')
    try {
      const imported = await api.importCsv(file)
      setUploadSuccess(`Imported dataset “${imported.original_filename}” with ${formatNumber(imported.cleaned_rows)} retained records.`)
      setFile(null); setInspection(null); setCleanReport(null)
      const input = document.getElementById('dataset-csv-file'); if (input) input.value = ''
      await refresh(imported.id)
      setActive('datasets')
    } catch (reason) { setUploadError(reason.message) }
    finally { setUploadBusy('') }
  }

  return <main className="dashboard-shell">
    <aside className="dashboard-sidebar">
      <a className="dash-brand" href="#workspace" onClick={(event) => event.preventDefault()}><span className="dash-brand-mark">I</span><span>Intent<span>IQ</span><small>ACCOUNT INTELLIGENCE</small></span></a>
      <div className="workspace-label">WORKSPACE</div>
      <nav className="dash-nav" aria-label="Dashboard sections">{navItems.map((item) => <button key={item.id} className={active === item.id ? 'active' : ''} aria-current={active === item.id ? 'page' : undefined} onClick={() => { setActive(item.id); setError('') }}><span aria-hidden="true">{item.mark}</span>{item.label}{item.id === 'datasets' && <i>{datasetTotal}</i>}</button>)}</nav>
      <div className="sidebar-spacer" />
      <div className={`api-status api-status--${connection}`}><span />{connection === 'connected' ? 'API connected' : connection === 'degraded' ? 'API database unavailable' : connection === 'offline' ? 'API unavailable' : 'Checking API…'}</div>
      <div className="auth-limitation">You are signed in. Account and dataset requests are scoped to this user.</div>
      <button className="back-login" type="button" onClick={onLogout}>Sign out</button>
    </aside>

    <section className="dashboard-main">
      <header className="dashboard-topbar"><div className="breadcrumb">IntentIQ <span>/</span> {activeLabel}</div><div className="topbar-right"><span className="workspace-avatar">{user?.display_name?.slice(0, 1)?.toUpperCase() || 'IQ'}</span><span title={user?.email}>{user?.display_name || user?.email || 'Signed in'}</span><button className="topbar-signout" onClick={onLogout}>Sign out</button></div></header>
      <div className="dashboard-content">
        <div className="page-title-row"><div><span className="section-kicker">BUSINESS SIGNALS, CLEARER DECISIONS</span><h1>{activeLabel}</h1><p>{active === 'overview' ? 'A current view of your persisted datasets and account records.' : active === 'datasets' ? 'Inspect, clean, import and browse persisted CSV datasets.' : active === 'analytics' ? 'Descriptive statistics calculated from the selected dataset.' : active === 'intent' ? 'Train scikit-learn intent models, evaluate metrics, and rank accounts with SHAP.' : 'Manage the account records stored by the Accounts API.'}</p></div><div className="header-actions"><button className="button-secondary" disabled={demoBusy} onClick={handleSeedDemo}>{demoBusy ? 'Loading demo…' : '✦ Load demo data'}</button><button className="button-secondary refresh-button" onClick={() => refresh()}>↻ <span>Refresh data</span></button></div></div>
        <ErrorBanner message={error} onRetry={() => { void refresh(); setDetailRetry((value) => value + 1) }} />
        {success && <div className="dash-success" role="status">{success}</div>}
        {bootLoading ? <div className="dash-loading" aria-live="polite">Loading workspace data…</div> : <>
          {active === 'overview' && <>
            <div className="metric-grid overview-metrics">
              <MetricCard label="Persisted datasets" value={formatNumber(datasetTotal)} note="Stored cleaned datasets" tone="metric-violet" />
              <MetricCard label="Retained dataset records" value={formatNumber(retainedTotal)} note="Across the datasets listed by the API" />
              <MetricCard label="Account records" value={formatNumber(accounts.length)} note="Stored separately from datasets" tone="metric-blue" />
            </div>
            <section className="dash-panel selected-dataset-panel"><div className="panel-heading"><div><span className="section-kicker">DATASET SNAPSHOT</span><h2>Selected dataset</h2></div><DatasetSelect datasets={datasets} selectedId={selectedId} onChange={(value) => { setSelectedId(value); setRecordOffset(0) }} /></div>
              {!datasets.length ? <EmptyState title="No datasets yet" message="Inspect a CSV and import a cleaned dataset to see its analytics here." action="Go to Datasets" onClick={() => setActive('datasets')} /> : <AnalyticsContent analytics={analytics} loading={detailLoading} />}
            </section>
            <section className="dash-panel"><div className="panel-heading"><div><span className="section-kicker">RECENT DATASETS</span><h2>Dataset library</h2></div><button className="text-button" onClick={() => setActive('datasets')}>Manage datasets →</button></div><DatasetList datasets={datasets.slice(0, 5)} selectedId={selectedId} onSelect={(id) => { setSelectedId(String(id)); setActive('datasets') }} /></section>
          </>}
          {active === 'datasets' && <DatasetsSection
            datasets={datasets} selectedId={selectedId} onSelect={(value) => { setSelectedId(value); setRecordOffset(0) }}
            file={file} setFile={(next) => { setFile(next); setInspection(null); setCleanReport(null); setUploadError(''); setUploadSuccess('') }}
            inspection={inspection} cleanReport={cleanReport} uploadBusy={uploadBusy} uploadError={uploadError} uploadSuccess={uploadSuccess}
            onInspect={inspectFile} onClean={cleanFile} onImport={importFile} dataset={dataset} records={records} recordColumns={recordColumns}
            detailLoading={detailLoading} recordOffset={recordOffset} setRecordOffset={setRecordOffset} onDelete={removeDataset} busyAction={busyAction}
          />}
          {active === 'analytics' && <section className="dash-panel analytics-page-panel"><div className="panel-heading analytics-picker"><div><span className="section-kicker">DATASET ANALYTICS</span><h2>Descriptive account signals</h2></div><DatasetSelect datasets={datasets} selectedId={selectedId} onChange={(value) => { setSelectedId(value); setRecordOffset(0) }} /></div>
            {!datasets.length ? <EmptyState title="No dataset analytics" message="Import a persisted dataset before viewing descriptive analytics." action="Go to Datasets" onClick={() => setActive('datasets')} /> : <AnalyticsContent analytics={analytics} loading={detailLoading} />}
          </section>}
          {active === 'intent' && <IntentMlSection
            datasets={datasets}
            accounts={accounts}
            models={models}
            predictions={predictions}
            mlBusy={mlBusy}
            onTrain={handleTrainModel}
            onPredictDataset={handlePredictDataset}
            onPredictAccounts={handlePredictAccounts}
            onDeleteModel={handleDeleteModel}
            onSeedDemo={handleSeedDemo}
            demoBusy={demoBusy}
          />}
          {active === 'accounts' && <section className="dash-panel accounts-panel"><div className="panel-heading"><div><span className="section-kicker">ACCOUNT RECORDS</span><h2>Accounts</h2><p>Account records are independent of persisted dataset rows.</p></div><button className="button-primary" onClick={() => setModalAccount({ ...blankAccount })}>＋ Add account</button></div>
            {!accounts.length ? <EmptyState title="No account records" message="Create an account to add a record to the Accounts API." action="Add account" onClick={() => setModalAccount({ ...blankAccount })} /> : <div className="table-scroll"><table className="account-table"><thead><tr><th>Company</th><th>Industry</th><th>Employees</th><th>Annual revenue</th><th>Country / region</th><th>Website</th><th>Actions</th></tr></thead><tbody>{accounts.map((account) => <tr key={account.id}><td><strong>{account.company_name}</strong><small>Created {formatDate(account.created_at)}</small></td><td>{account.industry || '—'}</td><td>{formatNumber(account.employee_count)}</td><td>{formatRevenue(account.annual_revenue)}</td><td>{account.country_region || '—'}</td><td>{account.website ? <a href={account.website.startsWith('http') ? account.website : `https://${account.website}`} target="_blank" rel="noreferrer">{account.website}</a> : '—'}</td><td><div className="row-actions"><button onClick={() => setModalAccount(account)}>Edit</button><button className="danger-text" disabled={busyAction === `account-${account.id}`} onClick={() => removeAccount(account)}>{busyAction === `account-${account.id}` ? 'Deleting…' : 'Delete'}</button></div></td></tr>)}</tbody></table></div>}
          </section>}
        </>}
      </div>
    </section>
    {modalAccount && <AccountForm initial={modalAccount.id ? modalAccount : null} saving={accountSaving} onCancel={() => setModalAccount(null)} onSave={(payload) => saveAccount(payload, modalAccount.id)} />}
  </main>
}

function DatasetSelect({ datasets, selectedId, onChange }) {
  return <label className="dataset-select-label"><span className="sr-only">Select dataset</span><select value={selectedId} onChange={(event) => onChange(event.target.value)} disabled={!datasets.length}><option value="">Select dataset</option>{datasets.map((item) => <option key={item.id} value={item.id}>{item.original_filename}</option>)}</select></label>
}

function DatasetList({ datasets, selectedId, onSelect }) {
  if (!datasets.length) return <p className="muted">No persisted datasets are available.</p>
  return <div className="dataset-list">{datasets.map((item) => <button className={`dataset-list-item ${String(item.id) === selectedId ? 'selected' : ''}`} key={item.id} onClick={() => onSelect(item.id)}><span className="dataset-file-icon">CSV</span><span className="dataset-list-name"><strong>{item.original_filename}</strong><small>{formatDate(item.created_at)} · {formatNumber(item.cleaned_rows)} retained records</small></span><span className={`status-pill ${item.status === 'completed' ? 'status-ok' : 'status-warn'}`}>{item.status === 'completed' ? 'Complete' : 'Review errors'}</span><span className="dataset-chevron">›</span></button>)}</div>
}

function EmptyState({ title, message, action, onClick }) {
  return <div className="empty-state"><span className="empty-orb">◈</span><h3>{title}</h3><p>{message}</p>{action && <button className="button-secondary" onClick={onClick}>{action}</button>}</div>
}

function DatasetsSection(props) {
  const { datasets, selectedId, onSelect, file, setFile, inspection, cleanReport, uploadBusy, uploadError, uploadSuccess, onInspect, onClean, onImport, dataset, records, recordColumns, detailLoading, recordOffset, setRecordOffset, onDelete, busyAction } = props
  return <div className="datasets-layout">
    <div className="datasets-primary">
      <section className="dash-panel upload-panel"><div className="panel-heading"><div><span className="section-kicker">CSV WORKFLOW</span><h2>Inspect and import a dataset</h2><p>Review the source report and cleaning preview before persisting retained records.</p></div><span className="step-count">3 STEPS</span></div>
        <label className="upload-drop"><span className="upload-icon">↑</span><strong>{file ? file.name : 'Choose a CSV file'}</strong><small>{file ? `${formatNumber(file.size)} bytes selected` : 'CSV only · Maximum file size 10 MiB'}</small><input id="dataset-csv-file" type="file" accept=".csv,text/csv,application/csv" onChange={(event) => setFile(event.target.files?.[0] || null)} /></label>
        <div className="upload-steps"><button className="button-secondary" disabled={!file || Boolean(uploadBusy)} onClick={onInspect}>{uploadBusy === 'inspect' ? 'Inspecting…' : '1 · Inspect CSV'}</button><button className="button-secondary" disabled={!file || Boolean(uploadBusy)} onClick={onClean}>{uploadBusy === 'clean' ? 'Cleaning preview…' : '2 · Clean preview'}</button><button className="button-primary" disabled={!file || !cleanReport || Boolean(uploadBusy)} onClick={onImport}>{uploadBusy === 'import' ? 'Importing…' : '3 · Import cleaned rows'}</button></div>
        {uploadError && <ErrorBanner message={uploadError} />}{uploadSuccess && <div className="dash-success" role="status">{uploadSuccess}</div>}
        {inspection && <section className="report-card"><div className="panel-heading"><div><span className="section-kicker">INSPECTION REPORT</span><h3>{inspection.original_filename}</h3></div><span className="status-pill status-ok">Validated</span></div><div className="report-stats"><span><b>{formatNumber(inspection.rows)}</b> rows</span><span><b>{formatNumber(inspection.columns)}</b> columns</span><span><b>{formatNumber(inspection.duplicate_rows)}</b> duplicate rows</span></div><div className="report-columns">{inspection.column_names.map((name) => <span key={name}>{name}<small>{inspection.column_types[name]} · {formatNumber(inspection.missing_values[name] || 0)} missing</small></span>)}</div><PreviewTable rows={inspection.preview} columns={inspection.column_names} /></section>}
        {cleanReport && <section className="report-card cleaning-report"><div className="panel-heading"><div><span className="section-kicker">CLEANING PREVIEW</span><h3>Review before import</h3></div><span className={`status-pill ${cleanReport.status === 'completed' ? 'status-ok' : 'status-warn'}`}>{cleanReport.status === 'completed' ? 'Ready' : 'Contains invalid values'}</span></div><div className="report-stats"><span><b>{formatNumber(cleanReport.original_rows)}</b> source rows</span><span><b>{formatNumber(cleanReport.cleaned_rows)}</b> retained</span><span><b>{formatNumber(cleanReport.duplicate_rows_removed)}</b> duplicates removed</span></div><QualitySummary missing={cleanReport.missing_values} invalid={cleanReport.invalid_values} /><div className="mapping-list">{Object.entries(cleanReport.column_mapping).map(([source, target]) => <span key={source}>{source}<b>→</b>{target}</span>)}</div>{Object.entries(cleanReport.invalid_values).some(([, count]) => count > 0) && <p className="muted">Invalid values are retained for review and will be reported in dataset quality metrics. Import uses the backend's persisted cleaning rules.</p>}<PreviewTable rows={cleanReport.preview} columns={cleanReport.cleaned_columns ? Object.values(cleanReport.column_mapping) : []} /></section>}
      </section>
      <section className="dash-panel"><div className="panel-heading"><div><span className="section-kicker">PERSISTED DATA</span><h2>Dataset library <span className="count-chip">{datasets.length}</span></h2></div></div><DatasetList datasets={datasets} selectedId={selectedId} onSelect={onSelect} /></section>
    </div>
    <div className="datasets-secondary">
      <section className="dash-panel selected-summary"><div className="panel-heading"><div><span className="section-kicker">SELECTED DATASET</span><h2>Details</h2></div>{dataset && <button className="danger-button" disabled={busyAction === `dataset-${dataset.id}`} onClick={onDelete}>{busyAction === `dataset-${dataset.id}` ? 'Deleting…' : 'Delete'}</button>}</div>
        {detailLoading ? <div className="dash-loading">Loading dataset…</div> : !dataset ? <p className="muted">Select a dataset from the library.</p> : <><h3 className="selected-filename">{dataset.original_filename}</h3><dl className="detail-list"><div><dt>Imported</dt><dd>{formatDate(dataset.created_at)}</dd></div><div><dt>Original rows</dt><dd>{formatNumber(dataset.original_rows)}</dd></div><div><dt>Retained rows</dt><dd>{formatNumber(dataset.cleaned_rows)}</dd></div><div><dt>Duplicates removed</dt><dd>{formatNumber(dataset.duplicate_rows_removed)}</dd></div><div><dt>Columns</dt><dd>{formatNumber(dataset.cleaned_columns)}</dd></div><div><dt>Status</dt><dd>{dataset.status === 'completed' ? 'Complete' : 'Contains invalid values'}</dd></div></dl><DatasetSelect datasets={datasets} selectedId={selectedId} onChange={onSelect} /></>}
      </section>
      <section className="dash-panel records-panel"><div className="panel-heading"><div><span className="section-kicker">RECORD BROWSER</span><h2>Cleaned records</h2></div>{records && <span className="muted">{formatNumber(records.total)} total</span>}</div>
        {detailLoading ? <div className="dash-loading">Loading records…</div> : !records?.records?.length ? <p className="muted">No records on this page.</p> : <><div className="records-table-wrap"><table className="records-table"><thead><tr><th>Source row</th>{recordColumns.map((column) => <th key={column}>{column}</th>)}</tr></thead><tbody>{records.records.map((record) => <tr key={record.source_row_number}><td>{record.source_row_number}</td>{recordColumns.map((column) => <td key={column}>{displayValue(record.data[column])}</td>)}</tr>)}</tbody></table></div><div className="pagination"><button className="button-secondary" disabled={recordOffset === 0} onClick={() => setRecordOffset(Math.max(0, recordOffset - 25))}>Previous</button><span>{records.total ? `${recordOffset + 1}–${Math.min(recordOffset + records.records.length, records.total)} of ${records.total}` : '0 records'}</span><button className="button-secondary" disabled={recordOffset + 25 >= records.total} onClick={() => setRecordOffset(recordOffset + 25)}>Next</button></div></>}
      </section>
    </div>
  </div>
}

function displayValue(value) {
  if (value == null) return '—'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function PreviewTable({ rows, columns }) {
  if (!rows?.length) return <p className="muted">No preview rows are available.</p>
  const keys = columns?.length ? columns.slice(0, 6) : Object.keys(rows[0]).slice(0, 6)
  return <div className="preview-wrap"><table className="records-table"><thead><tr>{keys.map((key) => <th key={key}>{key}</th>)}</tr></thead><tbody>{rows.slice(0, 5).map((row, index) => <tr key={index}>{keys.map((key) => <td key={key}>{displayValue(row[key])}</td>)}</tr>)}</tbody></table></div>
}

function IntentMlSection({ datasets, accounts, models, predictions, mlBusy, onTrain, onPredictDataset, onPredictAccounts, onDeleteModel, onSeedDemo, demoBusy }) {
  const [trainDatasetId, setTrainDatasetId] = useState(() => datasets[0]?.id ? String(datasets[0].id) : '')
  const [targetColumn, setTargetColumn] = useState('converted')
  const [algorithm, setAlgorithm] = useState('random_forest')
  const [modelName, setModelName] = useState('')
  const [scoreModelId, setScoreModelId] = useState(() => models[0]?.id ? String(models[0].id) : '')
  const [scoreDatasetId, setScoreDatasetId] = useState(() => datasets[1]?.id ? String(datasets[1].id) : (datasets[0]?.id ? String(datasets[0].id) : ''))

  useEffect(() => {
    if (!trainDatasetId && datasets[0]?.id) setTrainDatasetId(String(datasets[0].id))
    if (!scoreDatasetId && datasets[0]?.id) setScoreDatasetId(String(datasets[0].id))
  }, [datasets, trainDatasetId, scoreDatasetId])

  useEffect(() => {
    if (!scoreModelId && models[0]?.id) setScoreModelId(String(models[0].id))
  }, [models, scoreModelId])

  async function submitTrain(event) {
    event.preventDefault()
    if (!trainDatasetId || !targetColumn.trim()) return
    const created = await onTrain({
      dataset_id: Number(trainDatasetId),
      target_column: targetColumn.trim(),
      algorithm,
      name: modelName.trim() || null,
    })
    if (created?.id) {
      setScoreModelId(String(created.id))
      setModelName('')
    }
  }

  return (
    <>
      <div className="ml-grid">
        <section className="dash-panel">
          <div className="panel-heading">
            <div>
              <span className="section-kicker">MODEL TRAINING</span>
              <h2>Train intent model</h2>
              <p>Fits a scikit-learn pipeline with median/mode imputation, scaling, and one-hot encoding.</p>
            </div>
          </div>
          {!datasets.length ? (
            <EmptyState title="No datasets for training" message="Load demo data or import a labeled CSV dataset first." action={demoBusy ? 'Loading…' : 'Load demo data'} onClick={onSeedDemo} />
          ) : (
            <form className="ml-form" onSubmit={submitTrain}>
              <label className="dash-field">
                Training dataset
                <select value={trainDatasetId} onChange={(e) => setTrainDatasetId(e.target.value)}>
                  {datasets.map((d) => <option key={d.id} value={d.id}>{d.original_filename} ({formatNumber(d.cleaned_rows)} rows)</option>)}
                </select>
              </label>
              <div className="ml-form-row">
                <label className="dash-field">
                  Binary target column
                  <input value={targetColumn} onChange={(e) => setTargetColumn(e.target.value)} placeholder="converted" required />
                </label>
                <label className="dash-field">
                  Algorithm
                  <select value={algorithm} onChange={(e) => setAlgorithm(e.target.value)}>
                    <option value="random_forest">Random Forest</option>
                    <option value="gradient_boosting">Gradient Boosting</option>
                    <option value="logistic_regression">Logistic Regression</option>
                  </select>
                </label>
              </div>
              <label className="dash-field">
                Model name (optional)
                <input value={modelName} onChange={(e) => setModelName(e.target.value)} placeholder="e.g. Q4 Enterprise Intent Model" />
              </label>
              <button className="button-primary" type="submit" disabled={Boolean(mlBusy) || !trainDatasetId}>
                {mlBusy === 'train' ? 'Training & evaluating…' : 'Train & evaluate model'}
              </button>
            </form>
          )}
        </section>

        <section className="dash-panel">
          <div className="panel-heading">
            <div>
              <span className="section-kicker">TRAINED MODELS</span>
              <h2>Evaluated models <span className="count-chip">{models.length}</span></h2>
            </div>
          </div>
          {!models.length ? (
            <p className="muted">No trained models yet. Train a model on a labeled dataset (such as the demo dataset with target <code>converted</code>).</p>
          ) : (
            <div className="model-list">
              {models.map((m) => (
                <article className="model-card" key={m.id}>
                  <div className="panel-heading" style={{ marginBottom: 8 }}>
                    <div>
                      <strong>{m.name}</strong>
                      <div className="muted">{m.algorithm.replace('_', ' ')} · Target: <code>{m.target_column}</code> · {formatNumber(m.training_rows)} rows ({m.metrics.evaluation_method.replaceAll('_', ' ')})</div>
                    </div>
                    <button className="danger-button" disabled={mlBusy === `delete-${m.id}`} onClick={() => onDeleteModel(m)}>
                      {mlBusy === `delete-${m.id}` ? 'Deleting…' : 'Delete'}
                    </button>
                  </div>
                  <div className="model-metrics-row">
                    <span className="metric-chip">ROC-AUC<b>{m.metrics.roc_auc != null ? m.metrics.roc_auc.toFixed(3) : 'N/A'}</b></span>
                    <span className="metric-chip">Accuracy<b>{(m.metrics.accuracy * 100).toFixed(1)}%</b></span>
                    <span className="metric-chip">Precision<b>{(m.metrics.precision * 100).toFixed(1)}%</b></span>
                    <span className="metric-chip">Recall<b>{(m.metrics.recall * 100).toFixed(1)}%</b></span>
                    <span className="metric-chip">F1<b>{(m.metrics.f1 * 100).toFixed(1)}%</b></span>
                  </div>
                  {m.metrics.feature_importance?.length > 0 && (
                    <div className="distribution-list" style={{ marginTop: 10 }}>
                      {m.metrics.feature_importance.slice(0, 4).map((fi) => (
                        <div className="distribution-row" key={fi.feature}>
                          <div className="distribution-meta"><span>{fi.feature}</span><b>{(fi.importance * 100).toFixed(1)}%</b></div>
                          <div className="bar-track"><span style={{ width: `${Math.max(fi.importance * 100, 3)}%` }} /></div>
                        </div>
                      ))}
                    </div>
                  )}
                  {m.limitations?.length > 0 && (
                    <p className="muted" style={{ marginTop: 8, marginBottom: 0 }}>{m.limitations.join(' ')}</p>
                  )}
                </article>
              ))}
            </div>
          )}
        </section>
      </div>

      <section className="dash-panel">
        <div className="panel-heading">
          <div>
            <span className="section-kicker">PREDICTION, RANKING & SHAP</span>
            <h2>Score accounts &amp; datasets</h2>
            <p>Rank opportunities by predicted purchase probability with per-account SHAP explanations and grounded next steps.</p>
          </div>
        </div>
        {!models.length ? (
          <p className="muted">Train a model above before scoring datasets or accounts.</p>
        ) : (
          <div className="ml-form-row" style={{ alignItems: 'end', marginBottom: 16 }}>
            <label className="dash-field">
              Active model
              <select value={scoreModelId} onChange={(e) => setScoreModelId(e.target.value)}>
                {models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              </select>
            </label>
            <div className="header-actions">
              <label className="dash-field" style={{ flex: 1 }}>
                Dataset to score
                <select value={scoreDatasetId} onChange={(e) => setScoreDatasetId(e.target.value)} disabled={!datasets.length}>
                  {datasets.map((d) => <option key={d.id} value={d.id}>{d.original_filename}</option>)}
                </select>
              </label>
              <button className="button-primary" disabled={!scoreModelId || !scoreDatasetId || Boolean(mlBusy)} onClick={() => onPredictDataset(Number(scoreModelId), Number(scoreDatasetId))}>
                {mlBusy === 'predict' ? 'Scoring…' : 'Score dataset'}
              </button>
              <button className="button-secondary" disabled={!scoreModelId || !accounts.length || Boolean(mlBusy)} onClick={() => onPredictAccounts(Number(scoreModelId))}>
                Score accounts ({accounts.length})
              </button>
            </div>
          </div>
        )}

        {predictions && (
          <>
            <div className="metric-grid" style={{ marginBottom: 14 }}>
              <MetricCard label="High intent (≥70%)" value={formatNumber(predictions.tier_counts.High || 0)} note="Immediate outreach" tone="metric-violet" />
              <MetricCard label="Medium intent (40–69%)" value={formatNumber(predictions.tier_counts.Medium || 0)} note="Active nurture" tone="metric-blue" />
              <MetricCard label="Low intent (<40%)" value={formatNumber(predictions.tier_counts.Low || 0)} note="Automated cadence" />
            </div>
            <div className="table-scroll">
              <table className="account-table">
                <thead>
                  <tr>
                    <th>Rank</th>
                    <th>Company</th>
                    <th>Intent Score</th>
                    <th>Tier</th>
                    <th>Top SHAP Drivers</th>
                    <th>Actionable Recommendations</th>
                  </tr>
                </thead>
                <tbody>
                  {predictions.predictions.slice(0, 50).map((row) => (
                    <tr key={`${row.rank}-${row.entity_id}`}>
                      <td><b>#{row.rank}</b></td>
                      <td>
                        <strong>{row.company_name}</strong>
                        <small>{[row.industry, row.country_region].filter(Boolean).join(' · ') || '—'}</small>
                      </td>
                      <td><strong>{row.intent_score}%</strong><small>{(row.intent_probability * 100).toFixed(1)}% prob</small></td>
                      <td><span className={`tier-pill tier-${row.priority_tier}`}>{row.priority_tier}</span></td>
                      <td style={{ whiteSpace: 'normal', maxWidth: 320 }}>
                        <div className="shap-list">
                          {row.top_drivers.slice(0, 3).map((d) => (
                            <span key={d.feature} className={`shap-pill ${d.direction === 'positive' ? 'shap-pos' : 'shap-neg'}`}>
                              {d.feature}: {d.shap_value >= 0 ? '+' : ''}{d.shap_value.toFixed(3)}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td style={{ whiteSpace: 'normal', maxWidth: 340 }}>
                        <ul className="rec-list">
                          {row.recommendations.map((rec, i) => <li key={i}>{rec}</li>)}
                        </ul>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </>
  )
}

