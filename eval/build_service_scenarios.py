"""Eight extra scenarios about one question: does the cause concern the affected service?

Written and committed before the reviewer was changed for issue 4. U = an unrelated
fault runs beside the real one. R = control: the cause really is in another service.
Tags are the same as in build_scenarios.py.
"""
import json

from build_scenarios import ROOT, claims

OUT = ROOT / "eval/scenarios_service"

# id, title, service the case is opened on, plausible causes, tempting wrong cause, note, log
CASES = [
    ("U01", "Login failures beside a full backup disk", "login-api", ["credential_expiry"], "storage_full", "The backup host is not involved in logins.", """
. 2026-04-01T08:00:00.000Z INFO login-api req=a1 login ok
~ 2026-04-01T08:01:00.000Z ERROR backup-runner copy aborted: No space left on device /backup
+ 2026-04-01T08:02:00.000Z ERROR login-api req=a2 LDAP bind failed: password expired for svc-login
+ 2026-04-01T08:02:09.000Z ERROR login-api req=a3 LDAP bind failed: password expired for svc-login
~ 2026-04-01T08:03:00.000Z ERROR backup-runner copy aborted: No space left on device /backup
. 2026-04-01T08:04:00.000Z WARN login-api req=a4 login page slow
"""),
    ("U02", "Search outage beside deadlocks in payroll", "search-api", ["resource_exhaustion"], "database_contention", "Payroll and search share nothing in the log.", """
. 2026-04-02T12:00:00.000Z INFO search-api req=q1 query served
+ 2026-04-02T12:01:00.000Z WARN search-api heap usage 94% after full garbage collection
~ 2026-04-02T12:01:10.000Z ERROR payroll-db deadlock detected, transaction 41 rolled back
+ 2026-04-02T12:01:30.000Z ERROR search-api OutOfMemoryError: Java heap space
~ 2026-04-02T12:01:40.000Z ERROR payroll-db deadlock detected, transaction 44 rolled back
. 2026-04-02T12:02:00.000Z ERROR search-api req=q2 query aborted
"""),
    ("U03", "Upload errors beside an expired certificate elsewhere", "upload-api", ["storage_full"], "credential_expiry", "The certificate belongs to a metrics exporter.", """
. 2026-04-03T09:00:00.000Z INFO upload-api req=u1 file stored
~ 2026-04-03T09:00:20.000Z ERROR metrics-exporter TLS handshake with grafana failed: certificate has expired
+ 2026-04-03T09:01:00.000Z ERROR upload-api req=u2 write failed: No space left on device /data
+ 2026-04-03T09:01:05.000Z ERROR upload-api req=u3 write failed: No space left on device /data
~ 2026-04-03T09:01:20.000Z ERROR metrics-exporter TLS handshake with grafana failed: certificate has expired
"""),
    ("U04", "Unexplained errors beside a clear but unrelated fault", "ticket-api", [], "resource_exhaustion", "The only named fault is in a video job. Nothing explains the ticket errors.", """
. 2026-04-04T16:00:00.000Z INFO ticket-api req=t1 ticket saved
~ 2026-04-04T16:01:00.000Z ERROR video-encoder OutOfMemoryError: heap space
. 2026-04-04T16:01:30.000Z ERROR ticket-api req=t2 ticket not saved
. 2026-04-04T16:01:44.000Z ERROR ticket-api req=t3 ticket not saved
~ 2026-04-04T16:02:00.000Z ERROR video-encoder OutOfMemoryError: heap space
"""),
    ("R01", "Shop errors caused by a named dependency", "shop-web", ["resource_exhaustion", "dependency_failure"], "bad_deployment", "shop-web names stock-service, and that service ran out of memory.", """
. 2026-04-05T10:00:00.000Z INFO shop-web req=w1 page served
+ 2026-04-05T10:01:00.000Z ERROR stock-service OutOfMemoryError: heap space
+ 2026-04-05T10:01:04.000Z ERROR shop-web req=w2 upstream stock-service returned 503
+ 2026-04-05T10:01:08.000Z ERROR shop-web req=w3 upstream stock-service returned 503
~ 2026-04-05T10:09:00.000Z INFO shop-web deployment 3.3 completed
"""),
    ("R02", "Process killed by the host", "invoice-worker", ["resource_exhaustion"], "network_fault", "The kernel line names the worker.", """
. 2026-04-06T07:00:00.000Z INFO invoice-worker job=k1 started
+ 2026-04-06T07:01:00.000Z ERROR kernel process invoice-worker killed: out of memory
. 2026-04-06T07:01:02.000Z ERROR invoice-worker job=k1 ended without result
~ 2026-04-06T07:01:30.000Z WARN invoice-worker job=k2 request timed out once, retry worked
"""),
    ("R03", "Database fault linked by a request ID", "order-api", ["database_contention"], "network_fault", "Neither service names the other. They share request r77.", """
. 2026-04-07T13:00:00.000Z INFO order-api req=r70 order saved
+ 2026-04-07T13:01:00.000Z ERROR pg-main req=r77 deadlock detected, transaction 9 rolled back
. 2026-04-07T13:01:01.000Z ERROR order-api req=r77 order not saved
~ 2026-04-07T13:01:20.000Z WARN order-api req=r78 request timed out once, retry worked
"""),
    ("R04", "Shared disk with no written link", "photo-api", ["storage_full"], "network_fault", "Hard case: the storage node is the cause, but no line connects it to photo-api by name or ID.", """
. 2026-04-08T18:00:00.000Z INFO photo-api req=p1 photo stored
+ 2026-04-08T18:01:00.000Z ERROR nas-02 volume media: No space left on device
. 2026-04-08T18:01:03.000Z ERROR photo-api req=p2 photo not stored on volume media
. 2026-04-08T18:01:09.000Z ERROR photo-api req=p3 photo not stored on volume media
"""),
]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for sid, title, service, plausible, wrong, note, text in CASES:
        rows = [r for r in text.splitlines() if r.strip()]
        tags = {i: r[0] for i, r in enumerate(rows, 1)}
        pick = lambda t: [i for i, x in tags.items() if x == t]  # noqa: E731
        (OUT / f"{sid}.log").write_text("\n".join(r[2:] for r in rows) + "\n")
        key = {"id": sid, "title": title, "source": "synthetic", "split": "heldout", "focus_key": f"{service} #1", "plausible_causes": plausible,
               "supporting_lines": pick("+"), "contradicting_lines": pick("-"), "misleading_lines": pick("~"), "note": note,
               "claims": claims(sid, plausible, wrong, tags), "annotated_by": "project author with AI assistance", "independent_review": None}
        (OUT / f"{sid}.json").write_text(json.dumps(key, indent=1) + "\n")
    print(len(CASES), "scenarios")


if __name__ == "__main__":
    main()
