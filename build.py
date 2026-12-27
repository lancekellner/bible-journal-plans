"""Turns the files in plans/ into the web pages, QR codes and list the app reads."""
import csv, html, io, json, re, shutil, sys, unicodedata
from pathlib import Path
from urllib.parse import quote
import segno

SCHEME = "lkbiblejournal"
HEADER = ["Plan", "Week", " Start Date", " Day", " NT Reading", "Comments", "MV"]
ALIASES = {
    "plan": 0, "week": 1, "start date": 2, "date": 2, "day": 3,
    "nt reading": 4, "reading": 4, "comments": 5, "comment": 5,
    "mv": 6, "memory verse": 6,
}
OWN = "Bible Journal"  # the app's own plans: listed first, names never changed
BUILT_IN = {"full bible", "new testament", "redemption story"}


def stop(message):
    print(f"::error::{message}")
    sys.exit(1)


def read_text(path):
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    stop(f"{path.name}: save this file as plain CSV or text and upload it again.")


def clean(cell):
    # The app reads one line per row and drops double quotes inside a cell.
    return " ".join(cell.replace('"', "'").split())


def slug(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def read_rows(path):
    raw = [r for r in csv.reader(io.StringIO(read_text(path))) if any(c.strip() for c in r)]
    if not raw:
        stop(f"{path.name}: the file is empty.")
    columns = list(range(7))
    if raw[0][0].strip().lower() == "plan":
        columns = [ALIASES.get(c.strip().lower()) for c in raw[0]]
        missing = [n for i, n in enumerate(["Plan", "Week", "Start Date", "Day", "Reading"])
                   if i in (0, 1, 3, 4) and i not in columns]
        if missing:
            stop(f"{path.name}: missing column(s): {', '.join(missing)}.")
        raw = raw[1:]
    rows = []
    for source in raw:
        row = [""] * 7
        for column, cell in zip(columns, source):
            if column is not None:
                row[column] = clean(cell)
        if row[0].lower() == "plan":
            continue  # a repeated header row
        if not row[0] or not all(re.fullmatch(r"[1-9][0-9]*", row[i]) for i in (1, 3)):
            stop(f"{path.name}: this row needs a plan name, week number and day number: {','.join(source)}")
        rows.append(row)
    if not rows:
        stop(f"{path.name}: there are no readings in this file.")
    return rows


def load_plans():
    plans = []
    for path in sorted(Path("plans").iterdir()):
        if path.suffix.lower() not in (".csv", ".txt"):
            continue
        church, dash, _ = path.stem.partition(" - ")
        church = church.strip()
        if not dash or not church:
            stop(f'{path.name}: rename it like "Grace Church - Acts.csv".')
        by_name = {}
        for row in read_rows(path):
            by_name.setdefault(row[0], []).append(row)
        for name, rows in by_name.items():
            # A plan with no separate church name uses its own name for both.
            plan_id = slug(name if church == name else f"{church} {name}")
            if not plan_id:
                stop(f"{path.name}: the church or plan name needs some letters A-Z or numbers.")
            if any(p["id"] == plan_id for p in plans):
                stop(f'{path.name}: {church} already has a plan called "{name}".')
            plans.append({"id": plan_id, "name": name, "church": church, "rows": rows})
    # The app keeps plans apart by name, so a name that is already taken gets
    # the church added. Otherwise two schedules would be mixed together.
    names = [p["name"].lower() for p in plans]
    for p, lowered in zip(plans, names):
        if p["church"] == OWN:
            continue
        if lowered in BUILT_IN or names.count(lowered) > 1:
            p["name"] = f'{p["name"]} ({p["church"]})'
            for row in p["rows"]:
                row[0] = p["name"]
    return plans


STYLE = """
:root{color-scheme:light dark;--bg:#fbfaf7;--fg:#22252b;--dim:#5f646e;--line:#dcd9d1;--btn:#1f5fbf}
@media(prefers-color-scheme:dark){:root{--bg:#15171b;--fg:#eceae5;--dim:#a5a9b2;--line:#33363d;--btn:#2f6fd0}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:17px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:30rem;margin:0 auto;padding:3rem 1.25rem}
h1{font:700 2rem/1.2 ui-serif,Georgia,serif;margin:0 0 .25rem;overflow-wrap:anywhere}
p{margin:.25rem 0 1rem}.dim{color:var(--dim)}
.btn{display:block;text-align:center;padding:.9rem 1rem;margin:.75rem 0;border-radius:12px;
font-weight:600;text-decoration:none;background:var(--btn);color:#fff}
.btn.two{background:none;color:inherit;border:1px solid var(--line)}
ul{list-style:none;padding:0}li{border-top:1px solid var(--line);padding:.8rem 0}a{color:inherit}
"""


def page(title, body, head=""):
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{html.escape(title)}</title>{head}<style>{STYLE}</style></head>"
            f"<body><main>{body}</main></body></html>")


def main():
    base = sys.argv[1].replace("http://", "https://").rstrip("/")
    store = Path("app_store_link.txt").read_text().strip()
    match = re.fullmatch(r"https://apps\.apple\.com/\S*id([0-9]+)\S*", store)
    if not match:
        # Pages still work without the link; they just can't offer the app.
        print("::warning::Paste your App Store link into app_store_link.txt to add the Get the app button.")
    get_app = (f'<a class="btn two" href="{html.escape(store)}">Get the app</a>'
               "<p>New to the app? Get it first, then come back to this page and tap Open in Bible Journal.</p>"
               ) if match else ""
    plans = load_plans()
    site = Path("site")
    shutil.rmtree(site, ignore_errors=True)
    site.mkdir()
    listing = []
    esc = html.escape
    for p in plans:
        folder = site / "p" / p["id"]
        folder.mkdir(parents=True)
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(p["rows"])
        (folder / "plan.csv").write_text(out.getvalue(), encoding="utf-8")
        weeks = len({r[1] for r in p["rows"]})
        first = min(p["rows"], key=lambda r: (int(r[1]), int(r[3])))
        listing.append({"id": p["id"], "name": p["name"], "church": p["church"],
                        "weeks": weeks, "starts": first[2], "file": f'p/{p["id"]}/plan.csv'})
        segno.make(f'{base}/p/{p["id"]}/', error="m").save(str(folder / "qr.png"), scale=24, border=4)
        link = f'{SCHEME}://plan?id={quote(p["id"])}'
        detail = f'{weeks} week{"" if weeks == 1 else "s"}' + (f", starts {first[2]}" if first[2] else "")
        church_line = "" if p["church"] == p["name"] else f'{esc(p["church"])}<br>'
        body = (f'<h1>{esc(p["name"])}</h1><p class="dim">{church_line}{esc(detail)}</p>'
                f'<a class="btn" href="{esc(link)}">Open in Bible Journal</a>'
                f"{get_app}"
                f'<p class="dim">Bible Journal is for iPhone, iPad and Mac.</p>'
                f'<p class="dim"><a href="qr.png">QR code for this plan</a></p>')
        head = f'<meta name="apple-itunes-app" content="app-id={match[1]}, app-argument={esc(link)}">' if match else ""
        (folder / "index.html").write_text(page(f'{p["name"]}, {p["church"]}', body, head), encoding="utf-8")
    listing.sort(key=lambda p: (p["church"] != OWN, p["church"].lower(), p["name"].lower()))
    (site / "plans.json").write_text(json.dumps({"plans": listing}, ensure_ascii=False, indent=1), encoding="utf-8")
    items = "".join(f'<li><a href="p/{p["id"]}/">{esc(p["name"])}</a><br><span class="dim">{esc(p["church"])}</span></li>'
                    for p in listing) or "<li>No plans yet.</li>"
    (site / "index.html").write_text(page("Bible Journal shared plans",
        f"<h1>Shared reading plans</h1><p class='dim'>For the Bible Journal app</p><ul>{items}</ul>"), encoding="utf-8")
    print(f"Published {len(listing)} plan(s).")


main()
