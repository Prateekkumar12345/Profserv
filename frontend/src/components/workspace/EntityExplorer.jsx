import { useEffect, useState } from 'react'
import { getEntityDocuments, listEntities } from '../../api/documentManagement'
import { useAsync } from '../../hooks/useAsync'
import Spinner from '../Spinner'
import Pagination from './Pagination'

const ENTITY_TYPES = ['PATIENT', 'USER', 'EMPLOYEE', 'STUDENT', 'CLIENT', 'ORGANIZATION']

function DateTime({ value }) {
  if (!value) return <span className="muted">—</span>
  const parsed = new Date(value)
  return <span>{Number.isNaN(parsed.getTime()) ? String(value) : parsed.toLocaleString()}</span>
}

export default function EntityExplorer({ onOpenRecord }) {
  const entities = useAsync()
  const documents = useAsync()

  const [entityType, setEntityType] = useState('PATIENT')
  const [search, setSearch] = useState('')
  const [sortBy, setSortBy] = useState('entityName')
  const [sortDir, setSortDir] = useState('asc')
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState(null)

  const [docPage, setDocPage] = useState(1)
  const [docSortBy, setDocSortBy] = useState('uploadedAt')
  const [docSortDir, setDocSortDir] = useState('desc')

  useEffect(() => {
    const timer = window.setTimeout(() => {
      entities.run(() =>
        listEntities(entityType, {
          page,
          limit: 10,
          search: search || undefined,
          sortBy,
          sortDir,
        }),
      )
    }, search ? 250 : 0)
    return () => window.clearTimeout(timer)
  }, [entityType, page, search, sortBy, sortDir])

  useEffect(() => {
    if (!selected) return
    documents.run(() =>
      getEntityDocuments(selected.entityType || entityType, selected.entityId, {
        page: docPage,
        limit: 10,
        sortBy: docSortBy,
        sortDir: docSortDir,
      }),
    )
  }, [selected, docPage, docSortBy, docSortDir])

  const changeFilter = (setter) => (value) => {
    setter(value)
    setPage(1)
    setSelected(null)
  }

  const entityItems = entities.data?.data?.entities || []
  const pagination = entities.data?.data?.pagination || {}
  const docData = documents.data?.data
  const docItems = docData?.documents || []
  const totalEntities = pagination.totalRecords || 0
  const totalDocuments = docData?.totalDocuments || 0
  const pendingReview = docData?.pendingReviewCount || 0

  return (
    <div className="workspace-page">
      <div className="workspace-intro">
        <div>
          <span className="panel-kicker">DOCUMENT DIRECTORY</span>
          <h3>Entities & documents</h3>
          <p>Browse by entity, then open any record without leaving the workspace.</p>
        </div>
        <div className="metric-strip metric-strip--inline">
          <div className="metric-card">
            <span className="metric-card__label">Entities</span>
            <strong className="metric-card__value">{totalEntities}</strong>
            <span className="metric-card__foot">Current filter</span>
          </div>
          <div className="metric-card metric-card--good">
            <span className="metric-card__label">Selected entity documents</span>
            <strong className="metric-card__value">{totalDocuments}</strong>
            <span className="metric-card__foot">{pendingReview} pending review</span>
          </div>
        </div>
      </div>

      <div className="section-block">
        <div className="section-heading">
          <span className="section-label">Browse by entity type</span>
          {entities.loading && <Spinner small />}
        </div>
        <div className="filter-panel">
          <div className="controls">
          <label className="field field--inline">
            <span>Type</span>
            <select
              className="select"
              value={entityType}
              onChange={(event) => changeFilter(setEntityType)(event.target.value)}
            >
              {ENTITY_TYPES.map((type) => (
                <option key={type} value={type}>{type}</option>
              ))}
            </select>
          </label>
          <label className="field field--inline">
            <span>Search</span>
            <input
              className="input"
              value={search}
              placeholder="Name or ID"
              onChange={(event) => changeFilter(setSearch)(event.target.value)}
            />
          </label>
          <label className="field field--inline">
            <span>Sort by</span>
            <select
              className="select"
              value={sortBy}
              onChange={(event) => changeFilter(setSortBy)(event.target.value)}
            >
              <option value="entityName">Name</option>
              <option value="entityId">ID</option>
              <option value="totalDocuments">Documents</option>
              <option value="lastUploadedAt">Last uploaded</option>
            </select>
          </label>
          <label className="field field--inline">
            <span>Direction</span>
            <select
              className="select"
              value={sortDir}
              onChange={(event) => changeFilter(setSortDir)(event.target.value)}
            >
              <option value="asc">Ascending</option>
              <option value="desc">Descending</option>
            </select>
          </label>
          </div>
        </div>

        {entities.error && <p className="notice">Could not load entities: {entities.error}</p>}

        {entityItems.length ? (
          <>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Entity</th>
                    <th>ID</th>
                    <th>Documents</th>
                    <th>Last uploaded</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {entityItems.map((item) => (
                    <tr
                      key={item.entityId}
                      className={selected?.entityId === item.entityId ? 'is-selected' : undefined}
                    >
                      <td><strong>{item.entityName}</strong></td>
                      <td><code>{item.entityId}</code></td>
                      <td>{item.totalDocuments}</td>
                      <td><DateTime value={item.lastUploadedAt} /></td>
                      <td>
                        <button
                          type="button"
                          className="button button--small"
                          onClick={() => {
                            setSelected(item)
                            setDocPage(1)
                          }}
                        >
                          Documents
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={page}
              totalPages={pagination.totalPages || 0}
              totalRecords={pagination.totalRecords || 0}
              onPage={setPage}
            />
          </>
        ) : (
          !entities.loading && <p className="empty-state">No entities found for this type.</p>
        )}
      </div>

      {selected && (
        <div className="section-block nested-panel">
          <div className="selection-banner">
            <span className="selection-banner__icon">▦</span>
            <div className="selection-banner__copy">
              <span className="panel-kicker">SELECTED ENTITY</span>
              <strong>Documents for {selected.entityName}</strong>
              <span>
                {totalDocuments} total · {pendingReview} pending review
              </span>
            </div>
            <code>{selected.entityId}</code>
          </div>

          <div className="section-heading">
            <span className="section-label">Document records</span>
            {documents.loading && <Spinner small />}
          </div>

          <div className="filter-panel">
            <div className="controls controls--right">
            <label className="field field--inline">
              <span>Sort by</span>
              <select
                className="select"
                value={docSortBy}
                onChange={(event) => {
                  setDocSortBy(event.target.value)
                  setDocPage(1)
                }}
              >
                <option value="uploadedAt">Uploaded</option>
                <option value="documentName">Name</option>
                <option value="reviewStatus">Review status</option>
              </select>
            </label>
            <label className="field field--inline">
              <span>Direction</span>
              <select
                className="select"
                value={docSortDir}
                onChange={(event) => {
                  setDocSortDir(event.target.value)
                  setDocPage(1)
                }}
              >
                <option value="desc">Descending</option>
                <option value="asc">Ascending</option>
              </select>
            </label>
            </div>
          </div>

          {documents.error && <p className="notice">Could not load documents: {documents.error}</p>}

          {docItems.length ? (
            <>
              <div className="table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Document</th>
                      <th>Type</th>
                      <th>Uploaded</th>
                      <th>Review</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {docItems.map((doc) => (
                      <tr key={doc.documentRecordId}>
                        <td><strong>{doc.documentName || doc.documentRecordId}</strong></td>
                        <td>{doc.documentType || '—'}</td>
                        <td><DateTime value={doc.uploadedAt} /></td>
                        <td><span className={`status-chip status-chip--${String(doc.reviewStatus || '').toLowerCase()}`}>{doc.reviewStatus || '—'}</span></td>
                        <td>
                          <button
                            type="button"
                            className="button button--small"
                            onClick={() => onOpenRecord(doc.documentRecordId)}
                          >
                            Open record
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pagination
                page={docPage}
                totalPages={Math.ceil((docData?.totalDocuments || 0) / 10)}
                totalRecords={docData?.totalDocuments || 0}
                onPage={setDocPage}
              />
            </>
          ) : (
            !documents.loading && <p className="empty-state">No documents for this entity.</p>
          )}
        </div>
      )}
    </div>
  )
}
