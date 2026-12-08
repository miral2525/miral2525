"""
Builds dark_mode.svg and light_mode.svg: an ASCII portrait made from your GitHub
avatar on the left, and a neofetch-style terminal panel of live GitHub stats on
the right. Runs from the GitHub Action in .github/workflows/update-card.yml.

Env:
  GH_TOKEN   token used for the GitHub GraphQL API (GITHUB_TOKEN works for
             public data; a personal token adds private-contribution counts)
  GH_USER    GitHub username (defaults to the repo owner)
"""
import datetime as dt
import io
import json
import os
import sys
import urllib.request
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER = os.environ.get("GH_USER") or "miral2525"
TOKEN = os.environ.get("GH_TOKEN", "")

# ---------------------------------------------------------------- data ---

def gql(query, variables):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {TOKEN}", "User-Agent": USER},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.load(r)
    if "errors" in out:
        raise RuntimeError(out["errors"])
    return out["data"]


MAIN_Q = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    createdAt
    avatarUrl(size: 400)
    followers { totalCount }
    pullRequests { totalCount }
    issues { totalCount }
    repositoriesContributedTo(contributionTypes: [COMMIT, PULL_REQUEST, ISSUE, PULL_REQUEST_REVIEW]) { totalCount }
    repositories(ownerAffiliations: OWNER, first: 100, after: $cursor) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        name isFork isPrivate stargazerCount forkCount description url homepageUrl pushedAt
        primaryLanguage { name }
        repositoryTopics(first: 10) { nodes { topic { name } } }
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name } }
        }
      }
    }
    contributionsCollection {
      totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks { contributionDays { contributionCount } }
      }
    }
  }
}"""

YEAR_Q = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions restrictedContributionsCount
    }
  }
}"""


def fetch_stats():
    repos, cursor, first = [], None, None
    while True:
        d = gql(MAIN_Q, {"login": USER, "cursor": cursor})["user"]
        first = first or d
        repos += d["repositories"]["nodes"]
        pi = d["repositories"]["pageInfo"]
        if not pi["hasNextPage"]:
            break
        cursor = pi["endCursor"]
    u = first
    created = dt.datetime.fromisoformat(u["createdAt"].replace("Z", "+00:00"))

    # all-time commits, one year window at a time
    commits = 0
    start = created
    now = dt.datetime.now(dt.timezone.utc)
    while start < now:
        end = min(start + dt.timedelta(days=365), now)
        c = gql(YEAR_Q, {"login": USER, "from": start.isoformat(), "to": end.isoformat()})
        commits += c["user"]["contributionsCollection"]["totalCommitContributions"]
        start = end

    own = [r for r in repos if not r["isFork"]]
    lang = {}
    for r in own:
        for e in r["languages"]["edges"]:
            lang[e["node"]["name"]] = lang.get(e["node"]["name"], 0) + e["size"]
    total = sum(lang.values()) or 1
    top_lang = sorted(lang.items(), key=lambda kv: -kv[1])[:2]
    top_repo = max(own or repos, key=lambda r: r["stargazerCount"], default=None)
    cc = u["contributionsCollection"]
    weeks = [sum(d["contributionCount"] for d in w["contributionDays"])
             for w in cc["contributionCalendar"]["weeks"]]

    return {
        "created": created,
        "avatar": u["avatarUrl"],
        "repos": u["repositories"]["totalCount"],
        "stars": sum(r["stargazerCount"] for r in own),
        "forks": sum(r["forkCount"] for r in own),
        "followers": u["followers"]["totalCount"],
        "commits": commits,
        "contributed": u["repositoriesContributedTo"]["totalCount"],
        "prs": u["pullRequests"]["totalCount"],
        "issues": u["issues"]["totalCount"],
        "languages": ", ".join(f"{n} {round(100 * s / total)}%" for n, s in top_lang) or "—",
        "top_repo": f"{top_repo['name']} ({top_repo['stargazerCount']} ★)" if top_repo else "—",
        "year_contrib": cc["contributionCalendar"]["totalContributions"],
        "reviews": cc["totalPullRequestReviewContributions"],
        "private": cc["restrictedContributionsCount"],
        "weeks": weeks,
        "repo_nodes": own,
    }

# ------------------------------------------------------------ ascii art ---

RAMP = " .'`^\",:;Il!i><~+_-?][}{1)(|\\/tfjrxnuvczXYUJCLQ0OZmwqpdbkhao*#MW&8%B@$"
ART_FONT = 5                      # px; glyph is ~0.55 x 1.2 of this
ART_COLS, ART_ROWS = 140, 94


def load_portrait(url):
    """Grayscale grid (0..1) + subject mask, from portrait.png in the repo
    (transparent background = empty space) or else the GitHub avatar."""
    from PIL import Image, ImageOps, ImageEnhance, ImageFilter
    local = os.path.join(ROOT, "portrait.png")
    if os.path.exists(local):
        img = Image.open(local).convert("RGBA")
    else:
        with urllib.request.urlopen(url, timeout=60) as r:
            img = Image.open(io.BytesIO(r.read())).convert("RGBA")
    masked = img.getchannel("A").getextrema()[0] < 128
    if masked:  # tight crop around the person
        l, t, r, b = img.getchannel("A").getbbox()
        # zoom on the face: 72% of the person's width, centred, from the top
        w = (r - l) * 0.72
        cx = (l + r) / 2
        h = w / (0.6 * ART_COLS) * (1.2 * ART_ROWS)
        img = img.crop((int(cx - w / 2), max(0, int(t - h * 0.03)), int(cx + w / 2), int(t + h)))
    size = (int(ART_COLS * ART_FONT * 0.6), int(ART_ROWS * ART_FONT * 1.2))
    # fill the art area, keeping the top (the face) and trimming the sides/bottom
    img = ImageOps.fit(img, size, method=Image.LANCZOS, centering=(0.5, 0.0))
    alpha = img.getchannel("A")
    flat = Image.new("RGB", img.size, (128, 128, 128))
    flat.paste(img, mask=alpha)
    gray = flat.convert("L")
    try:  # local contrast so eyes, glasses and smile stand out
        import cv2, numpy as np
        arr = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(6, 6)).apply(np.array(gray))
        gray = Image.fromarray(arr)
    except ImportError:
        gray = ImageOps.equalize(gray, mask=alpha.point(lambda v: 255 if v > 128 else 0))
    gray = gray.filter(ImageFilter.UnsharpMask(radius=3, percent=200, threshold=2))
    gray = gray.resize((ART_COLS, ART_ROWS), Image.LANCZOS)
    alpha = alpha.resize((ART_COLS, ART_ROWS), Image.LANCZOS)
    g, m = gray.load(), alpha.load()
    return [[(g[x, y] / 255 if (m[x, y] > 110 or not masked) else None) for x in range(ART_COLS)]
            for y in range(ART_ROWS)]


ART_RAMP = " .,:;-~=+*cxoe#%&$@"


SHADES = 8


def ascii_lines(grid, theme):
    """Rows of (glyph-run, shade) pairs. Dense, bright glyphs = light areas on
    dark mode; dense, dark glyphs = dark areas on light mode."""
    out = []
    n = len(ART_RAMP) - 1
    for row in grid:
        runs, cur, cur_shade = [], "", None
        for v in row + [None]:
            if v is None:
                ch, shade = " ", None
            else:
                ink = v if theme == "dark" else 1 - v
                ink = ink ** 1.15
                ch = ART_RAMP[max(1, min(n, round(ink * n)))]
                shade = min(SHADES - 1, int(ink * SHADES))
            if shade != cur_shade and cur:
                runs.append((cur, cur_shade))
                cur = ""
            cur, cur_shade = cur + ch, shade
        if cur.strip():
            runs.append((cur, cur_shade))
        while runs and runs[-1][1] is None:
            runs.pop()
        out.append(runs)
    return out


def mix(c1, c2, f):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * f):02x}" for x, y in zip(a, b))


# ------------------------------------------------------------------ svg ---

THEMES = {
    "dark": dict(bg="#0d1117", border="#30363d", art="#c9d1d9", rule="#3d444d",
                 title="#58a6ff", key="#ffa657", dots="#484f58", text="#c9d1d9",
                 num="#79c0ff", spark="#39d353", ink_lo="#2d333b", ink_hi="#f0f6fc"),
    "light": dict(bg="#ffffff", border="#d0d7de", art="#24292f", rule="#d0d7de",
                  title="#0969da", key="#953800", dots="#afb8c1", text="#24292f",
                  num="#0550ae", spark="#1a7f37", ink_lo="#d0d7de", ink_hi="#0d1117"),
}
FONT = "'Consolas', 'Menlo', 'DejaVu Sans Mono', monospace"
WIDTH = 58      # characters per stats line
HALF = 27       # characters per half of a two-column line


def uptime(since):
    now = dt.datetime.now(dt.timezone.utc)
    y, m, d = now.year - since.year, now.month - since.month, now.day - since.day
    if d < 0:
        m -= 1
        prev = (now.replace(day=1) - dt.timedelta(days=1)).day
        d += prev
    if m < 0:
        y -= 1
        m += 12
    pl = lambda n, w: f"{n} {w}{'' if n == 1 else 's'}"
    return f"{pl(y, 'year')}, {pl(m, 'month')}, {pl(d, 'day')}"


def sparkline(weeks, width=WIDTH):
    weeks = weeks[-width:]
    peak = max(weeks) or 1
    bars = "▂▃▄▅▆▇█"
    return "".join(" " if w == 0 else bars[min(len(bars) - 1, int(w / peak * (len(bars) - 1)))] for w in weeks)


def build_svg(s, art, theme):
    t = THEMES[theme]
    span = lambda txt, c: f'<tspan fill="{t[c]}">{escape(txt)}</tspan>'
    lines = []

    def header(label):
        lines.append(span("─", "rule") + span(f" {label} ", "title") + span("─" * (WIDTH - len(label) - 3), "rule"))

    def field(k, v, color="text", width=WIDTH):
        k = f". {k}: "
        dots = max(2, width - len(k) - len(str(v)) - 1)
        return span(k, "key") + span("." * dots, "dots") + span(f" {v}", color)

    def pair(k1, v1, k2, v2):
        lines.append(field(k1, v1, "num", HALF) + span(" | ", "rule") + field(k2, v2, "num", HALF))

    def blank():
        lines.append("")

    header(f"{USER}@github")
    lines.append(field("Uptime", uptime(s["created"])))
    lines.append(field("Languages", s["languages"]))
    blank()
    header("Contact")
    lines.append(field("GitHub", f"github.com/{USER}"))
    blank()
    header("GitHub Stats")
    pair("Repos", s["repos"], "Stars", s["stars"])
    pair("Forks", s["forks"], "Followers", s["followers"])
    pair("Commits", s["commits"], "Contributed", s["contributed"])
    pair("PRs", s["prs"], "Issues", s["issues"])
    lines.append(field("Top repo", s["top_repo"]))
    blank()
    header("Last 12 Months")
    pair("Contributions", s["year_contrib"], "Reviews", s["reviews"])
    lines.append(field("Private", s["private"], "num"))
    lines.append(span(sparkline(s["weeks"]), "spark"))

    art_lh, art_top = ART_FONT * 1.2, 24
    height = max(art_top + len(art) * art_lh + 16, 593.6)
    stats_top = (height - len(lines) * 20) / 2 + 10

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1115" height="{height:.1f}" '
           f'viewBox="0 0 1115 {height:.1f}" role="img" aria-label="GitHub profile card for {USER}">',
           f'  <rect x="0.5" y="0.5" width="1114" height="{height - 1:.1f}" rx="8" fill="{t["bg"]}" stroke="{t["border"]}"/>']
    shade_color = [mix(t["ink_lo"], t["ink_hi"], (k + 1) / SHADES) for k in range(SHADES)]
    cw = ART_FONT * 0.6  # every run gets an exact x and width, so any font lines up
    for i, runs in enumerate(art):
        col, parts = 0, []
        for txt, sh in runs:
            if sh is not None:
                parts.append(f'<tspan x="{28 + col * cw:.1f}" textLength="{len(txt) * cw:.1f}" '
                             f'lengthAdjust="spacingAndGlyphs" fill="{shade_color[sh]}">{escape(txt)}</tspan>')
            col += len(txt)
        if parts:
            out.append(f'  <text y="{art_top + i * art_lh:.1f}" font-family="{FONT}" '
                       f'font-size="{ART_FONT}">{"".join(parts)}</text>')
    for i, row in enumerate(lines):
        if row:
            out.append(f'  <text x="530.4" y="{stats_top + i * 20:.1f}" font-family="{FONT}" '
                       f'xml:space="preserve" font-size="16">{row}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


# ------------------------------------------------------ featured repos ---

AI_WORDS = {"ai", "ml", "llm", "gpt", "openai", "gemini", "claude", "rag", "langchain", "agent",
            "chatbot", "bot", "nlp", "vision", "model", "predict", "detection", "classifier",
            "neural", "deep", "learning", "embedding", "vector", "genai", "transformer"}
BACKEND_WORDS = {"api", "backend", "server", "spring", "springboot", "dotnet", ".net", "asp",
                 "express", "node", "fastapi", "flask", "django", "rest", "microservice",
                 "database", "sql", "auth", "jwt", "crud", "service", "grpc", "graphql"}
LANG_BONUS = {"Python": 2, "Jupyter Notebook": 2, "Java": 2, "C#": 2, "Go": 2, "Kotlin": 1,
              "TypeScript": 1, "JavaScript": 1}


def score(r):
    words = " ".join([r["name"], r.get("description") or ""] +
                     [t["topic"]["name"] for t in r["repositoryTopics"]["nodes"]]).lower()
    toks = set(words.replace("-", " ").replace("_", " ").replace("/", " ").split())
    s = 3 * len(toks & AI_WORDS) + 2 * len(toks & BACKEND_WORDS)
    s += LANG_BONUS.get((r.get("primaryLanguage") or {}).get("name"), 0)
    s += 2 * r["stargazerCount"] + (1 if r.get("description") else 0)
    return (s, r["pushedAt"])


def pinned_names():
    """Repos listed in featured.txt (one per line) always come first, in order.
    A line can be the exact repo name or a word that appears in its name."""
    path = os.path.join(ROOT, "featured.txt")
    if not os.path.exists(path):
        return []
    return [l.strip() for l in open(path, encoding="utf-8") if l.strip() and not l.startswith("#")]


def featured_table(repos, n=6):
    public = [r for r in repos if not r["isPrivate"] and r["name"].lower() != USER.lower()]
    print("Public repos:", ", ".join(sorted(r["name"] for r in public)))
    picks = []
    for want in pinned_names():
        w = want.lower()
        hit = next((r for r in public if r["name"].lower() == w), None) or \
              next((r for r in public if w in r["name"].lower().replace("_", "-")), None)
        if hit and hit not in picks:
            picks.append(hit)
        elif not hit:
            print(f"featured.txt: no public repo matches '{want}'")
    rest = sorted([r for r in public if r not in picks], key=score, reverse=True)
    picks = (picks + rest)[:max(n, len(picks))]
    if not picks:
        return "_Projects will appear here as soon as there are public repositories._"
    rows = ["| Project | Stack | What it does | Links |", "| :--- | :--- | :--- | :--- |"]
    for r in picks:
        lang = (r.get("primaryLanguage") or {}).get("name")
        topics = [t["topic"]["name"] for t in r["repositoryTopics"]["nodes"]][:3]
        stack = " · ".join(f"`{x}`" for x in ([lang] if lang else []) + topics) or "—"
        desc = (r.get("description") or "—").replace("|", "\\|")
        links = f"[Source]({r['url']})"
        if r.get("homepageUrl"):
            links = f"[Live]({r['homepageUrl']}) · " + links
        rows.append(f"| **{r['name']}** | {stack} | {desc} | {links} |")
    return "\n".join(rows)


def update_readme(repos):
    path = os.path.join(ROOT, "README.md")
    text = open(path, encoding="utf-8").read()
    start, end = "<!-- PROJECTS:START -->", "<!-- PROJECTS:END -->"
    if start not in text or end not in text:
        return
    head, rest = text.split(start, 1)
    _, tail = rest.split(end, 1)
    new = f"{head}{start}\n{featured_table(repos)}\n{end}{tail}"
    if new != text:
        open(path, "w", encoding="utf-8").write(new)


def main():
    if not TOKEN:
        sys.exit("GH_TOKEN is not set")
    stats = fetch_stats()
    grid = load_portrait(stats["avatar"])
    for theme in THEMES:
        with open(os.path.join(ROOT, f"{theme}_mode.svg"), "w", encoding="utf-8") as f:
            f.write(build_svg(stats, ascii_lines(grid, theme), theme))
    update_readme(stats["repo_nodes"])
    print("Updated cards for", USER)


if __name__ == "__main__":
    main()
