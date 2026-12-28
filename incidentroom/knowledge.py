"""Catalogue of possible causes: what would support each, and what would count against it.

``direct`` text states the condition itself. ``symptom`` text is only compatible with it.
Next checks and remediations are descriptions for a simulated team, never commands.
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Cause:
    label: str
    direct: re.Pattern | None
    symptom: re.Pattern | None
    counter: re.Pattern | None
    checks: tuple[str, ...]
    remedy: str
    expected: str


def rx(p: str | None):
    return re.compile(p, re.I) if p else None


CATEGORIES: dict[str, Cause] = {
    "write_pipeline_failure": Cause(
        "Block write pipeline broke off",
        rx(r"writeBlock .*received exception|exception (in receiveBlock|writing block)|PacketResponder .*(exception|interrupted)"),
        rx(r"receiving empty packet"),
        None,
        ("Compare the logs of the sending and receiving data nodes for the same minute", "Check whether the block has enough finished replicas"),
        "Re-create the missing replica from a healthy copy", "The block reaches its target replica count"),
    "network_fault": Cause(
        "Network interruption between nodes",
        rx(r"connection reset|broken pipe|no route to host|network (is )?unreachable|packet loss ([1-9]\d?|100)\s?%|link (is )?down"),
        rx(r"could not read from stream|tim(ed|e) ?out|got exception while serving|failed to transfer"),
        rx(r"packet loss 0\s?%|network probe ok"),
        ("Check interface errors and packet loss for the two hosts in that minute",),
        "Move traffic to the redundant network path", "Timeouts between the two hosts stop"),
    "storage_full": Cause(
        "Storage ran out of space",
        rx(r"no space left on device|disk (is )?full|quota exceeded|disk usage (9[5-9]|100)\s?%"),
        rx(r"write failed|read-only file system"),
        rx(r"disk usage ([0-8]?\d)\s?%"),
        ("Check free space and inode use on the affected volume at the time",),
        "Extend the volume and rotate old files", "Writes succeed and usage falls below 80%"),
    "metadata_inconsistency": Cause(
        "Block metadata and stored replicas disagree",
        rx(r"not found in volumeMap|does not belong to any file|redundant addStoredBlock|already existing block"),
        rx(r"reopen block"),
        None,
        ("Compare the name node's block map with the replica list on the node", "Check whether the same delete was requested twice"),
        "Reconcile the block report of the affected node", "The node reports the same replicas as the block map"),
    "read_serving_failure": Cause(
        "A node failed while serving block reads",
        rx(r"got exception while serving"),
        rx(r"failed to transfer"),
        rx(r"served block"),
        ("Check whether the reader closed the connection early", "Compare failures per serving node"),
        "Direct reads to another replica", "Reads of the block succeed from the other node"),
    "resource_exhaustion": Cause(
        "A resource limit was reached",
        rx(r"out ?of ?memory|heap space|could not obtain connection from pool|pool (is )?exhausted|too many open files|pool usage (\d+)/\1\b|cpu (usage )?(9[5-9]|100)\s?%"),
        rx(r"heap usage [89]\d%|requests waiting|pool usage|queue (is )?full|garbage collection"),
        rx(r"memory usage ([0-6]?\d)\s?%|pool usage ([0-9]|[12]\d)/50"),
        ("Plot memory, connections and queue length before the first error",),
        "Raise the limit and restart one instance at a time", "Usage stays below 80% of the limit"),
    "bad_deployment": Cause(
        "A deployment or configuration change introduced a fault",
        rx(r"(invalid|unknown|missing|cannot parse) .*(setting|config\w*|parameter)"),
        rx(r"deployment .*completed|configuration reloaded|revision \d+ applied|version .* (deployed|activated)"),
        rx(r"no deployment in the last"),
        ("Compare the error rate before and after the change", "Review the difference between the two versions"),
        "Roll back to the previous version", "The error rate returns to its earlier level"),
    "credential_expiry": Cause(
        "A certificate or credential expired",
        rx(r"certificate (has )?expired|certificate .*is past|token (has )?expired|password expired|notAfter=.*past"),
        rx(r"tls handshake .*failed|authentication failed|token rejected|unauthori[sz]ed|\b401\b"),
        rx(r"token accepted|authentication succeeded"),
        ("Check the validity dates of the credential used by the failing client",),
        "Issue and install a new credential", "Handshakes succeed with the new credential"),
    "dependency_failure": Cause(
        "A service that others depend on was unavailable",
        rx(r"upstream [\w-]+ returned 5\d\d|unavailable, 0 of \d+ replicas|0 of \d+ replicas ready|dependency .*(down|unavailable)"),
        rx(r"connection refused|returned (status )?5\d\d|service unavailable|circuit breaker open"),
        rx(r"health check ok"),
        ("Check the health history of the called service", "Compare error times on both sides"),
        "Send calls to a standby instance", "Calls to the dependency succeed"),
    "database_contention": Cause(
        "Database transactions blocked each other",
        rx(r"deadlock detected|lock wait .*exceeded"),
        rx(r"transaction .*rolled back|slow query"),
        None,
        ("Review the transactions named in the deadlock records",),
        "Retry in a fixed lock order", "No deadlock is recorded during the next sync"),
    "clock_skew": Cause(
        "Clocks on the machines disagree",
        rx(r"clock (offset|stepped|skew|drift)|time synchroni[sz]ation lost|issued in the future"),
        rx(r"not yet valid"),
        None,
        ("Compare the clock offset of each node with the time server",),
        "Resynchronise the node clock before it takes traffic", "The offset stays below 100 ms"),
    "operator_or_planned_action": Cause(
        "A planned or operator action explains the events",
        rx(r"maintenance window|planned (failover|restart|shutdown|test)|on operator request"),
        None,
        None,
        ("Confirm the change record and its approved time window",),
        "Suppress alerts during approved windows", "No alert fires in the next window"),
}

CHANGE = re.compile(r"deployment .*completed|configuration reloaded|revision \d+ applied|rollback|version .* (deployed|activated)|maintenance window", re.I)
CHANGE_START = re.compile(r"deployment .*completed|configuration reloaded|revision \d+ applied|version .* (deployed|activated)", re.I)
HEALTHY = re.compile(r"health check ok|probe ok|succeeded|accepted|\busage \d", re.I)
