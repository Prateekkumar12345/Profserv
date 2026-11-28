import { useState } from 'react'
import DocumentWorkspace from './pages/DocumentWorkspace'
import ExtractionReview from './pages/ExtractionReview'
import RawTextExtraction from './pages/RawTextExtraction'

const SECTIONS = [
  {
    id: 'review',
    label: 'Extract & review',
    hint: 'Upload → evidence + fields',
    icon: '⇪',
    eyebrow: 'ONE-STEP DOCUMENT REVIEW',
    title: 'Review documents with evidence in view',
    description:
      'Upload once, then compare the source against AI-extracted fields, correct values inline, and approve with confidence.',
    chips: ['One-step upload', 'AI-only extraction', 'Inline corrections'],
  },
  {
    id: 'workspace',
    label: 'Document workspace',
    hint: 'Entities, masters, records',
    icon: '▦',
    eyebrow: 'DOCUMENT CONTROL PLANE',
    title: 'Entities, masters, and records in one place',
    description:
      'Browse your document inventory, manage extraction schemas, and open any record for a full human-in-the-loop review.',
    chips: ['Entity directory', 'Editable field masters', 'Audited changes'],
  },
  {
    id: 'raw',
    label: 'Raw text extraction',
    hint: 'PyMuPDF text + embedded images',
    icon: '▤',
    eyebrow: 'TEXT LAYER DIAGNOSTICS',
    title: 'Inspect raw text and embedded images',
    description:
      'Parse a document in memory without AI, MongoDB writes, or retained uploads. Compare the text layer with embedded image counts page by page.',
    chips: ['Verbatim page text', 'Image inventory', 'OCR checks'],
  },
]

const REQUEST_CONTEXT = { organizationId: '', userId: '' }

export default function App() {
  const [section, setSection] = useState('review')

  const active = SECTIONS.find((item) => item.id === section) || SECTIONS[0]

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="sidebar__brand">
          <span className="sidebar__brand-mark">◈</span>
          <span className="sidebar__brand-copy">
            <strong>NutriAI</strong>
            <small>Document Intelligence</small>
          </span>
        </div>

        <span className="sidebar__label">WORKSPACE</span>
        <nav className="sidebar-nav" aria-label="Main sections">
          {SECTIONS.map((item) => (
            <button
              key={item.id}
              type="button"
              title={item.label}
              aria-current={section === item.id ? 'page' : undefined}
              className={`sidebar-nav__button${
                section === item.id ? ' sidebar-nav__button--active' : ''
              }`}
              onClick={() => setSection(item.id)}
            >
              <span className="sidebar-nav__icon">{item.icon}</span>
              <span className="sidebar-nav__copy">
                <strong>{item.label}</strong>
                <span>{item.hint}</span>
              </span>
            </button>
          ))}
        </nav>

        <div className="sidebar__spacer" />
        <div className="sidebar__footer">
          <div className="sidebar__footer-card">
            <span className="sidebar__footer-icon">✦</span>
            <div>
              <strong>Evidence-first review</strong>
              <span>Source, fields, and decisions in one place.</span>
            </div>
          </div>
        </div>
      </aside>

      <div className="app-body">
        <header className="content-topbar">
          <div className="breadcrumb">
            <span>NutriAI</span>
            <span>/</span>
            <strong>Document Intelligence</strong>
          </div>
          <span className="content-topbar__tag">ADMIN CONSOLE</span>
        </header>

        <main className="app-main">
          <div className="page-intro">
            <div className="page-intro__copy">
              <span className="page-intro__eyebrow">{active.eyebrow}</span>
              <h1>{active.title}</h1>
              <p>{active.description}</p>
            </div>
            <div className="page-intro__chips" aria-label="Workflow capabilities">
              {active.chips.map((chip) => (
                <span key={chip} className="page-intro__chip">
                  <span className="page-intro__check">✓</span>
                  {chip}
                </span>
              ))}
            </div>
          </div>

          {/* Keep every section mounted so uploads, polling, open records and
              tab state survive navigation between sections. */}
          <div style={{ display: section === 'review' ? undefined : 'none' }}>
            <ExtractionReview context={REQUEST_CONTEXT} />
          </div>
          <div style={{ display: section === 'workspace' ? undefined : 'none' }}>
            <DocumentWorkspace context={REQUEST_CONTEXT} />
          </div>
          <div style={{ display: section === 'raw' ? undefined : 'none' }}>
            <RawTextExtraction />
          </div>
        </main>

        <footer className="footer">
          FastAPI + React console · Originals and annotated PDFs are stored in MongoDB GridFS for
          reprocessing and review.
        </footer>
      </div>
    </div>
  )
}
