import { Link } from 'react-router-dom';
import { Calendar, MapPin } from 'lucide-react';
import { formatDateTime } from '../../utils/formatters.js';
import Badge from '../ui/Badge.jsx';
import Button from '../ui/Button.jsx';

const STATUS_BADGE = {
  scheduled: 'info',
  completed: 'success',
  cancelled: 'danger',
};

export default function MatchCard({ match, canManage, onEdit, onCancel }) {
  return (
    <article className="card">
      <div className="card-header">
        <div>
          <h3 style={{ margin: 0, fontSize: '1.05rem' }}>
            <Link to={`/matches/${match.match_id}`}>vs {match.opponent_name}</Link>
          </h3>
          <div style={{ fontSize: '0.85rem', color: 'var(--color-text-muted)', marginTop: '4px' }}>
            {match.format}
          </div>
        </div>
        <Badge variant={STATUS_BADGE[match.status] || 'neutral'}>{match.status}</Badge>
      </div>

      <div className="stack" style={{ gap: 'var(--space-2)', fontSize: '0.875rem', color: 'var(--color-text-muted)' }}>
        <div className="row-wrap" style={{ gap: '6px' }}>
          <Calendar size={15} />
          <span>{formatDateTime(match.match_date)}</span>
        </div>
        <div className="row-wrap" style={{ gap: '6px' }}>
          <MapPin size={15} />
          <span>{match.venue}</span>
        </div>
        {match.status === 'completed' && (
          <div style={{ color: 'var(--color-text)', fontWeight: 600 }}>
            Result: {match.result || 'Recorded'}
            {match.team_score ? ` (${match.team_score} vs ${match.opponent_score || 'N/A'})` : ''}
          </div>
        )}
      </div>

      <div className="row-wrap" style={{ marginTop: 'var(--space-4)', justifyContent: 'space-between' }}>
        <Link to={`/matches/${match.match_id}`} className="btn btn-secondary btn-sm">
          View Details & Scorecard
        </Link>
        {canManage && (
          <div className="row-wrap">
            {onEdit && (
              <Button variant="secondary" size="sm" onClick={() => onEdit(match)}>
                Edit / Result
              </Button>
            )}
            {onCancel && match.status === 'scheduled' && (
              <Button variant="danger" size="sm" onClick={() => onCancel(match)}>
                Cancel
              </Button>
            )}
          </div>
        )}
      </div>
    </article>
  );
}
