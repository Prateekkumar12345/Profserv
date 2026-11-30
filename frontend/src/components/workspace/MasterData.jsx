import { useEffect, useMemo, useState } from 'react'
import {
  getMaster,
  listMasters,
  listPrompts,
  updateMasterFields,
} from '../../api/documentManagement'
import { useAsync } from '../../hooks/useAsync'
import Spinner from '../Spinner'

const DATA_TYPES = ['STRING', 'NUMBER', 'BOOLEAN', 'DATE', 'DATETIME', 'ARRAY', 'OBJECT']

const HINT_FIELDS = [
  {
    key: 'investigationHeadingHints',
    label: 'Investigation heading hints',
    placeholder: 'Investigation, Test, Parameter, Analyte',
  },
  {
    key: 'resultHeadingHints',
    label: 'Result / value heading hints',
    placeholder: 'Result, Value, Observed Value, Reading',
  },
  {
    key: 'referenceRangeHeadingHints',
    label: 'Reference range heading hints',
    placeholder: 'Reference Range, Normal Range, Desirable Level',
  },
]

let draftCounter = 0
const nextKey = () => `field-${Date.now()}-${++draftCounter}`

function textToNames(value) {
  return String(value || '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
}

function toDraftHints(hints = {}) {
  return Object.fromEntries(
    HINT_FIELDS.map(({ key }) => [key, textToNames(hints?.[key]).join(', ')]),
  )
}

function hintsToPayload(draft = {}) {
  return Object.fromEntries(
    HINT_FIELDS.map(({ key }) => [key, textToNames(draft[key])]),
  )
}

function hasHints(hints) {
  return HINT_FIELDS.some(({ key }) => (hints?.[key] || []).length)
}

function toDraftFields(fields = []) {
  return fields.map((field) => ({
    fieldCode: field.fieldCode || '',
    fieldName: field.fieldName || '',
    dataType: field.dataType || 'STRING',
    _key: nextKey(),
    recognizedNames: [...(field.recognizedNames || [])],
    unit: field.unit
      ? {
          standardUnit: field.unit.standardUnit || '',
          acceptedUnits: [...(field.unit.acceptedUnits || [])],
        }
      : null,
  }))
}

function blankField() {
  return {
    _key: nextKey(),
    fieldCode: '',
    fieldName: '',
    dataType: 'STRING',
    recognizedNames: [],
    unit: null,
  }
}

function patchUnit(field, key, value) {
  const current = field.unit || { standardUnit: '', acceptedUnits: [] }
  const next = {
    ...current,
    [key]: key === 'acceptedUnits' ? textToNames(value) : value,
  }
  if (!String(next.standardUnit || '').trim() && !next.acceptedUnits.length) return null
  return {
    standardUnit: String(next.standardUnit || '').trim(),
    acceptedUnits: next.acceptedUnits,
  }
}

function matchesSearch(field, term) {
  if (!term) return true
  const values = [
    field.fieldName,
    field.fieldCode,
    field.dataType,
    field.unit?.standardUnit,
    ...(field.recognizedNames || []),
    ...(field.unit?.acceptedUnits || []),
  ]
  return values.some((value) => String(value || '').toLowerCase().includes(term))
}

function toggleKey(setter, key) {
  setter((current) => {
    const next = new Set(current)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    return next
  })
}

function viewFieldKey(field, index) {
  return `${field.fieldCode || 'field'}-${index}`
}

function ChipList({ items, empty = '—', variant = '' }) {
  if (!items?.length) return <span className="muted">{empty}</span>
  return (
    <span className={`chip-list${variant ? ` chip-list--${variant}` : ''}`}>
      {items.map((item, index) => (
        <span className="ui-chip" key={`${item}-${index}`}>
          {item}
        </span>
      ))}
    </span>
  )
}

function FieldRow({ field, index, expanded, onToggle }) {
  const aliases = field.recognizedNames || []

  return (
    <article className={`master-field-row${expanded ? ' is-expanded' : ''}`}>
      <button
        type="button"
        className="master-field-row__toggle"
        aria-expanded={expanded}
        onClick={onToggle}
      >
        <span className="master-field-row__number">{String(index + 1).padStart(2, '0')}</span>
        <span className="master-field-row__main">
          <strong>{field.fieldName || 'Untitled field'}</strong>
          <code>{field.fieldCode || 'NO_CODE'}</code>
        </span>
        <span className="expand-chevron">{expanded ? '⌃' : '⌄'}</span>
      </button>

      {expanded && (
        <div className="master-field-row__body">
          <div className="master-field-row__section">
            <span className="master-field-row__label">Data type</span>
            <ChipList items={field.dataType ? [field.dataType] : []} empty="—" />
          </div>

          <div className="master-field-row__section">
            <span className="master-field-row__label">Recognized names</span>
            <ChipList items={aliases} empty="No aliases configured" />
          </div>

          <div className="master-field-row__grid">
            <div className="master-field-row__section">
              <span className="master-field-row__label">Standard unit</span>
              <span className="master-field-row__value">
                {field.unit?.standardUnit || <span className="muted">Not set</span>}
              </span>
            </div>
            <div className="master-field-row__section">
              <span className="master-field-row__label">Accepted units</span>
              <ChipList items={field.unit?.acceptedUnits} empty="None" />
            </div>
          </div>
        </div>
      )}
    </article>
  )
}

function FieldEditorRow({ field, index, expanded, onToggle, onChange, onDelete }) {
  const incomplete = !String(field.fieldName || '').trim() || !String(field.fieldCode || '').trim()

  return (
    <article className={`field-editor-row${expanded ? ' is-expanded' : ''}`}>
      <div className="field-editor-row__head">
        <button
          type="button"
          className="field-editor-row__toggle"
          aria-expanded={expanded}
          onClick={onToggle}
        >
          <span className="field-editor-row__number">{index + 1}</span>
          <span className="field-editor-row__main">
            <strong>{field.fieldName || 'New field'}</strong>
            <code>{field.fieldCode || 'NO CODE'}</code>
            {incomplete && <span className="field-editor-row__flag">Needs details</span>}
          </span>
          <span className="expand-chevron">{expanded ? '⌃' : '⌄'}</span>
        </button>
        <button type="button" className="button button--small button--danger" onClick={onDelete}>
          Remove
        </button>
      </div>

      {expanded && (
        <div className="field-editor-row__body">
          <div className="field-editor-grid">
            <label className="field">
              <span>Field name</span>
              <input
                className="input"
                value={field.fieldName}
                placeholder="e.g. Haemoglobin"
                onChange={(event) => onChange({ fieldName: event.target.value })}
              />
            </label>
            <label className="field">
              <span>Field code</span>
              <input
                className="input"
                value={field.fieldCode}
                placeholder="e.g. HAEMOGLOBIN"
                onChange={(event) => onChange({ fieldCode: event.target.value.toUpperCase() })}
              />
            </label>
            <label className="field">
              <span>Data type</span>
              <select
                className="select"
                value={field.dataType}
                onChange={(event) => onChange({ dataType: event.target.value })}
              >
                {DATA_TYPES.map((type) => (
                  <option key={type} value={type}>{type}</option>
                ))}
              </select>
            </label>
            <label className="field field-editor-grid__wide">
              <span>Recognized names</span>
              <input
                className="input"
                value={textToNames(field.recognizedNames).join(', ')}
                placeholder="Hb, Hemoglobin, HGB"
                onChange={(event) => onChange({ recognizedNames: textToNames(event.target.value) })}
              />
              <small className="field__hint">Comma-separated aliases used for matching.</small>
            </label>
            <label className="field">
              <span>Standard unit</span>
              <input
                className="input"
                value={field.unit?.standardUnit || ''}
                placeholder="g/dL"
                onChange={(event) => onChange({ unit: patchUnit(field, 'standardUnit', event.target.value) })}
              />
            </label>
            <label className="field field-editor-grid__wide">
              <span>Accepted units</span>
              <input
                className="input"
                value={textToNames(field.unit?.acceptedUnits).join(', ')}
                placeholder="gm/dL, g/dl"
                onChange={(event) => onChange({ unit: patchUnit(field, 'acceptedUnits', event.target.value) })}
              />
              <small className="field__hint">Comma-separated unit variations found in reports.</small>
            </label>
          </div>
        </div>
      )}
    </article>
  )
}

export default function MasterData() {
  const masters = useAsync()
  const detail = useAsync()

  const [documentType, setDocumentType] = useState('')
  const [appliedType, setAppliedType] = useState('')
  const [selectedId, setSelectedId] = useState('')
  const [fieldSearch, setFieldSearch] = useState('')
  const [expandedViewKeys, setExpandedViewKeys] = useState(() => new Set())
  const [expandedDraftKeys, setExpandedDraftKeys] = useState(() => new Set())
  const [editMode, setEditMode] = useState(false)
  const [draftName, setDraftName] = useState('')
  const [draftFields, setDraftFields] = useState([])
  const [draftHints, setDraftHints] = useState(() => toDraftHints())
  const [draftPromptId, setDraftPromptId] = useState('')
  const [promptOptions, setPromptOptions] = useState([])
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [saveNotice, setSaveNotice] = useState('')

  useEffect(() => {
    masters.run(() => listMasters(appliedType || undefined))
  }, [appliedType])

  useEffect(() => {
    if (!selectedId) return
    detail.run(() => getMaster(selectedId))
  }, [selectedId])

  const master = detail.data?.data

  useEffect(() => {
    if (!master) return
    setDraftName(master.documentName || '')
    setDraftFields(toDraftFields(master.fields))
    setDraftHints(toDraftHints(master.additionalExtractionHints))
    setDraftPromptId(master.promptId || '')
    setFieldSearch('')
    setExpandedViewKeys(new Set())
    setExpandedDraftKeys(new Set())
    setEditMode(false)
    setSaveError('')
  }, [master])

  useEffect(() => {
    if (!editMode) return
    let alive = true
    listPrompts(true)
      .then((response) => {
        if (alive) setPromptOptions(response?.data || [])
      })
      .catch(() => {
        if (alive) setPromptOptions([])
      })
    return () => {
      alive = false
    }
  }, [editMode])

  const items = masters.data?.data || []
  const normalizedSearch = fieldSearch.trim().toLowerCase()

  const visibleMasterFields = useMemo(
    () =>
      (master?.fields || [])
        .map((field, index) => ({ field, index }))
        .filter(({ field }) => matchesSearch(field, normalizedSearch)),
    [master, normalizedSearch],
  )

  const visibleDraftFields = useMemo(
    () =>
      draftFields
        .map((field, index) => ({ field, index }))
        .filter(({ field }) => matchesSearch(field, normalizedSearch)),
    [draftFields, normalizedSearch],
  )

  const canSave =
    draftFields.length > 0 &&
    draftFields.every((field) => field.fieldCode.trim() && field.fieldName.trim())

  const changeField = (index, patch) => {
    setDraftFields((current) =>
      current.map((field, position) => (position === index ? { ...field, ...patch } : field)),
    )
  }

  const addField = () => {
    const field = blankField()
    setDraftFields((current) => [...current, field])
    setFieldSearch('')
    setExpandedDraftKeys((current) => new Set(current).add(field._key))
  }

  const startEdit = () => {
    setDraftName(master?.documentName || '')
    setDraftFields(toDraftFields(master?.fields))
    setDraftHints(toDraftHints(master?.additionalExtractionHints))
    setDraftPromptId(master?.promptId || '')
    setFieldSearch('')
    setExpandedViewKeys(new Set())
    setExpandedDraftKeys(new Set())
    setSaveError('')
    setSaveNotice('')
    setEditMode(true)
  }

  const cancelEdit = () => {
    setDraftName(master?.documentName || '')
    setDraftFields(toDraftFields(master?.fields))
    setDraftHints(toDraftHints(master?.additionalExtractionHints))
    setDraftPromptId(master?.promptId || '')
    setFieldSearch('')
    setExpandedViewKeys(new Set())
    setExpandedDraftKeys(new Set())
    setSaveError('')
    setSaveNotice('')
    setEditMode(false)
  }

  const handleSave = async () => {
    if (!canSave || saving) return
    setSaving(true)
    setSaveError('')
    setSaveNotice('')
    try {
      await updateMasterFields(selectedId, {
        documentName: draftName.trim() || master.documentName,
        promptId: draftPromptId || null,
        additionalExtractionHints: hintsToPayload(draftHints),
        fields: draftFields.map(({ _key, ...field }) => field),
      })
      await detail.run(() => getMaster(selectedId))
      setSaveNotice('Master fields saved.')
    } catch (err) {
      setSaveError(err.message || 'Could not save the master fields.')
    } finally {
      setSaving(false)
    }
  }

  const totalFields = editMode ? draftFields.length : master?.fields?.length || 0
  const visibleCount = editMode ? visibleDraftFields.length : visibleMasterFields.length

  const expandVisibleFields = () => {
    if (editMode) {
      setExpandedDraftKeys(new Set(visibleDraftFields.map(({ field }) => field._key)))
    } else {
      setExpandedViewKeys(
        new Set(visibleMasterFields.map(({ field, index }) => viewFieldKey(field, index))),
      )
    }
  }

  const collapseVisibleFields = () => {
    if (editMode) setExpandedDraftKeys(new Set())
    else setExpandedViewKeys(new Set())
  }

  return (
    <div className="workspace-page">
      <div className="workspace-intro">
        <div>
          <span className="panel-kicker">EXTRACTION SCHEMAS</span>
          <h3>Master data</h3>
          <p>View active masters, then add, edit, or delete the fields used by AI extraction.</p>
        </div>
        <div className="metric-strip metric-strip--inline">
          <div className="metric-card">
            <span className="metric-card__label">Active masters</span>
            <strong className="metric-card__value">{items.length}</strong>
            <span className="metric-card__foot">Available to uploads</span>
          </div>
          <div className="metric-card metric-card--good">
            <span className="metric-card__label">Selected master fields</span>
            <strong className="metric-card__value">{master?.fields?.length || 0}</strong>
            <span className="metric-card__foot">{editMode ? `${draftFields.length} in draft` : 'Saved definition'}</span>
          </div>
        </div>
      </div>

      <div className="section-block">
        <div className="section-heading">
          <div className="section-heading__copy">
            <span className="section-label">Active document masters</span>
            <span className="section-sublabel">Choose a schema to inspect or edit its field definitions.</span>
          </div>
          {masters.loading && <Spinner small />}
        </div>
        <div className="filter-panel">
          <div className="controls">
            <label className="field field--inline">
              <span>Document type</span>
              <input
                className="input"
                value={documentType}
                placeholder="e.g. LAB_REPORT (optional)"
                onChange={(event) => setDocumentType(event.target.value)}
              />
            </label>
            <button
              type="button"
              className="button button--small button--ghost"
              onClick={() => {
                setAppliedType(documentType.trim())
                setSelectedId('')
              }}
            >
              Apply filter
            </button>
            {appliedType && (
              <button
                type="button"
                className="button button--small button--ghost"
                onClick={() => {
                  setDocumentType('')
                  setAppliedType('')
                  setSelectedId('')
                }}
              >
                Clear
              </button>
            )}
          </div>
        </div>

        {masters.error && <p className="notice">Could not load masters: {masters.error}</p>}

        {items.length ? (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Master</th>
                  <th>Document type</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.documentMasterId}>
                    <td><strong>{item.documentName || '—'}</strong></td>
                    <td>{item.documentType || '—'}</td>
                    <td className="table-actions">
                      <button
                        type="button"
                        className="button button--small"
                        onClick={() => {
                          setSelectedId(item.documentMasterId)
                          setSaveNotice('')
                          setSaveError('')
                        }}
                      >
                        View fields
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          !masters.loading && <p className="empty-state">No active masters found.</p>
        )}
      </div>

      {selectedId && (
        <div className="section-block nested-panel">
          <div className="selection-banner">
            <span className="selection-banner__icon">◈</span>
            <div className="selection-banner__copy">
              <span className="panel-kicker">SELECTED MASTER</span>
              <strong>{master?.documentName || 'Master detail'}</strong>
              <span>{master?.documentType || '—'} · {master?.fields?.length || 0} fields</span>
            </div>
            <span className={`selection-banner__state${editMode ? ' is-editing' : ''}`}>
              {editMode ? 'Editing draft' : 'Saved definition'}
            </span>
          </div>

          <div className="section-heading">
            <div className="section-heading__copy">
              <span className="section-label">Field definitions</span>
              <span className="section-sublabel">Names, codes and matching hints used by extraction.</span>
            </div>
            <div className="action-row">
              {editMode ? (
                <>
                  <button
                    type="button"
                    className="button button--small button--primary"
                    disabled={!canSave || saving}
                    onClick={handleSave}
                  >
                    {saving ? <><Spinner small /> Saving…</> : 'Save changes'}
                  </button>
                  <button
                    type="button"
                    className="button button--small button--ghost"
                    disabled={saving}
                    onClick={cancelEdit}
                  >
                    Cancel
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  className="button button--small button--primary"
                  disabled={!master}
                  onClick={startEdit}
                >
                  Edit fields
                </button>
              )}
              {detail.loading && <Spinner small />}
            </div>
          </div>
          {detail.error && <p className="notice">Could not load master: {detail.error}</p>}
          {saveError && <p className="notice">Could not save: {saveError}</p>}
          {saveNotice && <p className="callout callout--success">{saveNotice}</p>}

          {master && (
            <>
              <div className="details-grid compact">
                <div className="detail-field">
                  <span className="detail-field__label">Document type</span>
                  <span className="detail-field__value">{master.documentType || '—'}</span>
                </div>
                <div className="detail-field">
                  <span className="detail-field__label">Fields</span>
                  <span className="detail-field__value">
                    {editMode ? draftFields.length : master.fields?.length || 0}
                  </span>
                </div>
                <div className="detail-field">
                  <span className="detail-field__label">Prompt</span>
                  <span className="detail-field__value">
                    {master.promptName ? `${master.promptName} v${master.promptVersion || 1}` : 'Auto-match on extraction'}
                    {master.promptMatchSource ? ` · ${master.promptMatchSource}` : ''}
                  </span>
                </div>
              </div>

              {!editMode && hasHints(master.additionalExtractionHints) && (
                <div className="section-block nested-panel">
                  <div className="section-heading">
                    <div className="section-heading__copy">
                      <span className="section-label">Extraction heading hints</span>
                      <span className="section-sublabel">Examples only — AI still uses the full document context.</span>
                    </div>
                  </div>
                  <div className="details-grid compact">
                    {HINT_FIELDS.map(({ key, label }) => (
                      <div className="detail-field" key={key}>
                        <span className="detail-field__label">{label}</span>
                        <span className="detail-field__value">
                          <ChipList items={master.additionalExtractionHints?.[key]} empty="Not configured" />
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {editMode && (
                <label className="field master-name-field">
                  <span>Prompt override (optional)</span>
                  <select
                    className="select"
                    value={draftPromptId}
                    onChange={(event) => setDraftPromptId(event.target.value)}
                  >
                    <option value="">Auto-match by document type</option>
                    {promptOptions.map((prompt) => (
                      <option key={prompt.promptId} value={prompt.promptId}>
                        {prompt.name} v{prompt.version} ({prompt.tech || prompt.type})
                      </option>
                    ))}
                  </select>
                  <small className="field__hint">
                    Leave on auto-match for normal use. Set an override only when this master needs a specific prompt.
                  </small>
                </label>
              )}

              {editMode && (
                <div className="section-block nested-panel">
                  <div className="section-heading">
                    <div className="section-heading__copy">
                      <span className="section-label">Extraction heading hints (optional)</span>
                      <span className="section-sublabel">
                        Comma-separated examples. These guide the AI but do not restrict it.
                      </span>
                    </div>
                  </div>
                  <div className="field-grid">
                    {HINT_FIELDS.map(({ key, label, placeholder }) => (
                      <label className="field field-editor-grid__wide" key={key}>
                        <span>{label}</span>
                        <input
                          className="input"
                          value={draftHints[key] || ''}
                          placeholder={placeholder}
                          onChange={(event) =>
                            setDraftHints((current) => ({ ...current, [key]: event.target.value }))
                          }
                        />
                        <small className="field__hint">
                          Examples only. If the report uses different wording, AI still identifies values from context.
                        </small>
                      </label>
                    ))}
                  </div>
                </div>
              )}

              {editMode && (
                <label className="field master-name-field">
                  <span>Master name</span>
                  <input
                    className="input"
                    value={draftName}
                    onChange={(event) => setDraftName(event.target.value)}
                  />
                </label>
              )}

              {totalFields > 0 && (
                <div className="field-search-bar">
                  <label className="field field--inline">
                    <span>Search fields</span>
                    <input
                      className="input"
                      value={fieldSearch}
                      placeholder="Name, code or recognized name"
                      onChange={(event) => setFieldSearch(event.target.value)}
                    />
                  </label>
                  <div className="field-search-bar__actions">
                    <span className="toolbar__info">
                      Showing {visibleCount} of {totalFields} fields
                    </span>
                    <button type="button" className="link-button" onClick={expandVisibleFields}>
                      Expand all
                    </button>
                    <button type="button" className="link-button" onClick={collapseVisibleFields}>
                      Collapse all
                    </button>
                  </div>
                </div>
              )}

              {editMode ? (
                <>
                  <div className="callout callout--ai">
                    <strong>Editing a draft.</strong> Changes are applied to future extractions only.
                    Field codes must be unique and use uppercase letters, digits and underscores.
                  </div>

                  <div className="action-row">
                    <button type="button" className="button button--small" onClick={addField}>
                      Add field
                    </button>
                  </div>

                  {visibleDraftFields.length ? (
                    <div className="field-editor-list">
                      {visibleDraftFields.map(({ field, index }) => (
                        <FieldEditorRow
                          key={field._key}
                          field={field}
                          index={index}
                          expanded={expandedDraftKeys.has(field._key)}
                          onToggle={() => toggleKey(setExpandedDraftKeys, field._key)}
                          onChange={(patch) => changeField(index, patch)}
                          onDelete={() => {
                            setDraftFields((current) =>
                              current.filter((_, position) => position !== index),
                            )
                            setExpandedDraftKeys((current) => {
                              const next = new Set(current)
                              next.delete(field._key)
                              return next
                            })
                          }}
                        />
                      ))}
                    </div>
                  ) : (
                    <p className="empty-state">
                      {fieldSearch ? `No fields match “${fieldSearch}”.` : 'Add a field to start editing.'}
                    </p>
                  )}
                </>
              ) : master.fields?.length ? (
                <>
                  {visibleMasterFields.length ? (
                    <div className="master-field-list">
                      {visibleMasterFields.map(({ field, index }) => {
                        const key = viewFieldKey(field, index)
                        return (
                          <FieldRow
                            key={key}
                            field={field}
                            index={index}
                            expanded={expandedViewKeys.has(key)}
                            onToggle={() => toggleKey(setExpandedViewKeys, key)}
                          />
                        )
                      })}
                    </div>
                  ) : (
                    <p className="empty-state">No fields match “{fieldSearch}”.</p>
                  )}
                </>
              ) : (
                <p className="empty-state">This master has no configured fields.</p>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}
