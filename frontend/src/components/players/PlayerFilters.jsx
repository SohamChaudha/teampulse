export default function PlayerFilters({
  search,
  onSearchChange,
  roleFilter,
  onRoleFilterChange,
  statusFilter,
  onStatusFilterChange,
  sortBy,
  onSortByChange,
}) {
  return (
    <div className="card" style={{ marginBottom: 'var(--space-5)' }}>
      <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
        <input
          type="search"
          className="form-input"
          style={{ flex: '1 1 220px' }}
          placeholder="Search players by name..."
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
          aria-label="Search players by name"
        />

        <select
          className="form-select"
          style={{ width: 'auto', minWidth: '160px' }}
          value={roleFilter}
          onChange={(e) => onRoleFilterChange(e.target.value)}
          aria-label="Filter by playing role"
        >
          <option value="">All Roles</option>
          <option value="batsman">Batsman</option>
          <option value="bowler">Bowler</option>
          <option value="all_rounder">All-Rounder</option>
          <option value="wicket_keeper">Wicket-Keeper</option>
        </select>

        <select
          className="form-select"
          style={{ width: 'auto', minWidth: '140px' }}
          value={statusFilter}
          onChange={(e) => onStatusFilterChange(e.target.value)}
          aria-label="Filter by player status"
        >
          <option value="">All Statuses</option>
          <option value="active">Active</option>
          <option value="injured">Injured</option>
          <option value="inactive">Inactive</option>
        </select>

        <select
          className="form-select"
          style={{ width: 'auto', minWidth: '170px' }}
          value={sortBy}
          onChange={(e) => onSortByChange(e.target.value)}
          aria-label="Sort players"
        >
          <option value="name_asc">Sort: Name (A–Z)</option>
          <option value="jersey_asc">Sort: Jersey #</option>
          <option value="runs_desc">Sort: Most Runs</option>
          <option value="wickets_desc">Sort: Most Wickets</option>
        </select>
      </div>
    </div>
  );
}
