import { formatDateTime, formatMetric } from '../../utils/formatters.js';
import Badge from '../ui/Badge.jsx';

function renderTeamOverview(res) {
  const data = res?.data;
  if (!data) return null;
  return (
    <div className="stack" style={{ gap: 'var(--space-2)' }}>
      <div className="row-wrap" style={{ fontSize: '0.85rem' }}>
        <Badge variant="info">{data.team_name}</Badge>
        <span>Matches: <strong>{data.matches_played ?? 0}</strong></span>
        <span>Wins: <strong>{data.matches_won ?? 0}</strong></span>
        <span>Win %: <strong>{data.win_percentage != null ? `${formatMetric(data.win_percentage)}%` : 'N/A'}</strong></span>
        <span>Active Players: <strong>{data.active_players ?? 0}</strong></span>
      </div>
      {Array.isArray(data.top_run_scorers) && data.top_run_scorers.length > 0 && (
        <div style={{ fontSize: '0.82rem' }}>
          Top Scorers:{' '}
          {data.top_run_scorers
            .slice(0, 3)
            .map((b) => `${b.full_name} (${b.runs} runs)`)
            .join(', ')}
        </div>
      )}
      {Array.isArray(data.leading_wicket_takers) && data.leading_wicket_takers.length > 0 && (
        <div style={{ fontSize: '0.82rem' }}>
          Top Bowlers:{' '}
          {data.leading_wicket_takers
            .slice(0, 3)
            .map((b) => `${b.full_name} (${b.wickets} wkts)`)
            .join(', ')}
        </div>
      )}
    </div>
  );
}

function renderPlayerStats(res) {
  if (res?.status === 'ambiguous' && Array.isArray(res.candidates)) {
    return (
      <div style={{ fontSize: '0.85rem' }}>
        <strong>Matching players:</strong>{' '}
        {res.candidates.map((c) => `${c.full_name} (${c.playing_role})`).join(', ')}
      </div>
    );
  }
  const player = res?.player;
  const analytics = res?.analytics;
  if (!player || !analytics) return null;
  const bat = analytics.batting || {};
  const bowl = analytics.bowling || {};
  const att = analytics.attendance?.summary || {};
  return (
    <div className="stack" style={{ gap: 'var(--space-1)', fontSize: '0.85rem' }}>
      <div>
        <strong>{player.full_name}</strong> ({player.playing_role} • {player.status})
      </div>
      <div className="row-wrap">
        <span>Runs: <strong>{bat.total_runs ?? 0}</strong></span>
        <span>Bat Avg: <strong>{formatMetric(bat.batting_average)}</strong></span>
        <span>SR: <strong>{formatMetric(bat.strike_rate)}</strong></span>
        <span>Wickets: <strong>{bowl.total_wickets ?? 0}</strong></span>
        <span>Econ: <strong>{formatMetric(bowl.economy)}</strong></span>
        <span>
          Attendance:{' '}
          <strong>
            {att.attendance_percentage != null ? `${formatMetric(att.attendance_percentage)}%` : 'N/A'}
          </strong>
        </span>
      </div>
    </div>
  );
}

function renderRoster(res) {
  if (!Array.isArray(res?.players)) return null;
  return (
    <div style={{ fontSize: '0.84rem' }}>
      <strong>Squad ({res.returned_count}/{res.total}):</strong>{' '}
      {res.players.length === 0
        ? 'No matching players.'
        : res.players.slice(0, 8).map((p) => `${p.full_name} (${p.playing_role}, ${p.status})`).join(' • ')}
    </div>
  );
}

function renderMatches(res) {
  if (res?.match) {
    return (
      <div style={{ fontSize: '0.84rem' }}>
        <strong>{res.match.format} vs {res.match.opponent_name}</strong> • {res.match.venue} •{' '}
        {formatDateTime(res.match.start_time)} ({res.match.status})
      </div>
    );
  }
  if (!Array.isArray(res?.matches)) return null;
  return (
    <div style={{ fontSize: '0.84rem' }}>
      <strong>Matches ({res.matches.length}):</strong>{' '}
      {res.matches.length === 0
        ? 'None found.'
        : res.matches.slice(0, 5).map((m) => `vs ${m.opponent_name} (${m.format}, ${m.status})`).join(' • ')}
    </div>
  );
}

function renderTraining(res) {
  if (res?.session) {
    return (
      <div style={{ fontSize: '0.84rem' }}>
        <strong>{res.session.title}</strong> ({res.session.training_type}) • {res.session.venue} •{' '}
        Attendance entries: {res.attendance?.length ?? 0}
      </div>
    );
  }
  if (!Array.isArray(res?.sessions)) return null;
  return (
    <div style={{ fontSize: '0.84rem' }}>
      <strong>Training Sessions ({res.sessions.length}):</strong>{' '}
      {res.sessions.length === 0
        ? 'None found.'
        : res.sessions.slice(0, 5).map((s) => `${s.title} (${s.training_type}, ${s.status})`).join(' • ')}
    </div>
  );
}

export default function StructuredToolResults({ toolResults = [] }) {
  if (!Array.isArray(toolResults) || toolResults.length === 0) return null;

  return (
    <div className="stack" style={{ gap: 'var(--space-2)', marginTop: 'var(--space-2)' }}>
      {toolResults.map((entry, idx) => {
        const res = entry?.response || {};
        const toolName = entry?.tool || 'tool';
        if (res.status === 'error') {
          return (
            <div key={`${toolName}-${idx}`} className="alert alert-danger" style={{ margin: 0, fontSize: '0.83rem' }}>
              {res.message}
            </div>
          );
        }

        let body = null;
        if (toolName === 'get_team_overview') body = renderTeamOverview(res);
        else if (toolName === 'get_player_details_and_stats') body = renderPlayerStats(res);
        else if (toolName === 'list_team_players') body = renderRoster(res);
        else if (toolName === 'list_or_get_matches') body = renderMatches(res);
        else if (toolName === 'list_training_and_attendance') body = renderTraining(res);
        else if (toolName === 'analyze_player_performance' && res?.report) {
          const rep = res.report;
          body = (
            <div className="stack" style={{ gap: 'var(--space-1)', fontSize: '0.84rem' }}>
              <div className="row-wrap" style={{ justifyContent: 'space-between' }}>
                <strong>{rep.full_name} ({rep.playing_role})</strong>
                <Badge variant={rep.insufficient_data ? 'warning' : 'success'}>
                  {rep.overall_sufficiency}
                </Badge>
              </div>
              <div>{rep.coaching_narrative}</div>
            </div>
          );
        } else if (toolName === 'analyze_team_performance' && res?.report) {
          const rep = res.report;
          body = (
            <div className="stack" style={{ gap: 'var(--space-1)', fontSize: '0.84rem' }}>
              <div className="row-wrap">
                <strong>{rep.team_name}</strong>
                <Badge variant="info">{rep.evaluated_format || 'All Formats'}</Badge>
                <span>
                  {rep.outcomes?.won ?? 0}W-{rep.outcomes?.lost ?? 0}L (Win%:{' '}
                  {rep.outcomes?.win_percentage != null ? `${formatMetric(rep.outcomes.win_percentage)}%` : 'N/A'})
                </span>
              </div>
              {Array.isArray(rep.coaching_recommendations) && rep.coaching_recommendations[0] && (
                <div className="muted">{rep.coaching_recommendations[0]}</div>
              )}
            </div>
          );
        } else if (toolName === 'compare_team_players' && res?.report) {
          const rep = res.report;
          body = (
            <div className="stack" style={{ gap: 'var(--space-1)', fontSize: '0.84rem' }}>
              <div className="row-wrap">
                <strong>Player Comparison ({rep.evaluated_format || 'Consistent Format'})</strong>
                {rep.role_mismatch_warning && <Badge variant="warning">Role Mismatch</Badge>}
                {rep.sample_size_mismatch_warning && <Badge variant="warning">Sample Mismatch</Badge>}
              </div>
              <div>
                {(rep.players || [])
                  .map((p) => `${p.full_name}: ${p.batting?.total_runs ?? 0} runs, ${p.bowling?.total_wickets ?? 0} wkts`)
                  .join(' • ')}
              </div>
            </div>
          );
        } else if (toolName === 'track_training_progress' && res?.report) {
          const rep = res.report;
          body = (
            <div className="stack" style={{ gap: 'var(--space-1)', fontSize: '0.84rem' }}>
              <strong>Progress Tracking ({res.scope})</strong>
              {Array.isArray(rep.observations) && rep.observations.length > 0 && (
                <div>{rep.observations[0]}</div>
              )}
            </div>
          );
        } else if (toolName === 'check_scheduling_availability') {
          body = (
            <div style={{ fontSize: '0.84rem' }}>
              <Badge variant="success">Available in TeamPulse</Badge>{' '}
              <span>{res.venue} ({formatDateTime(res.start_time)} – {formatDateTime(res.end_time)})</span>
            </div>
          );
        }

        if (!body) return null;
        return (
          <div
            key={`${toolName}-${idx}`}
            style={{
              border: '1px solid var(--color-border)',
              borderRadius: 'var(--radius-sm)',
              padding: 'var(--space-2) var(--space-3)',
              background: 'var(--color-surface)',
            }}
          >
            {body}
          </div>
        );
      })}
    </div>
  );
}
