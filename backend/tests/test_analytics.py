"""Milestone 4.6 tests for player/team deterministic analytics, filtering, and privacy."""

from fastapi.testclient import TestClient

from app.models.domain import UserRole
from tests.conftest import login_as


def test_player_and_team_analytics_filtering_privacy_and_zero_denominators(
    client: TestClient, create_user
) -> None:
    mgr = create_user(email="an_mgr@example.com", role=UserRole.MANAGER)
    p1_user = create_user(email="an_p1@example.com", role=UserRole.PLAYER)
    p2_user = create_user(email="an_p2@example.com", role=UserRole.PLAYER)
    other_mgr = create_user(email="an_other@example.com", role=UserRole.MANAGER)

    hdr = login_as(client, email=mgr.email)
    team_id = client.post("/api/v1/teams", json={"name": "Analytics XI"}, headers=hdr).json()["team_id"]

    p1 = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Batter A", "jersey_number": 1, "playing_role": "batsman", "linked_user_id": p1_user.user_id},
        headers=hdr,
    ).json()["player_id"]
    p2 = client.post(
        f"/api/v1/teams/{team_id}/players",
        json={"full_name": "Bowler B", "jersey_number": 2, "playing_role": "bowler", "linked_user_id": p2_user.user_id},
        headers=hdr,
    ).json()["player_id"]
    client.put(f"/api/v1/players/{p2}", json={"status": "injured"}, headers=hdr)

    # Initial analytics before any completed match -> win_percentage is None (zero decided matches)
    init_team = client.get(f"/api/v1/teams/{team_id}/analytics").json()
    assert init_team["total_players"] == 2
    assert init_team["active_players"] == 1
    assert init_team["injured_players"] == 1
    assert init_team["win_percentage"] is None

    # Create 3 matches: completed T20 (won), completed ODI (lost), in_progress T20 (excluded from analytics!)
    m_t20 = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "T20 Opp",
            "format": "T20",
            "venue": "Ground 1",
            "start_time": "2026-12-01T10:00:00Z",
            "end_time": "2026-12-01T14:00:00Z",
        },
        headers=hdr,
    ).json()["match_id"]
    m_odi = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "ODI Opp",
            "format": "ODI",
            "venue": "Ground 2",
            "start_time": "2026-12-10T09:00:00Z",
            "end_time": "2026-12-10T17:00:00Z",
        },
        headers=hdr,
    ).json()["match_id"]
    m_live = client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "Live Opp",
            "format": "T20",
            "venue": "Ground 3",
            "start_time": "2026-12-12T10:00:00Z",
            "end_time": "2026-12-12T14:00:00Z",
        },
        headers=hdr,
    ).json()["match_id"]

    client.put(f"/api/v1/matches/{m_t20}", json={"status": "completed", "result_type": "win", "team_score": 180, "opponent_score": 150}, headers=hdr)
    client.put(f"/api/v1/matches/{m_odi}", json={"status": "completed", "result_type": "loss", "team_score": 210, "opponent_score": 250}, headers=hdr)
    client.put(f"/api/v1/matches/{m_live}", json={"status": "in_progress"}, headers=hdr)

    # Record stats on all 3 matches
    client.put(
        f"/api/v1/matches/{m_t20}/stats/{p1}",
        json={"batting_status": "batted", "runs_scored": 60, "balls_faced": 30, "dismissal_status": "not_out"},
        headers=hdr,
    )
    client.put(
        f"/api/v1/matches/{m_odi}/stats/{p1}",
        json={"batting_status": "batted", "runs_scored": 40, "balls_faced": 50, "dismissal_status": "caught"},
        headers=hdr,
    )
    client.put(
        f"/api/v1/matches/{m_live}/stats/{p1}",
        json={"batting_status": "batted", "runs_scored": 99, "balls_faced": 20, "dismissal_status": "not_out"},
        headers=hdr,
    )
    client.put(
        f"/api/v1/matches/{m_t20}/stats/{p2}",
        json={"bowling_status": "bowled", "legal_deliveries": 24, "runs_conceded": 20, "wickets_taken": 3},
        headers=hdr,
    )

    # Upcoming match + upcoming training session
    client.post(
        f"/api/v1/teams/{team_id}/matches",
        json={
            "opponent_name": "Future Opp",
            "format": "T20",
            "venue": "Ground 4",
            "start_time": "2027-01-10T10:00:00Z",
            "end_time": "2027-01-10T14:00:00Z",
        },
        headers=hdr,
    )
    client.post(
        f"/api/v1/teams/{team_id}/training/sessions",
        json={
            "title": "Future Nets",
            "training_type": "batting",
            "venue": "Nets 1",
            "start_time": "2027-01-05T10:00:00Z",
            "end_time": "2027-01-05T12:00:00Z",
        },
        headers=hdr,
    )

    # Player analytics excludes m_live (in_progress): total_runs = 60 + 40 = 100, balls = 80, SR = 125.0
    p1_stats = client.get(f"/api/v1/players/{p1}/stats?recent_innings=1").json()
    assert p1_stats["matches_played"] == 2
    assert p1_stats["batting"]["total_runs"] == 100
    assert p1_stats["batting"]["strike_rate"] == 125.0
    assert p1_stats["recent_form"]["batting"]["total_runs"] == 40
    assert set(p1_stats["format_breakdown"].keys()) == {"T20", "ODI"}

    # Format filter = T20 returns only 60 runs
    p1_t20 = client.get(f"/api/v1/players/{p1}/stats?format=T20").json()
    assert p1_t20["batting"]["total_runs"] == 60

    # Team analytics: 1 win, 1 loss -> 50.0% win percentage, 1 upcoming match, 1 upcoming training
    team_an = client.get(f"/api/v1/teams/{team_id}/analytics").json()
    assert team_an["matches_played"] == 2
    assert team_an["win_percentage"] == 50.0
    assert team_an["upcoming_matches"] == 1
    assert team_an["upcoming_training_sessions"] == 1
    assert team_an["top_run_scorers"][0]["runs"] == 100
    assert team_an["leading_wicket_takers"][0]["wickets"] == 3

    # Player privacy: p1_user views own stats (200) but CANNOT view p2 stats (403)
    login_as(client, email=p1_user.email)
    assert client.get(f"/api/v1/players/{p1}/stats").status_code == 200
    assert client.get(f"/api/v1/players/{p2}/stats").status_code == 403
    assert client.get(f"/api/v1/teams/{team_id}/analytics").status_code == 200

    # Cross-team manager blocked (403)
    login_as(client, email=other_mgr.email)
    assert client.get(f"/api/v1/players/{p1}/stats").status_code == 403
    assert client.get(f"/api/v1/teams/{team_id}/analytics").status_code == 403
    assert client.get(f"/api/v1/teams/{team_id}/stats/leaderboard").status_code == 403
