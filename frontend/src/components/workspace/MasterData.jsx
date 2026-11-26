import { useEffect, useState } from 'react'
import {
  getMaster,
  listMasters,
  updateMasterFields,
} from '../../api/documentManagement'
import { useAsync } from '../../hooks/useAsync'
import Spinner from '../Spinner'

const DATA_TYPES = ['STRING', 'NUMBER', 'BOOLEAN', 'DATE', 'DATETIME', 'ARRAY', 'OBJECT']

let draftCounter = 0
const nextKey = () => `field-${Date.now()}-${++draftCounter}`

function textToNames(value) {
  return String(value || '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
}

function toDraftFields(fields = []) {
  return fields.map((field) => ({
    ...field,
    _key: nextKey(),
    recognizedNames: [...(field.recognizedNames || [])],
    unit: field.unit
      ? {
          standardUnit: field.unit.standardUnit || '',
          acceptedUnits: [...(field.unit.acceptedUnits || [])],
        }
      : null,
    validation: field.validation || { isRequired: true },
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
    validation: { isRequired: true },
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

export default function MasterData() {
  const masters = useAsync()
  const detail = useAsync()

  const [documentType, setDocumentType] = useState('')
  const [appliedType, setAppliedType] = useState('')
  const [selectedId, setSelectedId] = useState('')
  const [editMode, setEditMode] = useState(false)
  const [draftName, setDraftName] = useState('')
  const [draftFields, setDraftFields] = useState([])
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
    setEditMode(false)
    setSaveError('')
  }, [master])

  const items = masters.data?.data || []
  const canSave =
    draftFields.length > 0 &&
    draftFields.every(
      (field) => field.fieldCode.trim() && field.fieldName.trim(),
    )

  const changeField = (index, patch) => {
    setDraftFields((current) =>
      current.map((field, position) => (position === index ? { ...field, ...patch } : field)),
    )
  }

  const startEdit = () => {
    setDraftName(master?.documentName || '')
    setDraftFields(toDraftFields(master?.fields))
    setSaveError('')
    setSaveNotice('')
    setEditMode(true)
  }

  const cancelEdit = () => {
    setDraftName(master?.documentName || '')
    setDraftFields(toDraftFields(master?.fields))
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
          <span className="section-label">Active document masters</span>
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
                  <th>ID</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.documentMasterId}>
                    <td><strong>{item.documentName || '—'}</strong></td>
                    <td>{item.documentType || '—'}</td>
                    <td><code>{item.documentMasterId}</code></td>
                    <td>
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
            <code>{selectedId}</code>
          </div>

          <div className="section-heading">
            <span className="section-label">Field definitions</span>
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
                  <span className="detail-field__label">Master ID</span>
                  <span className="detail-field__value"><code>{master.documentMasterId}</code></span>
                </div>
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
              </div>

              {editMode && (
                <label className="field edit-master-name">
                  <span>Master name</span>
                  <input
                    className="input"
                    value={draftName}
                    onChange={(event) => setDraftName(event.target.value)}
                  />
                </label>
              )}

              {editMode ? (
                <>
                  <div className="table-wrap table-editor">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Field name</th>
                          <th>Code</th>
                          <th>Type</th>
                          <th>Recognized names</th>
                          <th>Unit</th>
                          <th>Accepted units</th>
                          <th />
                        </tr>
                      </thead>
                      <tbody>
                        {draftFields.map((field, index) => (
                          <tr key={field._key}>
                            <td>
                              <input
                                className="input input--compact"
                                value={field.fieldName}
                                placeholder="e.g. Haemoglobin"
                                onChange={(event) => changeField(index, { fieldName: event.target.value })}
                              />
                            </td>
                            <td>
                              <input
                                className="input input--compact"
                                value={field.fieldCode}
                                placeholder="e.g. HAEMOGLOBIN"
                                onChange={(event) =>
                                  changeField(index, { fieldCode: event.target.value.toUpperCase() })
                                }
                              />
                            </td>
                            <td>
                              <select
                                className="select"
                                value={field.dataType}
                                onChange={(event) => changeField(index, { dataType: event.target.value })}
                              >
                                {DATA_TYPES.map((type) => (
                                  <option key={type} value={type}>{type}</option>
                                ))}
                              </select>
                            </td>
                            <td>
                              <input
                                className="input input--compact"
                                value={textToNames(field.recognizedNames).join(', ')}
                                placeholder="Hb, Hemoglobin"
                                onChange={(event) =>
                                  changeField(index, { recognizedNames: textToNames(event.target.value) })
                                }
                              />
                            </td>
                            <td>
                              <input
                                className="input input--compact"
                                value={field.unit?.standardUnit || ''}
                                placeholder="g/dL"
                                onChange={(event) =>
                                  changeField(index, { unit: patchUnit(field, 'standardUnit', event.target.value) })
                                }
                              />
                            </td>
                            <td>
                              <input
                                className="input input--compact"
                                value={textToNames(field.unit?.acceptedUnits).join(', ')}
                                placeholder="gm/dL, g/dl"
                                onChange={(event) =>
                                  changeField(index, { unit: patchUnit(field, 'acceptedUnits', event.target.value) })
                                }
                              />
                            </td>
                            <td>
                              <button
                                type="button"
                                className="button button--small button--danger"
                                onClick={() =>
                                  setDraftFields((current) => current.filter((_, position) => position !== index))
                                }
                              >
                                Delete
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="action-row">
                    <button
                      type="button"
                      className="button button--small"
                      onClick={() => setDraftFields((current) => [...current, blankField()])}
                    >
                      Add field
                    </button>
                  </div>
                  <p className="muted">
                    Field codes must be unique and use uppercase letters, digits and underscores.
                    Existing validation metadata is preserved; AI validation still checks datatype only.
                    Changes apply to future extractions — existing records are not rewritten.
                  </p>
                </>
              ) : master.fields?.length ? (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Field</th>
                        <th>Code</th>
                        <th>Type</th>
                        <th>Recognized names</th>
                        <th>Stored rules (reference only)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {master.fields.map((field, index) => (
                        <tr key={`${field.fieldCode}-${index}`}>
                          <td><strong>{field.fieldName || '—'}</strong></td>
                          <td><code>{field.fieldCode || '—'}</code></td>
                          <td>{field.dataType || '—'}</td>
                          <td className="context-cell">{(field.recognizedNames || []).join(', ') || '—'}</td>
                          <td><code className="validation-code">{JSON.stringify(field.validation || {})}</code></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="muted">
                    AI validation checks datatype only. Min/max and other stored rules
                    are reference metadata and are never applied to extracted values.
                  </p>
                </div>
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
