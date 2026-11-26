export default function ContextBar({ organizationId, userId, onChange }) {
  return (
    <section className="card context-bar">
      <div>
        <h2>Request context</h2>
        <p>
          Optional. Leave blank to use the defaults from the backend <code>.env</code>.
          These become the <code>X-Organization-Id</code> / <code>X-User-Id</code> headers.
        </p>
      </div>
      <div className="context-bar__fields">
        <label className="field">
          <span>Organization ID</span>
          <input
            className="input"
            value={organizationId}
            placeholder="e.g. 66f100000000000000000001"
            onChange={(event) => onChange({ organizationId: event.target.value, userId })}
          />
        </label>
        <label className="field">
          <span>User ID (reviewer)</span>
          <input
            className="input"
            value={userId}
            placeholder="e.g. 66f100000000000000000002"
            onChange={(event) => onChange({ organizationId, userId: event.target.value })}
          />
        </label>
      </div>
    </section>
  )
}
