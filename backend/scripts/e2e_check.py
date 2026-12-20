"""End-to-end check against a running LeadBot stack (API + worker + beat).

Usage:  python scripts/e2e_check.py --base http://localhost:8000 --email admin@... --password ...
          [--seeds url1,url2] [--osm-city Kathmandu --osm-country NP] [--check-schedule]
Exits non-zero if any check fails.
"""
from __future__ import annotations

import argparse
import csv
import io
import sys
import time

import httpx

FAIL: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        FAIL.append(msg)


def wait_run(c: httpx.Client, cid: int, timeout: int = 600) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        runs = c.get(f"/api/campaigns/{cid}/runs").json()
        if runs and runs[0]["status"] in ("completed", "failed"):
            return runs[0]
        time.sleep(3)
    return c.get(f"/api/campaigns/{cid}/runs").json()[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--seeds", default="")
    ap.add_argument("--country", default="NP")
    ap.add_argument("--osm-city", default="")
    ap.add_argument("--osm-country", default="")
    ap.add_argument("--osm-max", type=int, default=8)
    ap.add_argument("--check-schedule", action="store_true")
    a = ap.parse_args()

    c = httpx.Client(base_url=a.base, timeout=60)
    print("1. Health + login")
    check(c.get("/api/health").json().get("status") == "ok", "API healthy")
    tok = c.post("/api/auth/token", data={"username": a.email, "password": a.password})
    check(tok.status_code == 200, "admin can log in")
    c.headers["Authorization"] = "Bearer " + tok.json()["access_token"]

    if a.seeds:
        print("2. Manual-seed campaign through Celery workers")
        seeds = [s for s in a.seeds.split(",") if s]
        r = c.post("/api/campaigns", json={"name": f"E2E seeds {int(time.time())}", "country": a.country,
                                           "industry": "IT & Software", "sources": ["manual"], "seed_urls": seeds})
        check(r.status_code == 201, f"campaign created ({r.status_code})")
        cid = r.json()["id"]
        t0 = time.time()
        check(c.post(f"/api/campaigns/{cid}/run").status_code == 202, "run accepted (async)")
        check(c.post(f"/api/campaigns/{cid}/run").status_code == 409, "duplicate run rejected while running")
        run = wait_run(c, cid)
        print(f"     run: {run['status']} discovered={run['discovered']} processed={run['processed']} "
              f"failed={run['failed']} in {time.time() - t0:.1f}s  error={run['error']}")
        check(run["status"] == "completed", "run completed")
        check(run["processed"] + run["failed"] == run["total"], "all companies accounted for")
        leads = c.get(f"/api/leads?campaign_id={cid}&page_size=200").json()["items"]
        print(f"     {'score':>5}  {'site':9} {'domain':28} {'name':32} {'email':34} phone")
        for lead in leads:
            print(f"     {lead['score']:>5}  {lead['site_status']:9} {lead['domain'][:28]:28} {(lead['name'] or '')[:32]:32} "
                  f"{(lead['primary_email'] or '-')[:34]:34} {lead['primary_phone'] or '-'}")
        check(len(leads) == run["discovered"], "every discovered company is a lead")

    if a.osm_city or a.osm_country:
        print("3. OpenStreetMap discovery campaign (live Overpass API)")
        r = c.post("/api/campaigns", json={"name": f"E2E OSM {int(time.time())}", "country": a.osm_country or None,
                                           "city": a.osm_city or None, "industry": "IT & Software",
                                           "sources": ["osm"], "max_companies": a.osm_max})
        check(r.status_code == 201, "OSM campaign created")
        cid = r.json()["id"]
        c.post(f"/api/campaigns/{cid}/run")
        run = wait_run(c, cid, timeout=900)
        print(f"     run: {run['status']} discovered={run['discovered']} processed={run['processed']} failed={run['failed']} error={run['error']}")
        check(run["status"] == "completed", "OSM run completed")
        check(run["discovered"] > 0, "OSM returned companies")
        leads = c.get(f"/api/leads?campaign_id={cid}&page_size=200").json()["items"]
        for lead in leads:
            print(f"     {lead['score']:>5}  {lead['site_status']:9} {lead['domain'][:28]:28} {(lead['name'] or '')[:32]:32} "
                  f"{(lead['primary_email'] or '-')[:34]:34} {lead['primary_phone'] or '-'}")

    print("4. Export")
    r = c.get("/api/leads/export?fmt=csv")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    check(r.status_code == 200 and len(rows) > 1, f"CSV export has {len(rows) - 1} rows")
    r = c.get("/api/leads/export?fmt=xlsx")
    check(r.status_code == 200 and r.content[:2] == b"PK", "Excel export is a valid xlsx")
    stats = c.get("/api/leads/stats").json()
    print(f"     stats: {stats}")

    if a.check_schedule and a.seeds:
        print("5. Scheduler (Celery Beat) fires a cron campaign by itself")
        r = c.post("/api/campaigns", json={"name": "E2E schedule", "sources": ["manual"], "country": a.country,
                                           "seed_urls": a.seeds.split(",")[:1], "schedule_cron": "* * * * *"})
        cid = r.json()["id"]
        deadline = time.time() + 200
        runs: list = []
        while time.time() < deadline and not runs:
            time.sleep(10)
            runs = c.get(f"/api/campaigns/{cid}/runs").json()
        check(bool(runs) and runs[-1]["trigger"] == "schedule", "beat started the campaign without a click")
        c.patch(f"/api/campaigns/{cid}", json={"is_active": False})

    print(f"\n{'ALL CHECKS PASSED' if not FAIL else f'{len(FAIL)} CHECK(S) FAILED'}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
