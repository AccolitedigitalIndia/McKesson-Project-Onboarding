"""Local Step 1 demo driver: sends MuleSoft messages and answers staff tasks. Dev only."""
import json, subprocess, sys, time, urllib.request, urllib.error, os

MULE = "http://localhost:8281/api/salesforce/opportunities/secure-voc"
RUNNER = "http://localhost:8214"
K_BFF = os.environ.get("K_BFF", "demo-bff-internal-0123456789-abc")
SCOPE = "00000000-0000-0000-0000-000000010000"
STAFF = {"sales": "00000000-0000-0000-0002-000000000011", "lead": "00000000-0000-0000-0002-000000000012",
         "spec1": "00000000-0000-0000-0002-000000000013", "spec2": "00000000-0000-0000-0002-000000000014"}


def sql(q):
    r = subprocess.run(["docker", "exec", "demo-pg", "psql", "-U", "postgres", "-d", "onboard_demo", "-At", "-F", " | ", "-c", q],
                       capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


def http(method, url, body=None, headers=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def base(opp, **kw):
    d = {"opportunity_id": opp, "account_id": "001" + opp[-6:], "account_name": "Patel Ophthalmology",
         "customer_type": "independent_pharmacy",
         "contact": {"email": "amit.patel@patelophthalmology.com", "first_name": "Amit", "last_name": "Patel"},
         "legal_name": "Patel Ophthalmology PLLC", "address": {"line1": "100 Main St", "city": "Austin", "state": "TX", "zip": "78701"},
         "specialty": "Ophthalmology", "est_drug_spend": 250000, "services": ["pharmacy"], "location_count": 2,
         "existing_customer": False, "npi": "1750688206"}
    for k, v in kw.items():
        if v is None:
            d.pop(k, None)
        else:
            d[k] = v
    return d


def send(body):
    return http("POST", MULE, body)


def case_of(opp):
    return sql(f"select c.uid from runtime.onboarding_case c join runtime.external_ref e on e.onboarding_case_uid=c.uid where e.external_id='{opp}' limit 1")


def tasks(case, status="open"):
    return sql(f"select uid||' | '||title||' | '||status||' | '||coalesce(outcome,'') from runtime.task where onboarding_case_uid='{case}'" + (f" and status='{status}'" if status else "") + " order by created_at")


def wait_task(case, frag, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        for line in tasks(case).splitlines():
            if frag.lower() in line.lower():
                return line.split(" | ")[0]
        time.sleep(3)
    return None


def answer(task, ans, who="sales", **kw):
    body = {"actor": STAFF[who], "answer": ans, **kw}
    return http("POST", f"{RUNNER}/tasks/{task}/approve", body,
                {"X-Service-Token": K_BFF, "X-Tenant-Scope": SCOPE, "X-Actor-Uid": STAFF[who]})
