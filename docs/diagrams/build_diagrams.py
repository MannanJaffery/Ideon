"""Generate the architecture, CI/CD and Kubernetes diagrams as standalone SVG files.

Usage (from the repository root):
    python docs/diagrams/build_diagrams.py            # writes docs/diagrams/*.svg
    node docs/diagrams/render_png.mjs                  # optional: SVG -> PNG (needs Playwright, see that file)

The SVGs are drawn by hand (boxes, panels, arrows) instead of auto-laid-out so that text stays readable
when GitHub scales the image to the README column width.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parent
FONT = "'Segoe UI', 'Helvetica Neue', Arial, sans-serif"

# colour themes: fill, stroke, title colour, body colour
INDIGO = ("#eef2ff", "#6366f1", "#312e81", "#4338ca")
GREEN = ("#ecfdf5", "#10b981", "#064e3b", "#047857")
ORANGE = ("#fff7ed", "#f97316", "#7c2d12", "#c2410c")
SLATE = ("#f8fafc", "#94a3b8", "#0f172a", "#475569")
RED = ("#fef2f2", "#ef4444", "#7f1d1d", "#b91c1c")
BLUE = ("#eff6ff", "#3b82f6", "#1e3a8a", "#1d4ed8")
AMBER = ("#fffbeb", "#f59e0b", "#78350f", "#b45309")


class Svg:
    def __init__(self, w: int, h: int, title: str) -> None:
        self.w, self.h, self.title = w, h, title
        self.parts: list[str] = []

    def panel(self, x, y, w, h, label, sub="", theme=SLATE, dashed=False):
        fill, stroke, tcol, _ = theme
        dash = ' stroke-dasharray="7 5"' if dashed else ""
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{fill}" fill-opacity="0.55" '
            f'stroke="{stroke}" stroke-width="1.6"{dash}/>'
        )
        self.parts.append(
            f'<text x="{x + 20}" y="{y + 28}" font-size="15" font-weight="700" fill="{tcol}" '
            f'letter-spacing="0.4">{escape(label.upper())}</text>'
        )
        if sub:
            self.parts.append(
                f'<text x="{x + 20}" y="{y + 48}" font-size="12.5" fill="#64748b">{escape(sub)}</text>'
            )

    def box(self, x, y, w, h, title, lines=(), theme=INDIGO, badge=""):
        fill, stroke, tcol, bcol = theme
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="11" fill="{fill}" stroke="{stroke}" '
            f'stroke-width="1.8" filter="url(#sh)"/>'
        )
        ty = y + 26
        self.parts.append(
            f'<text x="{x + w / 2}" y="{ty}" text-anchor="middle" font-size="16" font-weight="700" '
            f'fill="{tcol}">{escape(title)}</text>'
        )
        for i, line in enumerate(lines):
            self.parts.append(
                f'<text x="{x + w / 2}" y="{ty + 20 + i * 17}" text-anchor="middle" font-size="12.5" '
                f'fill="{bcol}">{escape(line)}</text>'
            )
        if badge:
            bw = 8 + 7.2 * len(badge)
            self.parts.append(
                f'<rect x="{x + w - bw - 8}" y="{y - 10}" width="{bw}" height="20" rx="10" fill="{stroke}"/>'
                f'<text x="{x + w - bw / 2 - 8}" y="{y + 4}" text-anchor="middle" font-size="11" '
                f'font-weight="700" fill="#fff">{escape(badge)}</text>'
            )

    def arrow(self, pts, label="", color="#475569", dashed=False, width=2.2, both=False, lx=None, ly=None):
        d = "M " + " L ".join(f"{px} {py}" for px, py in pts)
        dash = ' stroke-dasharray="7 5"' if dashed else ""
        marker = "url(#ah)" if color == "#475569" else f"url(#ah-{color.lstrip('#')})"
        start = marker.replace("ah", "ahs") if both else ""
        ms = f' marker-start="{start}"' if start else ""
        self.parts.append(
            f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}"{dash} marker-end="{marker}"{ms} '
            f'stroke-linejoin="round"/>'
        )
        if label:
            mx = lx if lx is not None else (pts[0][0] + pts[-1][0]) / 2
            my = ly if ly is not None else (pts[0][1] + pts[-1][1]) / 2
            tw = 9 + 6.6 * len(label)
            self.parts.append(
                f'<rect x="{mx - tw / 2}" y="{my - 11}" width="{tw}" height="20" rx="5" fill="#fff" '
                f'fill-opacity="0.95" stroke="#e2e8f0"/>'
                f'<text x="{mx}" y="{my + 4}" text-anchor="middle" font-size="11.5" font-weight="600" '
                f'fill="{color}">{escape(label)}</text>'
            )

    def text(self, x, y, s, size=13, color="#334155", weight=400, anchor="start"):
        self.parts.append(
            f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}" '
            f'text-anchor="{anchor}">{escape(s)}</text>'
        )

    def render(self) -> str:
        colors = {"#475569": "#475569", "#059669": "#059669", "#dc2626": "#dc2626", "#ea580c": "#ea580c"}
        markers = ""
        for c in colors:
            cid = "ah" if c == "#475569" else f"ah-{c.lstrip('#')}"
            markers += (
                f'<marker id="{cid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
                f'orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" fill="{c}"/></marker>'
            )
            sid = "ahs" if c == "#475569" else f"ahs-{c.lstrip('#')}"
            markers += (
                f'<marker id="{sid}" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="8" markerHeight="8" '
                f'orient="auto"><path d="M10 0 L0 5 L10 10 z" fill="{c}"/></marker>'
            )
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" '
            f'height="{self.h}" font-family="{FONT}" role="img" aria-label="{escape(self.title)}">'
            f"<title>{escape(self.title)}</title>"
            f'<defs><filter id="sh" x="-5%" y="-5%" width="110%" height="120%">'
            f'<feDropShadow dx="0" dy="2" stdDeviation="2.5" flood-color="#0f172a" flood-opacity="0.12"/></filter>'
            f"{markers}</defs>"
            f'<rect width="{self.w}" height="{self.h}" fill="#ffffff"/>' + "".join(self.parts) + "</svg>"
        )


# --------------------------------------------------------------------------------------------------
def architecture() -> str:
    s = Svg(1600, 1010, "Ideon system architecture")
    s.text(50, 40, "Ideon · system architecture", 22, "#0f172a", 700)
    s.text(50, 62, "9 Python services + 1 React app · 10 images · 13 Kubernetes workloads", 13, "#64748b")

    # row 1: request path
    y1, h1 = 90, 104
    s.box(50, y1, 190, h1, "Student", ["Browser"], SLATE)
    s.box(300, y1, 200, h1, "Ingress", ["ideon.local"], SLATE)
    s.box(560, y1, 250, h1, "UI :8080", ["React 18 + TypeScript", "nginx, /api proxy, SSE-safe"], INDIGO)
    s.box(880, y1, 330, h1, "Gateway :8000", ["JWT auth · SSE · rate limits", "versioned cache · Alembic", "HPA: 2 to 5 replicas"], INDIGO)
    s.box(1280, y1, 270, h1, "Orchestrator :8001", ["Discover / Validate flows", "durable state · retries", "budgets · approvals"], INDIGO)
    cy = y1 + h1 / 2
    s.arrow([(240, cy), (300, cy)], "HTTPS", lx=270, ly=cy - 22)
    s.arrow([(500, cy), (560, cy)], lx=530)
    s.arrow([(810, cy), (880, cy)], "/api", lx=845, ly=cy - 22)
    s.arrow([(1210, cy), (1280, cy)], "run", lx=1245, ly=cy - 22)

    # panels
    py, ph = 280, 330
    s.panel(50, py, 730, ph, "Evidence pipeline", "scouts gather public data; one service touches the internet", INDIGO)
    s.panel(820, py, 730, ph, "Reasoning and decision", "models score with citations; rules decide", GREEN)

    # evidence panel boxes
    by = py + 90
    s.box(80, by, 200, 128, "Tool layer :8002", ["the ONLY internet exit", "allow-list · robots.txt", "rate limits · cache", "injection sanitiser"], ORANGE)
    s.box(330, by, 190, 128, "Scouts :8008", ["Hacker News · GitHub", "Product Hunt · YC", "CronJobs + on demand"], INDIGO)
    s.box(570, by, 190, 128, "Knowledge base :8003", ["hybrid BM25 + vector", "fusion · rerank", "ingestion · niches"], INDIGO)
    s.arrow([(330, by + 64), (280, by + 64)], lx=305, ly=by + 64 - 28)
    s.arrow([(520, by + 64), (570, by + 64)], "cards", lx=545, ly=by + 64 - 28)

    # reasoning panel boxes
    s.box(850, by, 200, 128, "Agents :8004", ["Ideator · Gap analyst · Skeptic", "6 scorers · critic", "input / output rails"], INDIGO)
    s.box(1100, by, 200, 128, "Scorer :8005", ["fine-tuned model or", "heuristic-baseline@v1", "hosted-model fallback"], INDIGO)
    s.box(1350, by, 170, 128, "Verdict :8006", ["deterministic", "NO LLM · 4 hard gates", "sensitivity · what-if"], GREEN)
    s.arrow([(1050, by + 64), (1100, by + 64)], lx=1075, ly=by + 64 - 28)
    s.box(1330, 520, 190, 72, "AgentOps :8007", ["traces · cost · latency · drift"], INDIGO)
    s.text(215, by + 158, "Fetched text is data: injected instructions are stripped.", 12.5, "#4338ca", 600)
    s.text(215, by + 178, "Scouts notify AgentOps after every run (drift report).", 12.5, "#64748b")

    # orchestrator -> panels
    s.arrow([(1415, y1 + h1), (1415, 240), (1185, 240), (1185, py)])
    s.text(1300, 228, "orchestrates", 12, "#475569", 600, "middle")
    s.arrow([(1415, 240), (415, 240), (415, py)], lx=800, ly=240)

    # external row
    ey = 665
    s.box(80, ey, 280, 78, "Public sources", ["Hacker News · GitHub", "Product Hunt · YC"], SLATE)
    s.box(900, ey, 350, 78, "Hosted LLM (Groq)", ["optional · labelled fallback", "offline heuristics without a key"], SLATE)
    s.arrow([(180, by + 128), (180, ey)], "only egress", color="#ea580c", width=3.2, lx=180, ly=(by + 128 + ey) / 2 + 2)
    s.arrow([(1200, by + 128), (1200, ey)], "fallback", dashed=True, lx=1200, ly=(by + 128 + ey) / 2)
    s.arrow([(950, by + 128), (950, ey)], "fallback", dashed=True, lx=950, ly=(by + 128 + ey) / 2)

    # state band
    sy = 790
    s.panel(50, sy, 1500, 190, "State", "every piece of state is on a volume or in a database; services stay restartable", ORANGE)
    sx = 80
    items = [
        ("PostgreSQL 16", ["users · profiles · ideas", "versions · verdicts", "used by: gateway"]),
        ("Redis 7", ["response cache · run state", "tool-layer cache", "used by: gateway, orchestrator, tool-layer"]),
        ("Qdrant 1.12", ["vector index", "used by: knowledge base"]),
        ("Persistent volumes", ["kb-data · agentops-traces", "orchestrator-state", "survive pod restarts"]),
    ]
    widths = [330, 400, 270, 370]
    for (t, ls), w in zip(items, widths, strict=True):
        s.box(sx, sy + 62, w, 106, t, ls, ORANGE)
        sx += w + 28
    return s.render()


# --------------------------------------------------------------------------------------------------
def cicd() -> str:
    s = Svg(1600, 700, "Ideon CI/CD pipeline")
    s.text(50, 40, "Ideon · CI/CD", 22, "#0f172a", 700)
    s.text(50, 62, "GitHub Actions gates every pull request · Jenkins delivers main to the cluster", 13, "#64748b")

    s.box(50, 200, 150, 90, "Developer", ["feature branch"], SLATE)
    s.arrow([(200, 245), (250, 245)], "PR", lx=225, ly=222)

    # GitHub Actions panel
    gx, gy, gw = 250, 100, 470
    s.panel(gx, gy, gw, 440, "GitHub Actions", "pr-checks.yml · every PR and push to main", INDIGO)
    jobs = [
        ("python-tests-and-gates", "ruff · mypy · pytest · retrieval + behaviour gates"),
        ("ui-component-tests", "vitest · tsc · vite build"),
        ("docker-and-trivy  x10", "build each image · fail on fixable CRITICAL"),
        ("eval-image", "regression gate inside the eval container"),
        ("k8s-manifest-validation", "kubeconform --strict over k8s/"),
    ]
    jy = gy + 68
    for t, sub in jobs:
        s.box(gx + 20, jy, gw - 40, 64, t, [sub], INDIGO)
        jy += 74

    # merge gate
    s.box(770, 255, 150, 80, "All green", ["merge to main"], GREEN)
    s.arrow([(gx + gw, 295), (770, 295)], lx=745, ly=272)
    s.arrow([(920, 295), (970, 295)])
    s.text(845, 358, "SCM poll every 5 min", 12, "#475569", 600, "middle")
    s.text(845, 376, "+ nightly run", 12, "#475569", 600, "middle")

    # Jenkins panel
    jx, jw = 970, 580
    s.panel(jx, gy, jw, 440, "Jenkins", "Jenkinsfile · runs in Docker · local registry", GREEN)
    stages = [
        ("1  Checkout", "tag = short commit SHA"),
        ("2  Build", "10 service images + eval image"),
        ("3  Push", "to the registry the cluster pulls from"),
        ("4  Deploy", "kubectl apply · set image · rollout status"),
        ("5  Smoke test", "Deployments Available · gateway /ready · services ok"),
        ("6  Full evaluation", "eval Job in cluster · nightly or on demand"),
    ]
    sy_ = gy + 62
    for i, (t, sub) in enumerate(stages):
        s.box(jx + 20, sy_, jw - 40, 52, t, [sub], GREEN)
        sy_ += 62

    # outcomes
    s.box(970, 575, 280, 92, "On failure", ["kubectl rollout undo", "for every service"], RED)
    s.box(1270, 575, 280, 92, "On success", ["cluster runs the commit SHA", "eval results archived"], GREEN)
    s.arrow([(1115, 540), (1115, 575)], "", color="#dc2626", dashed=True, width=2.4)
    s.arrow([(1410, 540), (1410, 575)], "", color="#059669", width=2.4)
    s.text(250, 575, "Gate: a red job blocks the merge.", 13, "#334155", 600)
    s.text(250, 597, "Trivy fails the build on any CRITICAL vulnerability that has a fix.", 12.5, "#64748b")
    s.text(250, 617, "Images are tagged by commit SHA, never by a floating tag.", 12.5, "#64748b")
    return s.render()


# --------------------------------------------------------------------------------------------------
def kubernetes() -> str:
    s = Svg(1600, 1000, "Ideon Kubernetes topology")
    s.text(50, 40, "Ideon · Kubernetes topology", 22, "#0f172a", 700)
    s.text(50, 62, "namespace idea-validator · 13 workloads, 14 pods on a single node", 13, "#64748b")

    # outside the frame
    s.box(800, 18, 150, 58, "Client", [], SLATE)
    s.box(1034, 18, 220, 58, "Ingress  ideon.local", [], SLATE)
    s.arrow([(950, 47), (1034, 47)])
    s.box(1350, 18, 200, 58, "Public internet", [], SLATE)

    fx, fy, fw, fh = 30, 100, 1540, 880
    s.panel(fx, fy, fw, fh, "Namespace idea-validator", "default-deny NetworkPolicy for ingress and egress", SLATE, dashed=True)

    # deployments
    s.panel(60, 160, 1480, 280, "Deployments", "RollingUpdate maxUnavailable 0 · readiness + liveness probes · non-root · seccomp · capabilities dropped", INDIGO)
    bw, bh = 224, 78
    xs = [80 + i * 238 for i in range(6)]
    row1 = [
        ("orchestrator", ["FastAPI :8001"], INDIGO, ""),
        ("kb", ["FastAPI :8003"], INDIGO, ""),
        ("agents", ["FastAPI :8004"], INDIGO, ""),
        ("gateway", ["FastAPI :8000"], INDIGO, "x2 · HPA 2-5"),
        ("ui", ["nginx :8080"], INDIGO, ""),
        ("tool-layer", ["FastAPI :8002", "only public egress"], ORANGE, ""),
    ]
    row2 = [
        ("scorer", ["FastAPI :8005"], INDIGO, ""),
        ("verdict", ["FastAPI :8006", "no LLM"], GREEN, ""),
        ("agentops", ["FastAPI :8007"], INDIGO, ""),
        ("scouts", ["FastAPI :8008"], INDIGO, ""),
        ("redis", ["cache + run state"], ORANGE, ""),
    ]
    for x, (t, ls, th, b) in zip(xs, row1, strict=True):
        s.box(x, 228, bw, bh, t, ls, th, b)
    for x, (t, ls, th, b) in zip(xs, row2, strict=False):
        s.box(x, 338, bw, bh, t, ls, th, b)

    s.arrow([(1144, 76), (1144, 228)])
    s.arrow([(1382, 228), (1382, 160), (1450, 160), (1450, 76)], "80 / 443 only", color="#ea580c", width=3, lx=1450, ly=128)

    # stateful
    s.panel(60, 470, 740, 250, "StatefulSets and volumes", "state lives on PersistentVolumeClaims, not in pods", ORANGE)
    st = [
        ("postgres-0", ["StatefulSet", "pg-data PVC 2Gi"]),
        ("qdrant-0", ["StatefulSet", "qdrant-data PVC 2Gi"]),
        ("kb-data", ["PVC 2Gi", "knowledge base"]),
        ("agentops-traces", ["PVC 1Gi", "run traces"]),
        ("orchestrator-state", ["PVC 1Gi", "durable run state"]),
    ]
    for i, (t, ls) in enumerate(st):
        x = 80 + (i % 3) * 235
        y = 530 + (i // 3) * 95
        s.box(x, y, 220, 80, t, ls, ORANGE)

    # jobs
    s.panel(830, 470, 710, 250, "CronJobs and Jobs", "concurrencyPolicy Forbid · bounded job history", GREEN)
    s.box(850, 530, 200, 80, "scout-hn", ["CronJob", "every 6 hours"], GREEN)
    s.box(1070, 530, 220, 80, "scout-github-yc", ["CronJob", "every 12 hours"], GREEN)
    s.box(1310, 530, 210, 80, "ideon-eval", ["Job", "nightly, from Jenkins"], GREEN)
    s.text(850, 665, "Scouts POST cards to the KB and notify AgentOps (drift report).", 12.5, "#047857")
    s.text(850, 685, "The eval Job runs scripts/eval_gate.py against the deployed config.", 12.5, "#047857")

    # config
    s.panel(60, 750, 740, 205, "Configuration", "no rebuild needed to change thresholds or budgets", BLUE)
    s.box(80, 805, 215, 120, "ideon-config", ["ConfigMap", "service URLs", "run budgets"], BLUE)
    s.box(310, 805, 215, 120, "verdict-config", ["ConfigMap", "T_GO · T_NO · FLOOR", "engine version"], BLUE)
    s.box(540, 805, 240, 120, "ideon-secrets", ["Secret", "generated at deploy time", "never committed"], BLUE)

    # network policy
    s.panel(830, 750, 710, 205, "NetworkPolicy", "verified by scripts/k8s_netpolicy_test.sh: 10 of 10 checks", RED)
    rules = [
        "default-deny ingress + egress for the whole namespace",
        "DNS allowed; services talk to each other inside the namespace",
        "UI may reach the gateway only (port 8000)",
        "only the tool layer reaches public IPs, on 80/443",
        "scorer + agents may call the hosted LLM on 443",
    ]
    for i, r in enumerate(rules):
        s.text(855, 822 + i * 25, "•  " + r, 13, "#7f1d1d")
    return s.render()


# --------------------------------------------------------------------------------------------------
def sequence() -> str:
    s = Svg(1600, 930, "Validate request lifecycle")
    s.text(50, 40, "Ideon · what happens when you press Validate", 22, "#0f172a", 700)
    s.text(50, 62, "the browser never waits on one long request: it gets a run_id and follows a Server-Sent Events stream", 13, "#64748b")
    cols = {"S": 150, "G": 430, "O": 710, "K": 990, "A": 1250, "V": 1470}
    names = {
        "S": ("Student", "browser"), "G": ("Gateway", "auth · cache · SSE"), "O": ("Orchestrator", "run state machine"),
        "K": ("Knowledge base", "hybrid retrieval"), "A": ("Agents + Scorer", "six scorers · critic"),
        "V": ("Verdict engine", "no LLM"),
    }
    top, bottom = 90, 905
    # background regions first
    s.parts.append('<rect x="60" y="296" width="1480" height="64" rx="10" fill="#ecfdf5" fill-opacity="0.7" stroke="#10b981" stroke-dasharray="6 4"/>')
    s.text(76, 316, "CACHE HIT", 12, "#047857", 700)
    s.parts.append('<rect x="60" y="372" width="1480" height="414" rx="10" fill="#eef2ff" fill-opacity="0.6" stroke="#6366f1" stroke-dasharray="6 4"/>')
    s.text(76, 392, "CACHE MISS: run the workflow", 12, "#4338ca", 700)
    s.parts.append('<rect x="60" y="796" width="1480" height="104" rx="10" fill="#fffbeb" fill-opacity="0.8" stroke="#f59e0b" stroke-dasharray="6 4"/>')
    s.text(76, 814, "OPTIONAL: budget cap or clarifying question pauses the run", 12, "#b45309", 700)
    for k, x in cols.items():
        s.parts.append(f'<line x1="{x}" y1="{top + 58}" x2="{x}" y2="{bottom}" stroke="#cbd5e1" stroke-width="2" stroke-dasharray="5 5"/>')
        t, sub = names[k]
        s.box(x - 105, top, 210, 58, t, [sub], GREEN if k == "V" else INDIGO if k != "S" else SLATE)

    msgs = [
        ("S", "G", "POST /validate (JWT)", False, 205),
        ("G", "G", "cache lookup (idea + profile + versions)", False, 252),
        ("G", "S", "completed verdict", True, 338),
        ("G", "O", "start run", False, 424),
        ("G", "S", "run_id, then SSE stream", True, 470),
        ("O", "K", "retrieve evidence (hybrid)", False, 516),
        ("K", "O", "ranked evidence cards", True, 556),
        ("O", "A", "estimate hours, risk; score six dimensions", False, 596),
        ("A", "O", "scores, each citing evidence ids; critic verified", True, 636),
        ("O", "V", "scores + evidence counts + profile", False, 676),
        ("V", "O", "verdict + sensitivity + what would change it", True, 716),
        ("O", "G", "result + trace to AgentOps", True, 752),
        ("G", "S", "stream events, then done", True, 776),
        ("O", "G", "waiting_approval or question", True, 836),
        ("S", "G", "approve or answer", False, 876),
    ]
    for i, (a, b, label, ret, y) in enumerate(msgs, start=1):
        x1, x2 = cols[a], cols[b]
        dash = ' stroke-dasharray="7 5"' if ret else ""
        if a == b:
            pts = f"M {x1} {y - 12} L {x1 + 70} {y - 12} L {x1 + 70} {y + 10} L {x1 + 6} {y + 10}"
            s.parts.append(f'<path d="{pts}" fill="none" stroke="#475569" stroke-width="2"{dash} marker-end="url(#ah)"/>')
            s.text(x1 + 82, y + 3, label, 13, "#334155")
            cx, cy = x1 - 16, y - 12
        else:
            off = 6 if x2 > x1 else -6
            s.parts.append(f'<line x1="{x1}" y1="{y}" x2="{x2 - off}" y2="{y}" stroke="#475569" stroke-width="2"{dash} marker-end="url(#ah)"/>')
            s.text((x1 + x2) / 2, y - 8, label, 13, "#334155", 500, "middle")
            cx, cy = x1 + (16 if x2 > x1 else -16), y
        s.parts.append(f'<circle cx="{cx}" cy="{cy}" r="10" fill="#1e293b"/><text x="{cx}" y="{cy + 4}" text-anchor="middle" font-size="11" font-weight="700" fill="#fff">{i}</text>')
    return s.render()


# --------------------------------------------------------------------------------------------------
def verdict() -> str:
    s = Svg(1400, 960, "Verdict engine decision flow")
    s.text(50, 40, "Ideon · verdict engine (M11): rules, not a model", 22, "#0f172a", 700)
    s.text(50, 62, "same input, same verdict · thresholds and gate limits come from the verdict-config ConfigMap", 13, "#64748b")

    s.box(250, 96, 380, 96, "Six dimension scores 0 to 5", ["demand · competition · differentiation", "feasibility · risk · learning", "each cites evidence ids"], INDIGO)
    s.box(770, 96, 380, 96, "Student profile", ["available hours · team · compute", "goal sets the dimension weights"], SLATE)
    s.arrow([(440, 192), (440, 232)])
    s.arrow([(960, 192), (960, 232)])

    s.panel(120, 232, 1160, 150, "Four hard gates, checked first", "a failed gate decides the verdict immediately", AMBER)
    gates = [("Evidence", "3+ sources on 2+ platforms"), ("Feasibility", "estimate within available hours"),
             ("Risk", "no legal or safety blocker"), ("Duplicate", "not a near-copy (differentiation >= 3)")]
    for i, (t, sub) in enumerate(gates):
        s.box(145 + i * 285, 288, 265, 70, t, [sub], AMBER)

    s.box(120, 450, 330, 76, "INSUFFICIENT_EVIDENCE", ["evidence gate failed", "next steps are suggested"], SLATE)
    s.box(480, 450, 250, 76, "NO-GO", ["feasibility, risk or", "duplicate gate failed"], RED)
    s.arrow([(260, 382), (260, 450)], "evidence fails", lx=260, ly=416)
    s.arrow([(605, 382), (605, 450)], "other gate fails", lx=605, ly=416, color="#dc2626")

    s.box(850, 450, 430, 76, "Weighted score 0 to 100", ["weights from the student's goal", "e.g. feasibility 25% · learning 20%"], INDIGO)
    s.arrow([(1065, 382), (1065, 450)], "all four pass", lx=1065, ly=416, color="#059669")

    s.box(850, 580, 430, 76, "Thresholds", ["T_go 70 · T_no 50", "floor 1.5 on the first five dimensions"], INDIGO)
    s.arrow([(1065, 526), (1065, 580)])

    s.box(640, 730, 200, 80, "GO", ["70 or more and", "no dimension under floor"], GREEN)
    s.box(880, 730, 200, 80, "PIVOT", ["50 to 70"], AMBER)
    s.box(1120, 730, 200, 80, "NO-GO", ["below 50"], RED)
    s.arrow([(1065, 656), (1065, 690), (740, 690), (740, 730)], color="#059669")
    s.arrow([(1065, 690), (980, 690), (980, 730)], color="#475569")
    s.arrow([(1065, 690), (1220, 690), (1220, 730)], color="#dc2626")

    s.box(300, 860, 1020, 76, "Sensitivity check: 14 perturbations", ["each weight +/-20% and the least-confident score +/-1 · any label flip = BORDERLINE, none = STABLE", "output also lists what would change the verdict and stamps engine, rubric, weight and prompt versions"], BLUE)
    for x in (740, 980, 1220):
        s.arrow([(x, 810), (x, 860)], width=1.8)
    return s.render()


def main() -> None:
    for name, fn in (
        ("01-system-architecture", architecture),
        ("02-validate-sequence", sequence),
        ("03-verdict-engine", verdict),
        ("04-cicd-pipeline", cicd),
        ("05-kubernetes-topology", kubernetes),
    ):
        (OUT / f"{name}.svg").write_text(fn(), encoding="utf-8")
        print("wrote", OUT / f"{name}.svg")


if __name__ == "__main__":
    main()
