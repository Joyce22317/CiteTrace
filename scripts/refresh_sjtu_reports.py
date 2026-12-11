"""Re-render the three completed course reports without changing stored evidence."""
import sys
from pathlib import Path

from sjtu_editorial_report import ADJUST, RUNS, read

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from citation_audit.controller import Controller
from citation_audit.report import check_report, render_report
from citation_audit.state import State, atomic_write


def refresh(root):
    state = State(root)
    config = read(root/"effective-config.json")
    results = read(root/"catalog.json")
    table = read(root/"evidence.json")
    events = read(root/"events.json")
    fulltext = Controller(state, config, {}).fulltext
    current = root/"report.html"
    old = root/"report-before-visual.html"
    if not old.exists():
        atomic_write(old, current.read_bytes())
    render_report(state, results, config, table, events, name="report-visual-preview.html", editorial=ADJUST)
    result = check_report(state, results, config, fulltext, report="report-visual-preview.html")
    (root/"report-visual-preview.html").replace(current)
    return result


if __name__=="__main__":
    for root in RUNS:
        print(root.name, refresh(root))
