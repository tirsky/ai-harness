"""Self-contained, script-free report. Render only aggregate fields."""
from html import escape


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f1f4f6;color:#172c3c;font:15px/1.5 system-ui,sans-serif}
main{max-width:1140px;margin:auto;padding:38px 24px}header{border-top:4px solid #107362;padding-top:20px}
small,th{color:#435c6b;font-size:12px;letter-spacing:.05em;text-transform:uppercase}
h1{font-size:clamp(28px,5vw,42px);margin:.25em 0;letter-spacing:-.04em}h2{font-size:21px;margin:0}
p{color:#465f6e;margin:.4em 0 1em}aside{display:inline-block;background:#fff0cd;color:#704609;padding:5px 12px;
font-weight:650;border-radius:5px;margin-bottom:6px}.grid{display:grid;grid-template-columns:repeat(auto-fit,
minmax(min(100%,420px),1fr));gap:18px;margin:24px 0}article,section{background:white;padding:24px;
border:1px solid #d9e2e5;border-radius:12px;min-width:0;overflow-wrap:anywhere}
section{margin-top:22px}.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;text-align:right;
font-variant-numeric:tabular-nums}th,td{border-bottom:1px solid #e6ecef;padding:9px 6px}
th:first-child,td:first-child{text-align:left}strong{font-size:32px;font-weight:650;letter-spacing:-.04em}
b{font-weight:600}summary{cursor:pointer;color:#115d5e;font-weight:650;margin-top:16px}
meter{display:block;width:100%;height:18px;margin-bottom:10px}meter::-webkit-meter-optimum-value{background:#117865}
.warn{color:#9c3d12}.minor{font-size:13px}footer{font-size:13px;color:#435c6b}
@media(max-width:500px){main{padding:18px 12px}article,section{padding:16px}th,td{padding:8px 3px}}
@media print{body{background:white}main{padding:0}article,section{break-inside:avoid}summary{color:black}}
"""


def fmt(value):
    if value is None:
        return "—"
    if type(value) is float:
        return f"{value:.4g}"
    return escape(str(value))


def pct(value):
    return f"{100 * value:.1f}%" if value is not None else "—"


def table(headers, rows):
    cols = "".join(f"<th>{fmt(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{fmt(cell)}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{cols}</tr></thead><tbody>{body}</tbody></table></div>'


def detail(title, inner):
    return f"<details><summary>{title}</summary>{inner}</details>"


def card(arm, k):
    revision, model, variant, workers, prompt, env = map(fmt, arm["arm"])
    n, wins = arm["attempts"], arm["successes"]
    hard = arm["verdicts"].get("hard_fail", 0)
    route = arm["routing"]
    retrieval = arm["retrieval"]
    failures = sorted(arm["failures"].items(), key=lambda pair: -pair[1])
    head = f"""<article><small>{model} · {workers} {"worker" if workers == "1" else "workers"}</small><h2>{variant}</h2>
    <p class="minor">{revision} · {prompt} · {env}</p><strong>{wins} / {n}</strong> successful
    <meter value="{wins}" max="{n}" aria-label="Successful attempts"></meter>
    <b class="{'warn' if hard else ''}">{hard} hard failures</b> · {n - arm['statuses'].get('completed', 0)} incomplete"""
    history = table(("UTC day", "Successes", "Attempts"), arm["trend"])
    profile = table(("Context", "Mean", "Measured"),
                    ((key.replace("_", " "), item["mean"], item["n"])
                     for key, item in arm["context"].items()))
    metrics = table(("Measure", "Value"), [
        ("Outcome points", " / ".join(map(str, arm["outcome"]))),
        ("Trajectory checks", " / ".join(map(str, arm["trajectory"]))),
        ("Exact skill set", f'{route.get("exact", 0)} / {route.get("measured", 0)}'),
        ("Missed / extra skills", f'{route.get("missed", 0)} / {route.get("extra", 0)}'),
        ("Input cache hit rate", pct(arm["cache_hit_ratio"])),
        ("Cost coverage", f'{arm["cost_coverage"]["n"]} / {n}'),
        ("Tokens per success", arm["tokens_per_success"]),
    ])
    parts = [head, metrics, detail("Status and failed checks",
             table(("Status", "Count"), arm["statuses"].items()) +
             (table(("Failed check", "Count"), failures) if failures else ""))]
    if retrieval:
        parts.append(detail(f"Retrieval at K = {k}", table(("Metric", "Mean", "Measured"),
            ((name.replace("_", " "), values["mean"], values["n"]) for name, values in retrieval.items()))))
    if arm["confusion"]:
        parts.append(detail("Skill mismatches", table(("Expected", "Loaded", "Count"), arm["confusion"])))
    if arm["by_outcome"]:
        parts.append(detail("Outcomes by routing and retrieval", table(
            ("Group", "Successes", "Attempts", "USD"),
            ((key, item["successes"], item["attempts"], item["cost_usd"])
             for key, item in sorted(arm["by_outcome"].items())))))
    parts += [detail("Context and tools", profile), detail("Daily results", history), "</article>"]
    return "".join(parts)


def render(data):
    banner = "<aside>Synthetic replay · illustrative usage and cost</aside>" if data["synthetic"] else ""
    summary = table(("Variant", "Model", "Revision", "Workers", "Success", "Median s", "USD / success"),
                    ((a["arm"][2], a["arm"][1], a["arm"][0], a["arm"][3],
                      pct(a["successes"] / a["attempts"]), a["median_seconds"], a["usd_per_success"])
                     for a in data["arms"]))
    cards = "".join(card(arm, data["k"]) for arm in data["arms"])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>AI Harness · Evaluation report</title><style>{STYLE}</style></head>
<body><main><header><small>AI Harness / Evaluations</small><h1>Run comparison</h1>{banner}
<p>Success requires full outcome points, a complete trace, all applicable checks and no hard failure.</p>
</header><section><h2>All attempts</h2>{summary}</section><div class="grid">{cards}</div>
<footer>Costs include unsuccessful attempts. A dash means unknown or undefined. Inspect coverage before
comparing groups. Use paired comparisons for regression decisions.</footer></main></body></html>"""
