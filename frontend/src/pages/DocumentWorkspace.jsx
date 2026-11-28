import { useEffect, useState } from 'react'
import { setRequestContext } from '../api/documentManagement'
import Tabs from '../components/Tabs'
import EntityExplorer from '../components/workspace/EntityExplorer'
import MasterData from '../components/workspace/MasterData'
import RecordDetail from '../components/workspace/RecordDetail'

const TABS = [
  { id: 'entities', label: 'Entities & documents' },
  { id: 'masters', label: 'Master data' },
]

export default function DocumentWorkspace({ context }) {
  useEffect(() => {
    setRequestContext(context)
  }, [context])

  const [tab, setTab] = useState('entities')
  const [openRecordId, setOpenRecordId] = useState(null)

  if (openRecordId) {
    return (
      <RecordDetail
        recordId={openRecordId}
        onBack={() => {
          setOpenRecordId(null)
          setTab('entities')
        }}
      />
    )
  }

  return (
    <section className="card workspace-card">
      <div className="workspace-card__head">
        <div>
          <span className="panel-kicker">CONTROL PLANE</span>
          <h2>Document management</h2>
          <p>Entity inventory, extraction masters, and stored document records.</p>
        </div>
        <span className="badge badge--soft">MongoDB /api</span>
      </div>
      <Tabs tabs={TABS} active={tab} onChange={setTab} />
      {tab === 'entities' && <EntityExplorer onOpenRecord={setOpenRecordId} />}
      {tab === 'masters' && <MasterData />}
    </section>
  )
}
