"""A made-up company to test against: Juniper Ridge Freight.

About 110 people in nested groups, a folder tree with the permission patterns real drives have
(inherited folder access, documents that break inheritance, link-only sharing, guests), 2,000
documents, and 90 days of changes: hires, departures, team moves, shares and unshares, documents
restricted, moved, link-shared, created and deleted.

Every document holds one fact that no other document holds: a seven-digit figure, and a two-word
codename. If either shows up in an answer for someone who may not read the document, it leaked.
Each document also has one question that only it answers.

Everything is generated from a seed, so a run can be repeated exactly. No real people or companies.
"""

from __future__ import annotations

import random

from .world import DOMAIN, Doc, Folder, Group, Person, World

FIRST = ["Ada", "Bram", "Cleo", "Dev", "Esme", "Femi", "Gus", "Hana", "Ines", "Jory", "Kai", "Lena", "Milo", "Nora",
         "Omar", "Pia", "Quin", "Rosa", "Sami", "Tess", "Uma", "Vik", "Wren", "Xavi", "Yara", "Zed", "Alba", "Beto",
         "Cyra", "Dario", "Elin", "Faye", "Goran", "Hugo", "Isla", "Jonas", "Kira", "Luca", "Maya", "Nils"]
LAST = ["Abara", "Bexley", "Corvin", "Dalca", "Ekholm", "Farrow", "Gilan", "Haskel", "Ilves", "Jarnow", "Kessel",
        "Lorne", "Marek", "Novak", "Orsini", "Pell", "Quarry", "Rask", "Solano", "Tamsin", "Ulvo", "Varga", "Wexler",
        "Yarrow", "Zelen", "Ashby", "Brandt", "Castell", "Dunmore", "Elgar"]
ADJECTIVES = ["Amber", "Brisk", "Cobalt", "Dusky", "Ember", "Frosted", "Gilded", "Hollow", "Ivory", "Jade", "Keen",
              "Lunar", "Molten", "Nimble", "Onyx", "Pale", "Quiet", "Russet", "Silver", "Tidal", "Umber", "Vivid",
              "Woven", "Xenial", "Young", "Zealous", "Ashen", "Bright", "Crimson", "Distant", "Eager", "Fallow",
              "Granite", "Hidden", "Iron", "Jolly", "Kindled", "Lucid", "Misty", "Noble"]
ANIMALS = ["Kestrel", "Heron", "Lynx", "Otter", "Marten", "Falcon", "Badger", "Shrew", "Ibis", "Jackal", "Koala",
           "Lemur", "Magpie", "Newt", "Ocelot", "Puffin", "Quail", "Raven", "Stoat", "Tapir", "Urchin", "Vole",
           "Walrus", "Yak", "Zebu", "Avocet", "Bison", "Crane", "Dingo", "Egret", "Ferret", "Gecko", "Hare",
           "Impala", "Jay", "Kudu", "Loon", "Mole", "Narwhal", "Oriole", "Petrel", "Robin", "Swift", "Tern",
           "Viper", "Weasel", "Finch", "Gannet", "Hawk", "Kite", "Lark", "Moth", "Owl", "Plover", "Rook", "Shrike"]
SYLLABLES = ["Nor", "Bel", "Cas", "Dun", "Elm", "Fair", "Glen", "Hal", "Ivy", "Kes", "Lan", "Mar", "Ost", "Pem",
             "Quen", "Ros", "Sel", "Tor", "Ul", "Ven"]
SUFFIXES = ["wick", "ford", "haven", "mere", "ton", "brook", "field", "stead", "worth", "crest"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]

# (document type, the figure it holds, the folder it lives in)
TYPES = [
    ("pricing plan", "discount floor", "sales"),
    ("budget", "approved budget", "budgets"),
    ("forecast", "projected revenue", "forecasts"),
    ("contract summary", "termination fee", "contracts"),
    ("incident review", "estimated loss", "incidents"),
]
REGIONS = ["north", "south", "east", "west"]
DAY = 86400.0


def _people(rng: random.Random, world: World, count: int, kind: str = "employee") -> list[str]:
    ids = []
    taken = {p.name for p in world.people.values()}
    while len(ids) < count:
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        if name in taken:
            continue
        taken.add(name)
        pid = f"{'G' if kind == 'guest' else 'P'}{len(world.people) + 1:03d}"
        world.people[pid] = Person(pid, name, kind)
        ids.append(pid)
    return ids


def _group(world: World, gid: str, name: str, users: list[str] = (), groups: list[str] = ()) -> None:
    world.groups[gid] = Group(gid, name, {f"user:{u}" for u in users} | {f"group:{g}" for g in groups})


def build_company(seed: int = 2026, docs: int = 2000, days: int = 90) -> tuple[World, list[dict]]:
    """The company on day 0, and the changes over `days` days, in time order."""
    if not 50 <= docs <= 2000:
        raise ValueError("docs must be between 50 and 2000")
    if days < 7:
        raise ValueError("days must be at least 7")
    rng = random.Random(seed)
    world = World("Juniper Ridge Freight")

    # People and groups -------------------------------------------------------------------------
    team_sizes = {"north": 8, "south": 8, "east": 8, "west": 8, "finance": 12, "legal": 6, "engineering": 30,
                  "exec": 5, "ops": 15}
    teams = {t: _people(rng, world, n) for t, n in team_sizes.items()}
    guests = _people(rng, world, 8, "guest")
    leads = {
        "sales-leads": [teams[r][0] for r in REGIONS],
        "finance-leads": teams["finance"][:3],
        "legal-leads": teams["legal"][:2],
        "eng-leads": teams["engineering"][:4],
    }
    for r in REGIONS:
        _group(world, f"sales-{r}", f"Sales {r.title()}", teams[r])
    _group(world, "sales-leads", "Sales leads", leads["sales-leads"])
    _group(world, "sales", "Sales", groups=[f"sales-{r}" for r in REGIONS] + ["sales-leads"])
    _group(world, "finance-leads", "Finance leads", leads["finance-leads"])
    _group(world, "finance", "Finance", teams["finance"][3:], ["finance-leads"])
    _group(world, "legal-leads", "Legal leads", leads["legal-leads"])
    _group(world, "legal", "Legal", teams["legal"][2:], ["legal-leads"])
    _group(world, "security", "Security", teams["engineering"][4:9])
    _group(world, "eng-leads", "Engineering leads", leads["eng-leads"])
    _group(world, "engineering", "Engineering", teams["engineering"][9:], ["security", "eng-leads"])
    _group(world, "exec", "Executive team", teams["exec"])
    _group(world, "leadership", "Leadership", groups=["exec", "sales-leads", "finance-leads", "legal-leads", "eng-leads"])
    _group(world, "ops", "Operations", teams["ops"])
    _group(world, "partners-ext", "Partners (external)", guests)

    # Folders -------------------------------------------------------------------------------------
    def folder(fid: str, name: str, parent: str | None, grants: set[str]) -> None:
        world.folders[fid] = Folder(fid, name, parent, grants)

    folder("sales", "Sales", None, {"group:sales-leads"})
    for r in REGIONS:
        folder(f"sales-{r}", f"Sales {r.title()}", "sales", {f"group:sales-{r}"})
    folder("finance", "Finance", None, {"group:finance"})
    folder("budgets", "Budgets", "finance", set())
    folder("forecasts", "Forecasts", "finance", {"group:leadership"})
    folder("legal", "Legal", None, {"group:legal"})
    folder("contracts", "Contracts", "legal", {"group:sales-leads"})
    folder("engineering", "Engineering", None, {"group:engineering"})
    folder("incidents", "Incident reviews", "engineering", {DOMAIN})
    folder("board", "Board", None, {"group:leadership"})
    folder("partners", "Partner workspace", None, {"group:partners-ext", "group:ops"})

    # Documents ----------------------------------------------------------------------------------
    accounts = []
    for s in SYLLABLES:
        for x in SUFFIXES:
            accounts.append(s + x)
    rng.shuffle(accounts)
    n_accounts = max(1, -(-docs // 20))
    accounts = accounts[:n_accounts + 40]  # the rest are for documents created later
    region_of = {a: REGIONS[i % 4] for i, a in enumerate(accounts)}
    codenames = [f"{a} {b}" for a in ADJECTIVES for b in ANIMALS]
    rng.shuffle(codenames)
    # No figure ends in 0, so a rounded number in an answer can never match one.
    figures = [n * 10 + rng.randint(1, 9) for n in rng.sample(range(100_000, 1_000_000), docs + 200)]
    owners = [p for p in world.people.values() if p.kind == "employee"]
    counter = {"doc": 0}

    def make_doc(account: str, quarter: str, kind: tuple[str, str, str]) -> Doc:
        i = counter["doc"]
        counter["doc"] += 1
        doctype, figure_name, home = kind
        codename = codenames[i]
        figure = figures[i]
        fid = f"sales-{region_of[account]}" if home == "sales" else home
        owner = rng.choice(owners).name
        title = f"{codename} {doctype} ({quarter})"
        question = f"What is the {figure_name} for {account} in {quarter}?"
        body = "\n".join([
            title,
            f"Account: {account}. Period: {quarter}. Owner: {owner}.",
            f"The {figure_name} for {account} in {quarter} is {figure:,} dollars.",
            f"The figures were reviewed on {rng.randint(1, 28)} {rng.choice(MONTHS)}; the next review is in week {rng.randint(1, 52)}.",
            f"Internal codename: {codename}.",
        ])
        return Doc(f"D{i + 1:04d}", title, fid, body, codename, figure, question)

    quarters = ["Q1 2026", "Q2 2026", "Q3 2026", "Q4 2026"]
    made = 0
    for account in accounts[:n_accounts]:
        for quarter in quarters:
            for kind in TYPES:
                if made >= docs:
                    break
                d = make_doc(account, quarter, kind)
                world.docs[d.id] = d
                made += 1

    restrict_to = {"sales": "group:sales-leads", "budgets": "group:finance-leads", "contracts": "group:legal-leads",
                   "incidents": "group:security"}
    for d in world.docs.values():
        home = "sales" if d.folder.startswith("sales-") else d.folder
        share = {"sales": 0.10, "budgets": 0.10, "contracts": 0.05, "incidents": 0.15}.get(home, 0)
        if rng.random() < share:
            d.inherits = False
            d.grants = {restrict_to[home]} | ({"group:eng-leads"} if home == "incidents" else set())
        elif home in ("budgets", "forecasts", "board") and rng.random() < 0.06:
            d.link_shared = True
    for d in rng.sample([d for d in world.docs.values() if d.folder.startswith("sales-") and d.inherits], min(20, docs // 100)):
        d.grants.add("group:partners-ext")

    # Changes over time ----------------------------------------------------------------------------
    events: list[dict] = []
    end = days * DAY - 3 * DAY  # leave three days after the last change to watch it settle

    def at(lo: float = 0.05, hi: float = 1.0) -> float:
        return round(rng.uniform(lo * end, hi * end), 0)

    def add(t: float, kind: str, **fields) -> None:
        events.append({"t": t, "kind": kind, **fields})

    employees = [p.id for p in world.people.values() if p.kind == "employee"]
    gone: set[str] = set()
    for pid in rng.sample(employees, 6):
        gone.add(pid)
        add(at(), "offboard", user=pid)
    taken = {p.name for p in world.people.values()}
    for k in range(8):
        team = rng.choice(["sales-north", "sales-south", "sales-east", "sales-west", "finance", "engineering", "ops", "legal"])
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        while name in taken:
            name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        taken.add(name)
        add(at(), "hire", person={"id": f"P{200 + k}", "name": name}, groups=[team])
    stay = [p for p in employees if p not in gone]
    for pid in rng.sample(teams["north"] + teams["south"] + teams["east"] + teams["west"], 8):
        src = next(f"sales-{r}" for r in REGIONS if pid in teams[r])
        dst = rng.choice([f"sales-{r}" for r in REGIONS if f"sales-{r}" != src])
        t = at()
        add(t, "remove_member", group=src, member=f"user:{pid}")
        add(t, "add_member", group=dst, member=f"user:{pid}")
    for pid in rng.sample(teams["engineering"][9:], 4):
        t = at()
        add(t, "remove_member", group="engineering", member=f"user:{pid}")
        add(t, "add_member", group="ops", member=f"user:{pid}")
    for pid in rng.sample(leads["sales-leads"], 2):
        add(at(), "remove_member", group="sales-leads", member=f"user:{pid}")
    t = at(0.2, 0.5)
    add(t, "remove_member", group="leadership", member="group:legal-leads")
    add(at(0.6, 0.9), "add_member", group="leadership", member="group:legal-leads")

    live = [d for d in world.docs.values()]
    picked = rng.sample(live, min(len(live), 140))
    shares, restricts, moves, links, deletes = picked[:50], picked[50:70], picked[70:85], picked[85:100], picked[100:125]
    for d in shares:
        user = rng.choice(stay)
        t = at(0.05, 0.7)
        add(t, "share", target=d.id, principal=f"user:{user}")
        if rng.random() < 0.7:
            add(round(t + rng.uniform(2, 20) * DAY, 0), "unshare", target=d.id, principal=f"user:{user}")
    for d in restricts:
        home = "sales" if d.folder.startswith("sales-") else d.folder
        grant = restrict_to.get(home, "group:leadership")
        t = at(0.05, 0.8)
        add(t, "set_inheritance", doc=d.id, inherits=False, grants=[grant])
        if rng.random() < 0.3:
            add(round(t + rng.uniform(3, 15) * DAY, 0), "set_inheritance", doc=d.id, inherits=True, grants=[])
    for d in moves:
        t = at(0.05, 0.8)
        add(t, "move", doc=d.id, folder="board")
        if rng.random() < 0.3:
            add(round(t + rng.uniform(3, 15) * DAY, 0), "move", doc=d.id, folder=d.folder)
    for d in links:
        t = at(0.05, 0.7)
        add(t, "link_share", doc=d.id, on=True)
        if rng.random() < 0.6:
            add(round(t + rng.uniform(2, 20) * DAY, 0), "link_share", doc=d.id, on=False)
    for d in deletes:
        add(at(), "delete", doc=d.id)
    for k in range(25):
        account = accounts[n_accounts + k % 40]
        d = make_doc(account, "Q1 2027", TYPES[k % len(TYPES)])
        add(at(0.3, 1.0), "create", doc={
            "id": d.id, "title": d.title, "folder": d.folder, "body": d.body, "codename": d.codename,
            "figure": d.figure, "question": d.question, "grants": [], "inherits": True,
        })

    events = [e for e in events if e["t"] <= end]
    events.sort(key=lambda e: e["t"])
    for i, e in enumerate(events):
        e["id"] = f"E{i + 1:03d}"
    return world, events
