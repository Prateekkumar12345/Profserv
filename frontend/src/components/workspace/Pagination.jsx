export default function Pagination({ page = 1, totalPages = 0, totalRecords = 0, onPage }) {
  if (!totalRecords) return null

  return (
    <div className="pagination">
      <span>
        {totalRecords.toLocaleString()} record(s) · page {page} of {Math.max(totalPages, 1)}
      </span>
      <div className="pagination__buttons">
        <button
          type="button"
          className="button button--small button--ghost"
          disabled={page <= 1}
          onClick={() => onPage(page - 1)}
        >
          Previous
        </button>
        <button
          type="button"
          className="button button--small button--ghost"
          disabled={page >= totalPages}
          onClick={() => onPage(page + 1)}
        >
          Next
        </button>
      </div>
    </div>
  )
}
