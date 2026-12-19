"""A reserved folder covers everything below it, in both directions."""

import pytest
from conftest import auth, claim, inbox, start
from test_continuity_drafts import build, device
from test_files import upload

from angysync.bridge import Keeper
from angysync.client import Binding, Client


@pytest.mark.parametrize(
    "held,wanted",
    [("src", "src/cart.py"), ("src/cart.py", "src"), ("SRC", "src/a/b.py"), ("a/b/c", "a")],
)
def test_overlapping_paths_are_busy(api, team, held, wanted):
    a, b, _ = team
    claim(api, a, start(api, a), [held])
    result = claim(api, b, start(api, b), [wanted])
    assert not result["ok"] and not result["acquired"]
    assert [item["path"] for item in result["blocked"]] == [held]


@pytest.mark.parametrize(
    "held,wanted", [("src", "src2/a.py"), ("src", "src-old"), ("a_b", "axb/c"), ("src/a", "src/b")]
)
def test_neighbouring_paths_stay_independent(api, team, held, wanted):
    a, b, _ = team
    claim(api, a, start(api, a), [held])
    assert claim(api, b, start(api, b), [wanted])["ok"]


def test_folder_claim_names_every_holder(api, team):
    a, b, c = team
    claim(api, a, start(api, a), ["src/a.py"])
    claim(api, b, start(api, b), ["src/b.py"])
    result = claim(api, c, start(api, c), ["src", "docs"], atomic=False)
    assert sorted(item["path"] for item in result["blocked"]) == ["src/a.py", "src/b.py"]
    assert [item["path"] for item in result["acquired"]] == ["docs"]


def test_one_job_may_hold_a_folder_and_a_file_inside(api, team):
    job = start(api, team[0])
    assert claim(api, team[0], job, ["src", "src/a.py"])["ok"]
    assert claim(api, team[0], job, ["src/b.py"])["ok"]


def test_waiting_job_is_told_to_retry_the_path_it_asked_for(api, team):
    a, b, _ = team
    first = start(api, a)
    later = start(api, b)
    claim(api, a, first, ["src"])
    claim(api, b, later, ["src/cart.py"])
    assert inbox(api, b)["conflicts"][0]["paths"] == ["src/cart.py"]
    api.post(f"/v1/jobs/{first}/finish", headers=auth(a["token"])).raise_for_status()
    assert [item["path"] for item in inbox(api, b)["available"]] == ["src/cart.py"]
    assert claim(api, b, later, ["src/cart.py"])["ok"]
    assert not inbox(api, b)["available"]


def test_shared_file_cannot_be_published_into_a_reserved_folder(api, team):
    a, b, _ = team
    claim(api, a, start(api, a), ["art"])
    body = {"path": "art/map.blend", "size": 1, "sha256": "0" * 64}
    assert api.post("/v1/uploads", headers=auth(b["token"]), json=body).status_code == 409
    assert upload(api, a, b"x", path="art/map.blend")["id"]


def test_draft_cannot_start_inside_a_reserved_folder(api, team):
    person = device(api, team[0])
    other = start(api, team[1])
    claim(api, team[1], other, ["src"])
    assert build(api, person).status_code == 409
    api.post(f"/v1/jobs/{other}/finish", headers=auth(team[1]["token"])).raise_for_status()
    assert build(api, person).is_success


def test_paired_watch_renews_claims_made_by_other_commands(api, team, tmp_path):
    from angysync.paired import track_reservations

    job = start(api, team[0])
    lease = claim(api, team[0], job, ["src/a.py"])["acquired"][0]["id"]
    claim(api, team[1], start(api, team[1]), ["src/other.py"])
    client = Client(Binding(tmp_path, "http://localhost", team[0]["token"]), http=api)
    keeper = Keeper(client)
    keeper.touch(job, [])
    track_reservations(client, job, keeper)
    assert keeper.ids[job] == {lease}


def test_unrelated_live_leases_do_not_turn_ancestor_probes_into_room_scans(api, team):
    from types import SimpleNamespace

    from angysync.coordination import overlapping

    user = team[0]
    job = start(api, user)
    store = api.app.state.store
    now = store.clock()
    with store.db(write=True) as db:
        db.executemany(
            "INSERT INTO leases VALUES (?,?,?,?,?,?)",
            (
                (f"{i:024x}", user["room"], job, f"other/{i}", f"other/{i}", now + 120)
                for i in range(2000)
            ),
        )
        s = SimpleNamespace(room=user["room"], db=db, now=now)
        for path in ("app/views/main.py", "src/" * 12 + "file.py"):
            # Interrupt at 2,000 VM instructions, well above the cost of keyed probes
            # and below one full scan of 2,000 unrelated entries. No clock thresholds.
            db.set_progress_handler(lambda: 1, 2000)
            try:
                assert not overlapping(s, path)
            finally:
                db.set_progress_handler(None, 0)
