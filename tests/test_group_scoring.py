import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "judger"))
from worker import calculate_score  # noqa: E402


def test_group_below_minimum_awards_nothing():
    results = [
        {"accepted": True, "is_sample": False, "points": 40, "group_name": "A", "group_min": 2, "group_max_points": 100},
        {"accepted": False, "is_sample": False, "points": 40, "group_name": "A", "group_min": 2, "group_max_points": 100},
        {"accepted": True, "is_sample": False, "points": 15, "group_name": None},
    ]

    assert calculate_score(100, 2, 3, test_results=results) == 15.0


def test_group_points_are_capped_by_the_minimum_group_maximum():
    results = [
        {"accepted": True, "is_sample": False, "points": 40, "group_name": "A", "group_min": 1, "group_max_points": 50},
        {"accepted": True, "is_sample": False, "points": 40, "group_name": "A", "group_min": 1, "group_max_points": 70},
    ]

    assert calculate_score(100, 2, 2, test_results=results) == 50.0


def test_passing_group_sums_explicit_points_before_the_cap():
    results = [
        {"accepted": True, "is_sample": False, "points": 30, "group_name": "A", "group_min": 1},
        {"accepted": False, "is_sample": False, "points": 20, "group_name": "A", "group_min": 1},
    ]

    assert calculate_score(100, 1, 2, test_results=results) == 50.0


def test_null_group_min_requires_every_test_and_samples_count():
    missing_one = [
        {"accepted": True, "is_sample": True, "points": 10, "group_name": "A", "group_min": None},
        {"accepted": False, "is_sample": False, "points": 10, "group_name": "A"},
    ]
    both_passed = [
        {"accepted": True, "is_sample": True, "points": 10, "group_name": "A"},
        {"accepted": True, "is_sample": False, "points": 10, "group_name": "A", "group_min": None},
    ]

    assert calculate_score(100, 1, 2, test_results=missing_one) == 0.0
    assert calculate_score(100, 2, 2, test_results=both_passed) == 20.0


def test_partial_groups_without_points_share_equally_and_cap():
    results = [
        {"accepted": True, "is_sample": False, "points": None, "group_name": "A", "group_min": 2, "group_max_points": 10},
        {"accepted": True, "is_sample": False, "points": None, "group_name": "A", "group_min": None},
        {"accepted": False, "is_sample": False, "points": None, "group_name": "B", "group_min": 1},
        {"accepted": True, "is_sample": False, "points": None, "group_name": None},
        {"accepted": True, "is_sample": True, "points": None, "group_name": None},
    ]

    assert calculate_score(100, 4, 5, partial_scoring=True, test_results=results) == 43.33


def test_grouped_all_or_nothing_still_requires_every_test():
    failed = [
        {"accepted": True, "is_sample": False, "points": None, "group_name": "A", "group_min": 1, "group_max_points": 10},
        {"accepted": False, "is_sample": False, "points": None, "group_name": "B"},
    ]
    passed = [
        {"accepted": True, "is_sample": False, "points": None, "group_name": "A", "group_min": 1, "group_max_points": 10},
        {"accepted": True, "is_sample": True, "points": None, "group_name": "B"},
    ]

    assert calculate_score(80, 1, 2, test_results=failed) == 0.0
    assert calculate_score(80, 2, 2, test_results=passed) == 80.0


def test_no_group_score_is_full_only_when_every_test_passes():
    failed = [
        {"accepted": True, "is_sample": False, "points": None, "group_name": None},
        {"accepted": False, "is_sample": False, "points": None, "group_name": ""},
    ]
    passed = [
        {"accepted": True, "is_sample": False, "points": None},
        {"accepted": True, "is_sample": True, "points": None},
    ]

    assert calculate_score(100, 1, 2, test_results=failed) == 0.0
    assert calculate_score(100, 1, 2) == 0.0
    assert calculate_score(100, 2, 2, test_results=passed) == 100.0
    assert calculate_score(100, 2, 2) == 100.0


def test_group_bounds_are_stored_and_snapshotted(client, admin_headers, demo_task):
    created = client.post(
        f"/api/tasks/{demo_task['id']}/tests",
        headers=admin_headers,
        json={
            "input_data": "1\n",
            "output_data": "1\n",
            "is_sample": False,
            "group_name": "easy",
            "group_min": 2,
            "group_max_points": 30.5,
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["group_min"] == 2
    assert created.json()["group_max_points"] == 30.5

    cleared = client.patch(
        f"/api/tests/{created.json()['id']}",
        headers=admin_headers,
        json={"group_min": None, "group_max_points": 0},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["group_min"] is None
    assert cleared.json()["group_max_points"] == 0

    versions = client.get(f"/api/tasks/{demo_task['id']}/versions", headers=admin_headers)
    assert versions.status_code == 200, versions.text
    snapshot = versions.json()[0]["tests_snapshot"]
    stored = next(item for item in snapshot if item.get("group_name") == "easy")
    assert stored["group_min"] is None
    assert stored["group_max_points"] == 0
