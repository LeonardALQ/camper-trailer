"""Copy build outputs into the site and generate the data-driven pages (research, car build, bike box parts).

Run inside the project image from the repo root:  python -m cad.sitedata
"""
from __future__ import annotations

import json
import re
import shutil
from itertools import combinations

import yaml

from .build import BUILD
from .partsdb import ROOT

SITE = ROOT / "site"
GEN = SITE / "src" / "data" / "generated"
DOCS = SITE / "src" / "content" / "docs"
RESEARCH = [
    ("01-tech-stack.md", "Tech stack for the design site", 1),
    ("02-design-practice.md", "Design, drawing and documentation practice", 2),
    ("03-bike-restraint-garage.md", "Bike restraint and garage fit-out (now in the ute’s bike box)", 3),
    ("04-bed-and-materials.md", "Bed above the bikes, and build materials (trailer garage, retired)", 4),
    ("05-bike-geometry.md", "Bike geometry for envelope models", 5),
    ("06-trailer-running-gear.md", "Trailer running gear: suspension, hubs, brakes and sway control", 6),
    ("07-tow-vehicle.md", "Tow vehicle: the 2013 Porsche Cayenne GTS (958), superseded", 7),
    ("08-coupling-and-hitch.md", "Coupling and hitch", 8),
    ("09-trailer-wheels-and-tyres.md", "Trailer wheels, tyres and stud pattern", 9),
    ("10-car-wheels-and-tyres.md", "The Cayenne’s wheels and tyres for towing, superseded", 10),
    ("11-chassis-design.md", "Chassis and drawbar design basis", 11),
    ("12-body-design.md", "Body design basis", 12),
    ("13-equipment.md", "Appliances, equipment and the energy system", 13),
    ("14-engine.md", "LandCruiser 79 V8 engine, rebuild, turbo, exhaust and tune", 14),
    ("15-driveline.md", "LandCruiser 79 V8 driveline and reliability refresh", 15),
    ("16-ute-limits.md", "LandCruiser 79 limits, GVM, GCM, brakes, wheels and towing", 16),
    ("17-ute-garage.md", "The enclosed motorbike garage on the LandCruiser 79", 17),
    ("18-trailer-layout-79.md", "The trailer’s layout for the LandCruiser 79", 18),
    ("19-hvac-windows-doors.md", "HVAC, fresh air, windows, doors and the wet room shell", 19),
    ("20-electrical.md", "The trailer’s electrical system and energy model", 20),
    ("21-interior.md", "Lift bed, desk, kitchen, laundry, shower and water system", 21),
    ("22-trailer-prices.md", "Trailer prices outside the new interior", 22),
    ("25-roof.md", "Roof study, fixed roof against a raising roof", 25),
    ("26-elite-wheels.md", "What the Lovells Elite kit needs from the wheels, track and brakes", 26),
    ("27-car-build-scope.md", "The car build’s scope, the injectors, the driveline for level B and the trailer’s weld evidence", 27),
    ("31-ranger-super-duty.md", "The Ford Ranger Super Duty: ratings, price, power and the NSW path", 31),
    ("32-super-duty-power.md", "The Super Duty at about 250 kW: turbo, fuel, the 10-speed, heat, the certificate and the time to 100 km/h", 32),
]
# research reports 23 and 24 are the car build and bike box plans themselves, so the index points at their pages
RESEARCH_PLANS = [("23", "The tow vehicle plan", "`VEHICLE.md`, the Truck page", "../tow-vehicle/"),
                  ("24", "The bike box design", "`UTE-GARAGE.md`, the Bike box page", "../ute-garage/")]
STATUSES = ("build", "check", "optional")
PRIORITIES = {"P1": "Legal, safe and able to tow, or protecting the truck", "P2": "The power stage",
              "P3": "Optional or comfort"}

# the sheet's footer sums every number column of the tables wrapped in these (site/src/scripts/sheet.ts)
SUMS_OPEN, SUMS_CLOSE = '<div data-sheet-sum="sum">\n\n', "\n</div>\n\n"


def _sums(table):
    return SUMS_OPEN + table + SUMS_CLOSE


def _copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def _cell(v):
    return "" if v is None else str(v).replace("|", "/").replace("\n", " ")


def _sections(text, names):
    """The level-2 sections of a markdown file with these names, each with its level-3 subsections."""
    parts = re.split(r"(?m)^(?=## )", text)
    keep = {p.split("\n", 1)[0][3:].strip(): p for p in parts[1:]}
    return [keep[n].rstrip() + "\n" for n in names]


def _aud(v):
    return f"{v:,.0f}"


def _cents(v):
    """AUD to the cent, for the tables whose footer adds the rows up, so the footer's sum is the exact total."""
    return f"{v:,.2f}"


def _drop_first_table(text):
    """A section's text without its first Markdown table."""
    out, state = [], "before"
    for ln in text.split("\n"):
        if state == "before" and ln.startswith("|"):
            state = "in"
        if state == "in":
            if ln.startswith("|"):
                continue
            state = "after"
        out.append(ln)
    return "\n".join(out)


def project() -> dict:
    """Leonard's whole-project figures (data/project.yaml): the truck's price, the car build's budget, and where the
    bike box's and the trailer's prices come from."""
    return yaml.safe_load((ROOT / "data" / "project.yaml").read_text(encoding="utf-8"))


def car_totals(data, budget) -> dict:
    """Every total of the car build, worked out from its lines: by list (build, check, optional), priority, stage and
    system, the build's one allowance by its rule (allowance_pct of each build line by its price basis, decision H24),
    and the figures against Leonard's build budget, with the fewest cuts that close the gap (of those, the set that saves
    least, named in the list's order). A cut saves its line and that line's share of the allowance. The figures against
    the budget add up whole dollars, so the Totals table adds up as shown and matches VEHICLE.md."""
    sums = {}
    for it in data["items"]:
        for key in ((it["status"],), ("priority", it["priority"], it["status"]), ("stage", it["stage"], it["status"]),
                    ("system", it["system"], it["status"])):
            sums[key] = sums.get(key, 0.0) + it["price_aud"]
    pct = data["totals_aud"]["allowance_pct"]
    line = {it["id"]: it for it in data["items"]}
    build = round(sums.get(("build",), 0.0))
    allow = round(sum(it["price_aud"] * pct[it["price_basis"]] / 100 for it in data["items"] if it["status"] == "build"))
    saves = {c["id"]: c["saving_aud"] + line[c["replaces"]]["price_aud"] * pct[line[c["replaces"]]["price_basis"]] / 100
             for c in data["cuts"]}
    gap = build + allow - budget
    closing, saved = [], 0.0
    if gap > 0:
        closing, saved = [c["id"] for c in data["cuts"]], sum(saves.values())
        for n in range(1, len(data["cuts"]) + 1):
            fits = [s for s in combinations(data["cuts"], n) if sum(saves[c["id"]] for c in s) >= gap]
            if fits:
                best = min(fits, key=lambda s: sum(saves[c["id"]] for c in s))
                closing, saved = [c["id"] for c in best], sum(saves[c["id"]] for c in best)
                break
    saved, cuts = round(saved), round(sum(saves.values()))
    return dict(sums=sums, build=build, check=round(sums.get(("check",), 0.0)), optional=round(sums.get(("optional",), 0.0)),
                allowance=allow, allowance_pct=pct, with_contingency=build + allow, budget=budget, gap=gap, closing=closing,
                closing_saving=saved, with_closing=build + allow - saved, cuts=cuts, with_cuts=build + allow - cuts,
                cut_saves={k: round(v) for k, v in saves.items()},
                every_line=round(sum(sums.get((s,), 0.0) for s in STATUSES)))


def _names(ids):
    return " and ".join(ids) if len(ids) < 3 else ", ".join(ids[:-1]) + " and " + ids[-1]


def _mdx(text):
    """Text from a document or the YAML made safe for an MDX page: braces and a bare < would open an expression or a
    tag there. The sheet's own wrappers (SUMS_OPEN, SUMS_CLOSE and the totals' div) stay tags."""
    out = text.replace("{", "&#123;").replace("}", "&#125;").replace("<", "&lt;")
    return out.replace("&lt;div data-sheet-sum=", "<div data-sheet-sum=").replace("&lt;/div>", "</div>")


def _details(id_, summary, body):
    """A closed section: the page shows its summary, and a click, a link to its id or the viewer's Find in table
    opens it (site/src/scripts/details.ts)."""
    return f'<details id="{id_}">\n<summary>{summary}</summary>\n\n{body.strip()}\n\n</details>\n\n'


def _car_lists(data, T):
    """The build with its cuts, the purchase check list and the optional extras, one closed spreadsheet each."""
    pct = T["allowance_pct"]
    rows = {s: [it for it in data["items"] if it["status"] == s] for s in STATUSES}
    link = lambda it: f"[{_cell(it['name'])}]({it['link']})" if it.get("link") else _cell(it["name"])
    deps = lambda it: ", ".join(it.get("depends_on") or [])
    build = (f"The upgrades and what makes them legal and able to tow, with one allowance of {pct['listing']} % of listed "
             f"prices and {pct['estimate']} % of estimates.\n\n" + SUMS_OPEN +
             "| ID | Item | Part number | Supplier | AUD | Basis | Priority | Why | Stage | Depends on | Note |\n"
             "|---|---|---|---|---|---|---|---|---|---|---|\n")
    for it in rows["build"]:
        build += (f"| {it['id']} | {link(it)} | {_cell(it.get('part_number'))} | {_cell(it.get('supplier'))} | "
                  f"{it['price_aud']:,.2f} | {it['price_basis']} | {it['priority']} | {_cell(it['why'])} | {it['stage']} | "
                  f"{deps(it)} | {_cell(it.get('note'))} |\n")
    build += (SUMS_CLOSE + "Each cut applies only if its condition holds, and it saves its line with that line's share of the "
              "allowance.\n\n" + SUMS_OPEN + "| Cut | What | Replaces | Saves AUD | With its allowance AUD | Risk |\n"
              "|---|---|---|---|---|---|\n")
    for c in data["cuts"]:
        build += (f"| {c['id']} | {_cell(c['name'])} | {c['replaces']} | {c['saving_aud']:,.0f} | {T['cut_saves'][c['id']]:,.0f} | "
                  f"{_cell(c.get('risk'))} |\n")
    build += SUMS_CLOSE
    check = ("Lines bought only if a check, a test or a certifier calls for them, each checked at the stage in the When column. "
             "Not counted, and the check list carries no allowance.\n\n" + SUMS_OPEN +
             "| ID | Item | AUD if it fails | Basis | When | Check | Pass mark | Why | Fitted in | Note |\n"
             "|---|---|---|---|---|---|---|---|---|---|\n")
    for it in rows["check"]:
        check += (f"| {it['id']} | {link(it)} | {it['price_aud']:,.2f} | {it['price_basis']} | {it['checked_at']} | "
                  f"{_cell(it['check'])} | {_cell(it.get('pass_mark'))} | {_cell(it['why'])} | {it['stage']} | {_cell(it.get('note'))} |\n")
    check += SUMS_CLOSE + (f"If every line were bought it would come to AUD {_aud(T['check'])}. That is a note, not a total: each "
                           "line is an only-if step, priced as if it were needed.")
    opt = ("Extras the plan does not need. Not counted.\n\n" + SUMS_OPEN +
           "| ID | Item | Part number | Supplier | AUD | Basis | Why | Stage | Note |\n|---|---|---|---|---|---|---|---|---|\n")
    for it in rows["optional"]:
        opt += (f"| {it['id']} | {link(it)} | {_cell(it.get('part_number'))} | {_cell(it.get('supplier'))} | "
                f"{it['price_aud']:,.2f} | {it['price_basis']} | {_cell(it['why'])} | {it['stage']} | {_cell(it.get('note'))} |\n")
    opt += SUMS_CLOSE
    return [_details("the-build", f"The build, {len(rows['build'])} lines, and its cuts", _mdx(build)),
            _details("check-list", f"Check list, {len(rows['check'])} lines", _mdx(check)),
            _details("optional-extras", f"Optional extras, {len(rows['optional'])} lines", _mdx(opt))]


def _car_totals_table(data, T):
    over = "Over" if T["gap"] > 0 else "Under"
    every = len(T["closing"]) == len(data["cuts"])
    closing_rows = "" if every or not T["closing"] else (
        f"| Less {_names(T['closing'])}, with {'its' if len(T['closing']) == 1 else 'their'} share of the allowance | "
        f"-{_aud(T['closing_saving'])} |\n"
        f"| The build with {', '.join(T['closing'])} and the allowance | {_aud(T['with_closing'])} |\n")
    pct = T["allowance_pct"]
    table = ("<div data-sheet-sum=\"off\">\n\n| Total | AUD |\n|---|---|\n"
             f"| The build | {_aud(T['build'])} |\n"
             f"| Allowance, {pct['listing']} % of listed prices and {pct['estimate']} % of estimates | {_aud(T['allowance'])} |\n"
             f"| The build with its allowance | {_aud(T['with_contingency'])} |\n"
             f"| Leonard's figure for the car build | {_aud(T['budget'])} |\n"
             f"| {over} that figure, with the allowance | {_aud(abs(T['gap']))} |\n" + closing_rows +
             f"| Less every cut, with its share of the allowance | -{_aud(T['cuts'])} |\n"
             f"| The build with every cut and the allowance | {_aud(T['with_cuts'])} |\n"
             f"| Check list, if every line were bought (not counted) | {_aud(T['check'])} |\n"
             f"| Optional extras (not counted) | {_aud(T['optional'])} |\n\n</div>\n\n")
    return _details("totals", "Totals", table)


# the sections of VEHICLE.md the Truck page takes, the stage table and the lists rendered from the YAML in place of
# its own tables, so the page types no figure itself
VEHICLE_KEEP = ("Summary", "Stage plan", "Limits to build and drive to", "Legal path", "Open points and the assumption used")


def tow_vehicle_page():
    """The Truck page (URL /tow-vehicle/, so earlier links still work): what the truck is and why, the numbers that
    matter, the stage table with each stage's lines added up from data/vehicle/vehicle-parts.yaml, Leonard's power
    choice in VEHICLE.md's own words, the towing figures and checks from the ute's model, and then, closed, the three
    lists, the totals, the stages in detail, the limits, the legal path and the open points. VEHICLE.md is linked as the
    full plan. An MDX page, so it can show the ute's model figures and the check summary."""
    plan = (ROOT / "VEHICLE.md").read_text(encoding="utf-8")
    data = yaml.safe_load((ROOT / "data" / "vehicle" / "vehicle-parts.yaml").read_text(encoding="utf-8"))
    proj = project()
    T = car_totals(data, proj["car_build"]["budget_aud"])
    data["computed"] = {k: v for k, v in T.items() if k != "sums"}
    (GEN / "vehicle.json").write_text(json.dumps(data, indent=1, default=str))
    S = T["sums"]
    get = lambda *k: S.get(k, 0.0)
    lim = json.loads((BUILD / "trailer" / "trailer.json").read_text())["tow_vehicle"]["limits"]
    secs = dict(zip(VEHICLE_KEEP, _sections(plan, VEHICLE_KEEP)))
    summary = [p for p in secs["Summary"].split("\n\n")[1:] if p.strip()]
    choice = next(p for p in summary if "option for Leonard" in p or "Leonard asked for" in p)
    over = "over" if T["gap"] > 0 else "under"
    out = ["---\ntitle: Truck\ntableOfContents:\n  maxHeadingLevel: 2\ndescription: 'The Ford Ranger Super Duty single cab chassis that tows the trailer and carries the "
           "bike box: why this truck, what it costs, its four stages, Leonard''s power choice, and every line of its "
           "upgrades with its price, reason and stage.'\n---\n\n",
           "import CheckSummary from '../../components/CheckSummary.astro';\n"
           "import Ute from '../../components/Ute.astro';\n"
           "import { withBase } from '../../lib/url';\n\n",
           "The tow vehicle is a near-new Ford Ranger Super Duty single cab chassis, bought rather than rebuilt. Ford's own "
           "ratings carry the bike box and tow the trailer, so it needs no GVM kit, no GCM revision and no engine rebuild. It "
           "replaced the LandCruiser VDJ79 rebuild on 22 Nov 2026 (decision H29). The full plan is "
           "[VEHICLE.md](https://github.com/LeonardALQ/camper-trailer/blob/main/VEHICLE.md), and every part and paid job is a "
           "line in `data/vehicle/vehicle-parts.yaml`.\n\n",
           f"- Price: AUD {_aud(proj['truck']['purchase_aud'])} near-new, with NSW duty (research report 31).\n"
           f"- Ford's ratings: {lim['gvm_kg']:,} kg for the loaded truck (GVM), {lim['rear_axle_kg']:,} kg on the rear axle, "
           f"{lim['braked_towing_kg']:,} kg braked towing and {lim['gcm_kg']:,} kg for the truck and trailer together (GCM).\n"
           f"- Upgrades: AUD {_aud(T['build'])}, or AUD {_aud(T['with_contingency'])} with their allowance, AUD "
           f"{_aud(abs(T['gap']))} {over} Leonard's AUD {_aud(T['budget'])} for them.\n"
           f"- Stages: {data['stages'][0]['id']} to {data['stages'][-1]['id']}, each leaving the truck registered and drivable, "
           "the power stage last.\n\n",
           "<CheckSummary of=\"truck\" />\n\n",
           "<a href={withBase('/drawings/#ct-701')}><img src={withBase('/drawings/CT-701-preview.png')} alt=\"Drawing CT-701: "
           "the truck with the bike box, kerb-side elevation, plan and rear view\" loading=\"lazy\" /></a>\n\n"
           "The 3D model of the truck with its box is on the [Bike box](../ute-garage/#3d-model) page.\n\n"]
    rows = ("| Stage | Work | Build AUD | Check list AUD | Optional AUD | Paid labour | Downtime (est.) | "
            "The truck can then |\n|---|---|---|---|---|---|---|---|\n")
    for st in data["stages"]:
        rows += (f"| {st['id']} | {_cell(st.get('work'))} | " +
                 " | ".join(_cents(get("stage", st["id"], s)) for s in STATUSES) +
                 f" | {_cell(st.get('labour'))} | {_cell(st.get('downtime'))} | {_cell(st['can_do'])} |\n")
    rest = _drop_first_table(secs["Stage plan"].split("\n", 1)[1]).strip()
    after, detail = (rest.split("\n### ", 1) + [""])[:2]
    out.append("## Stages\n\nEach stage's lines added up by list. The sheet's footer gives the totals.\n\n" + _mdx(_sums(rows)) +
               _mdx(after.strip()) + "\n\n")
    out.append("## Leonard's power choice\n\n" + _mdx(choice.strip()) + "\n\n")
    out.append("## Towing\n\n<Ute kind=\"summary\" />\n\n" +
               _details("load-cases", "The truck's load cases",
                        "Case UC3 is the heaviest: towing with both bikes in the box and the trailer's heaviest towball with "
                        "growth on the ball. The static stability factor (SSF) is half the track divided by the centre of "
                        "gravity height, and a lower SSF means a higher risk of rolling over.\n\n<Ute kind=\"cases\" />"))
    out.append("## Parts list\n\nEvery line in AUD including GST, sorted into three lists by research report 31, with the power "
               "stage's emissions tests from report 32. Basis is listing (read from a supplier or regulator page) or estimate. "
               "Priority: " + ", ".join(f"{p} {d[0].lower() + d[1:]}" for p, d in PRIORITIES.items()) + ". Select rows to "
               "total them in the footer, or sort and filter by stage or priority.\n\n")
    out += _car_lists(data, T)
    out.append(_car_totals_table(data, T))
    out.append("## Engineering detail\n\n")
    if detail:
        out.append(_details("the-stages-in-detail", "The stages in detail, and the 250 hp option",
                            _mdx("### " + detail.strip())))
    for name, id_ in (("Limits to build and drive to", "limits"), ("Legal path", "legal-path"),
                      ("Open points and the assumption used", "open-points")):
        body = secs[name].split("\n", 1)[1].replace("`vehicle-parts.yaml`", "the parts list above")
        out.append(_details(id_, name, _mdx(body)))
    (DOCS / "tow-vehicle.md").unlink(missing_ok=True)
    (DOCS / "tow-vehicle.mdx").write_text("".join(out), encoding="utf-8")
    return len(data["items"])


def box_parts() -> dict:
    """The bike box's parts list (data/ute/box-parts.yaml) for the site, with the totals worked out from the lines.
    Leonard builds the box, so it has one total (decision H25). cad/tests/test_box_parts.py checks that they equal the
    totals typed in the file."""
    data = yaml.safe_load((ROOT / "data" / "ute" / "box-parts.yaml").read_text(encoding="utf-8"))
    aud, kg = {}, {}
    for ln in data["lines"]:
        aud[ln["group"]] = aud.get(ln["group"], 0.0) + ln["price"]["aud"]
        kg[ln["group"]] = kg.get(ln["group"], 0.0) + ln["mass"]["kg"]
    pct = data["totals"]["contingency_pct"]
    sub = sum(aud.values())
    total = sub * (1 + pct / 100)
    data["totals"] = dict(data["totals"], by_group={g: round(aud[g], 2) for g in data["groups"] if g in aud},
                          kg_by_group={g: round(kg[g], 2) for g in data["groups"] if g in kg},
                          subtotal_aud=round(sub, 2), contingency_aud=round(sub * pct / 100, 2), total_aud=round(total, 2),
                          mass_kg_lines=round(sum(kg.values()), 2))
    (GEN / "box-parts.json").write_text(json.dumps(data, indent=1, default=str))
    return data


def trailer_parts() -> dict:
    """The trailer's priced parts list (cad/trailer_costs.py) for the site, with each line's tare mass from the built
    mass schedule: its own blocks, or the blocks a stock line covers."""
    from .trailer_costs import parts_list, savings
    lst = parts_list()
    lst["savings"] = savings(lst)
    kg: dict[str, float] = {}
    for s in json.loads((BUILD / "trailer" / "trailer.json").read_text())["schedule"]:
        if s["load"] == "tare":
            kg[s["id"]] = kg.get(s["id"], 0.0) + s["mass_kg"]
    for ln in lst["lines"]:
        ids = ln.get("covers") or ([ln["id"]] if ln["id"] in kg else [])
        ln["mass_kg"] = round(sum(kg.get(i, 0.0) for i in ids), 2) if ids else None
    (GEN / "trailer-parts.json").write_text(json.dumps(lst, indent=1, default=str))
    return lst


def _priced_list(path) -> dict:
    """A parts list named in data/project.yaml. A list with `sources` (the trailer's) is put together from its source
    files by cad/trailer_costs.py, the others are read as they are."""
    lst = yaml.safe_load(path.read_text(encoding="utf-8"))
    if lst.get("sources"):
        from .trailer_costs import parts_list
        return parts_list(path)
    return lst


def project_costs(box_totals, proj=None) -> dict:
    """The whole project's cost for the home page (ProjectCost.astro): the truck, the car build, the bike box and the
    trailer, each with its figure before contingency, its contingency, its total and its parts list. From
    data/project.yaml (or proj), the car build's lines (car_totals) and the bike box's totals. The trailer is pending
    until data/project.yaml names its priced parts list, in the bike box list's format (lines with price.aud, and
    totals with contingency_pct, or contingency_aud when the list works it out): then its row is worked out from that
    list's lines. Leonard builds the box and the trailer himself, so each part has one total (decisions H25 and H26).
    The total leaves out what is pending."""
    p = proj or project()
    car = car_totals(yaml.safe_load((ROOT / "data" / "vehicle" / "vehicle-parts.yaml").read_text(encoding="utf-8")),
                     p["car_build"]["budget_aud"])
    bt = box_totals
    rows = [
        dict(id="truck", part="Truck purchase (Ranger Super Duty)", basis=p["truck"]["basis"], before=p["truck"]["purchase_aud"],
             contingency=0, total=p["truck"]["purchase_aud"], link="/tow-vehicle/#stages",
             link_text="Truck, its price and stages"),
        dict(id="car", part="Truck upgrades", basis="The build list with its allowance (research report 31)",
             before=car["build"], contingency=car["allowance"], total=car["with_contingency"], link="/tow-vehicle/#the-build",
             link_text="Upgrade list"),
        dict(id="box", part="Bike box", basis=p["bike_box"]["basis"], before=bt["subtotal_aud"], contingency=bt["contingency_aud"],
             total=bt["total_aud"], contingency_pct=bt["contingency_pct"],
             link="/ute-garage/#parts-list", link_text="Bike box parts list"),
    ]
    tr = p["trailer"]
    if tr.get("parts_list"):
        lst = _priced_list(ROOT / tr["parts_list"])
        sub = sum(ln["price"]["aud"] for ln in lst["lines"])
        lt = lst["totals"]
        pct = lt["contingency_pct"]
        cont = lt["contingency_aud"] if "contingency_aud" in lt else sub * pct / 100
        rows.append(dict(id="trailer", part="Trailer", basis=tr["basis"], before=sub, contingency=cont, total=sub + cont,
                         contingency_pct=pct, link=tr["link"], link_text="Trailer parts list"))
    else:
        rows.append(dict(id="trailer", part="Trailer", basis=tr["basis"], pending=True, link=tr["link"],
                         link_text="Mass schedule, no prices yet"))
    known = [r for r in rows if not r.get("pending")]
    return dict(rows=rows, pending=[r["part"] for r in rows if r.get("pending")],
                before=sum(r["before"] for r in known), contingency=sum(r["contingency"] for r in known),
                total=sum(r["total"] for r in known),
                car=dict(budget=car["budget"], gap=car["gap"], closing=car["closing"], with_closing=car["with_closing"],
                         allowance_pct=car["allowance_pct"], check=car["check"], optional=car["optional"]))


RESEARCH_STATUS = {
    12: "Record. The body's design basis, behind `BODY.md`",
    13: "Record. The appliances and equipment, partly replaced by reports 19 to 21",
    14: "Record. The LandCruiser engine plan, replaced by report 31",
    15: "Record. The LandCruiser driveline plan, replaced by report 31",
    16: "Record. The LandCruiser's limits, replaced by report 31",
    17: "Record. The bike box study behind `UTE-GARAGE.md`",
    18: "Record. The trailer's layout study before the home trailer",
    19: "Record, 20 Nov 2026. HVAC, fresh air, windows, doors and the wet room shell, for decisions H4, H7 and H8",
    20: "Record, 20 Nov 2026. The 48 V system, which passes decision H3",
    21: "Record, 20 Nov 2026. The bed, desk, kitchen, laundry, shower and water system, for decisions H1, H1a, H4a, H5 and H6",
    22: "Record, 20 Nov 2026. The prices of the lines the interior left unchanged, the labour and the NSW compliance",
    25: "Record, 20 Nov 2026. The fixed roof with rounded front edges, decision H12",
    26: "Record, 21 Nov 2026. The Elite kit's wheels, rear track and brakes, decisions H18 and H19",
    27: "Record, 22 Nov 2026. The car build's three lists, the injectors, the gearbox and the trailer's weld evidence, decisions H24 and H26",
    31: "Current, 23 Nov 2026, with a note of 24 Nov 2026. The Ranger Super Duty behind `VEHICLE.md`, which replaced the LandCruiser plan of reports 14 to 16, 26 and 27. Report 32 replaces its emissions path and its turbo's ceiling",
    32: "Current, 24 Nov 2026, recalibrated the same day. The power stage at about 250 kW and the time to 100 km/h towing, for Leonard's choice of level, and the emissions tests `VEHICLE.md` now prices for stage S3",
}


LOG_DAY = re.compile(r"^## (?:(\d{1,2} \w{3}), )?(\d\d:\d\d)\s*$")
H_IN_TITLE = re.compile(r"\bH(\d+[a-z]?)\b")
# Leonard's open choices: the decisions and open points in the plans that leave a step for him to decide
CHOICE = re.compile(r"Leonard's (?:option|rule|decision|choice|go)|Leonard accepts|for Leonard to")


def _h_key(h):
    m = re.match(r"(\d+)([a-z]?)", h)
    return int(m.group(1)), m.group(2)


def _log(text):
    """docs/decisions.md as its preamble and its entries, each entry (day, time, heading, body) in the file's order. The
    first entries carry a time only, on 20 Nov 2026."""
    parts = re.split(r"(?m)^(?=## )", text)
    pre, entries, day = parts[0], [], "20 Nov"
    for p in parts[1:]:
        head, body = (p.split("\n", 1) + [""])[:2]
        m = LOG_DAY.match(head)
        if m and m.group(1):
            day = m.group(1)
        entries.append((day, m.group(2) if m else "", head[3:].strip(), body.strip()))
    return pre, entries


def _decision_list(entries):
    """The decisions H1 onwards, as they stand. TRAILER.md's Decisions section gives the trailer's in one line each,
    kept up to date with the design. Every other number takes the first log entry that names it in a bullet's title,
    with its first sentence. Each ends with the days of the log entries that set or change it."""
    days, first, replaced = {}, {}, {}
    for day, time, _, body in entries:
        for ln in body.splitlines():
            if not ln.startswith("- "):
                continue
            title, _, rest = ln[2:].partition(":")
            m = re.search(r"\(H(\d+)[^)]*\breplaces ([^)]*)\)", title)
            for h in H_IN_TITLE.findall(m.group(2)) if m else []:
                replaced.setdefault(h, f"H{m.group(1)}")
            for h in H_IN_TITLE.findall(title):
                days.setdefault(h, [])
                if day not in days[h]:
                    days[h].append(day)
                if h not in first:
                    sentence = re.split(r"(?<=[a-z0-9)])\. ", rest.strip(), maxsplit=1)[0].rstrip(".")
                    first[h] = (re.sub(r"\s*\([^)]*\)\s*$", "", re.sub(r"\(H\d+[a-z]?[^)]*\)", "", title)).strip(), sentence)
    trailer = (ROOT / "TRAILER.md").read_text(encoding="utf-8")
    section = trailer.split("\n## Decisions\n", 1)[1].split("\n## ", 1)[0]
    lines, done = [], set()
    for ln in section.splitlines():
        if ln.startswith("- H"):
            nums, _, what = ln[2:].partition(":")
            hs = [h.strip()[1:] for h in nums.split(",")]
            done.update(hs)
            lines.append((_h_key(hs[0]), nums.strip(), what.strip(), hs))
    for h, (title, sentence) in first.items():
        if h not in done:
            by = f" {replaced[h]} replaces it." if h in replaced else ""
            lines.append((_h_key(h), f"H{h}", f"{title[0].upper() + title[1:]}: {sentence}.{by}", [h]))
    out = []
    for _, nums, what, hs in sorted(lines):
        seen = []
        for h in hs:
            for d in days.get(h, []):
                if d not in seen:
                    seen.append(d)
        log = ", ".join(f"[{d}](#log-{d.lower().replace(' ', '-')})" for d in seen)
        out.append(f"- {nums}: {what}" + (f" Log: {log}." if log else "") + "\n")
    return out


def _open_choices():
    """The decisions and open points in VEHICLE.md and TRAILER.md that leave a step for Leonard to decide, in their
    own words."""
    out = []
    plan = (ROOT / "VEHICLE.md").read_text(encoding="utf-8")
    for row in plan.split("\n## Decisions\n", 1)[1].split("\n## ", 1)[0].splitlines()[2:]:
        cells = [c.strip() for c in row.strip("|").split("|")]
        if len(cells) == 2 and CHOICE.search(row):
            out.append(f"- Truck: {cells[0]}. {cells[1].rstrip('.')}.\n")
    for name, part in (("VEHICLE.md", "Truck"), ("TRAILER.md", "Trailer")):
        text = (ROOT / name).read_text(encoding="utf-8")
        opens = text.split("\n## Open points and the assumption used\n", 1)[1].split("\n## ", 1)[0]
        for item in re.split(r"(?m)^\d+\. ", opens)[1:]:
            item = " ".join(item.split())
            if CHOICE.search(item):
                out.append(f"- {part}: {item}\n")
    return out


def decisions_page():
    """The Decisions page: the decisions H1 onwards as they stand, Leonard's open choices, then the dated log of
    docs/decisions.md, one closed section a day, the newest day first and the newest entry first within it. Each entry
    keeps its heading, so a link to it (#21-nov-0019) still lands, opening its day."""
    text = (ROOT / "docs" / "decisions.md").read_text(encoding="utf-8")
    text = re.sub(r"\A#\s+[^\n]*\n", "", text, count=1)
    pre, entries = _log(text)
    intro, _, ask = pre.strip().partition("\n\n")
    by_day = {}
    for e in entries:
        by_day.setdefault(e[0], []).append(e)
    out = ["---\ntitle: 'Decisions'\ntableOfContents:\n  maxHeadingLevel: 2\n---\n\n",
           "Leonard's decisions set the design, and the dated log below records each one with its reason. A later entry "
           "overrides an earlier one where it says so. The log is copied from `docs/decisions.md` in the repository.\n\n",
           "## The owner's decisions\n\n", *_decision_list(entries), "\n",
           "## Open choices\n\nThe steps the plans leave for Leonard to decide, in their own words.\n\n", *_open_choices(), "\n",
           "## The log\n\n", intro.strip() + "\n\n",
           "<details id=\"leonards-ask\">\n<summary>Leonard's ask of 20 Nov 2026 and how it is read</summary>\n\n" + ask.strip() +
           "\n\n</details>\n\n"]
    for day in reversed(list(by_day)):
        es = by_day[day]
        out.append(f"<details id=\"log-{day.lower().replace(' ', '-')}\">\n<summary>{day} 2026, {len(es)} "
                   f"{'entry' if len(es) == 1 else 'entries'}</summary>\n\n")
        for _, _, head, body in reversed(es):
            out.append(f"### {head}\n\n{body}\n\n")
        out.append("</details>\n\n")
    (DOCS / "decisions.md").write_text("".join(out), encoding="utf-8")
    return len(entries)


def research_index():
    """The research index page: every report with its status, and reports 23 and 24, which are the car build and
    bike box plans in the repository."""
    rows = [(fname[:2], f"[{title}](./{fname[:-3]}/)", "Archived (decision H9)" if order <= 11 else RESEARCH_STATUS[order])
            for fname, title, order in RESEARCH]
    rows += [(n, f"[{title}]({url})", f"In the repository as {where}") for n, title, where, url in RESEARCH_PLANS]
    rows.sort(key=lambda r: r[0])
    out = ["---\ntitle: Research index\nsidebar:\n  order: 0\n---\n\n",
           "The research behind the design, one report per question, with its sources. Reports 01 to 11 are the record "
           "of the Porsche Cayenne plan and the trailer with its own garage, kept as written. Reports 23 and 24 are the car "
           "build plan and the bike box design, `VEHICLE.md` and `UTE-GARAGE.md`. Each report's data files and models are in "
           "`research/` in the repository.\n\n",
           "| Report | Title | Status |\n|---|---|---|\n"]
    out += [f"| {n} | {title} | {status} |\n" for n, title, status in rows]
    (DOCS / "research" / "index.md").write_text("".join(out), encoding="utf-8")


def main():
    for d in (GEN, SITE / "public" / "models", SITE / "public" / "downloads" / "drawings", SITE / "public" / "drawings",
              DOCS / "research"):
        d.mkdir(parents=True, exist_ok=True)
    # data for the components
    _copy(BUILD / "checks" / "checks.json", GEN / "checks.json")
    _copy(BUILD / "drawings" / "register.json", GEN / "register.json")
    _copy(BUILD / "trailer" / "trailer.json", GEN / "trailer.json")
    # models and downloads
    _copy(BUILD / "trailer" / "trailer.viewer.json", SITE / "public" / "models" / "trailer.json")
    _copy(BUILD / "trailer" / "trailer.step", SITE / "public" / "downloads" / "trailer.step")
    _copy(BUILD / "trailer" / "trailer.glb", SITE / "public" / "downloads" / "trailer.glb")
    _copy(BUILD / "trailer" / "chassis.viewer.json", SITE / "public" / "models" / "chassis.json")
    _copy(BUILD / "trailer" / "chassis.step", SITE / "public" / "downloads" / "chassis.step")
    _copy(BUILD / "trailer" / "body.viewer.json", SITE / "public" / "models" / "body.json")
    _copy(BUILD / "trailer" / "body-inside.viewer.json", SITE / "public" / "models" / "body-inside.json")
    _copy(BUILD / "trailer" / "body-inside-night.viewer.json", SITE / "public" / "models" / "body-inside-night.json")
    _copy(BUILD / "trailer" / "body.step", SITE / "public" / "downloads" / "body.step")
    _copy(BUILD / "body" / "body.json", GEN / "body.json")
    _copy(BUILD / "ute" / "ute.json", GEN / "ute.json")
    _copy(BUILD / "ute" / "ute.viewer.json", SITE / "public" / "models" / "ute.json")
    _copy(BUILD / "ute" / "ute-loading.viewer.json", SITE / "public" / "models" / "ute-loading.json")
    _copy(BUILD / "ute" / "ute.step", SITE / "public" / "downloads" / "ute.step")
    _copy(BUILD / "chassis" / "chassis.json", GEN / "chassis.json")
    _copy(BUILD / "chassis" / "chassis-cut-list.csv", SITE / "public" / "downloads" / "chassis-cut-list.csv")
    # the floor plan for the trailer page, and its cut height and models for the viewer's plan view (cad/floorplan.py)
    for state in ("day", "night"):
        _copy(BUILD / "floorplan" / f"floorplan-{state}.svg", GEN / f"floorplan-{state}.svg")
    fp = json.loads((BUILD / "floorplan" / "floorplan.json").read_text())
    fp["plans"] = {k: dict(title=v["title"], dims=v["dims"]) for k, v in fp["plans"].items()}
    (GEN / "floorplan.json").write_text(json.dumps(fp, indent=1))
    # the part metadata beside each model, for the viewer's tooltip and part card (cad/partsmeta.py)
    for folder, names in (("trailer", ("trailer", "chassis", "body", "body-inside", "body-inside-night")), ("ute", ("ute", "ute-loading"))):
        for name in names:
            _copy(BUILD / folder / f"{name}.parts.json", SITE / "public" / "models" / f"{name}.parts.json")
    import cairosvg
    reg = json.loads((BUILD / "drawings" / "register.json").read_text())
    live = [d for d in reg["drawings"] if d.get("status") != "RETIRED"]
    for d in live:
        n = d["number"]
        for ext in ("pdf", "svg"):
            _copy(BUILD / "drawings" / f"{n}.{ext}", SITE / "public" / "downloads" / "drawings" / f"{n}.{ext}")
        _copy(BUILD / "drawings" / f"{n}.png", SITE / "public" / "drawings" / f"{n}.png")
        cairosvg.svg2png(url=str(BUILD / "drawings" / f"{n}.svg"),
                         write_to=str(SITE / "public" / "drawings" / f"{n}-preview.png"), output_width=1754)

    # the decision record, from docs/decisions.md, led by the decisions as they stand and the open choices
    decisions_page()

    # the tow vehicle page (URL /tow-vehicle/) and the bike box's parts list
    n_parts = tow_vehicle_page()
    box = box_parts()
    # the trailer's priced parts list, the services' budgets, and the whole project's cost on the home page
    trailer = trailer_parts()
    from .services import services
    (GEN / "services.json").write_text(json.dumps(services(), indent=1, default=str))
    (GEN / "project.json").write_text(json.dumps(project_costs(box["totals"]), indent=1))

    # research reports as pages (copied, with the first heading moved into the title)
    for old in (DOCS / "research").glob("*.md"):
        old.unlink()
    for fname, title, order in RESEARCH:
        text = (ROOT / "research" / fname).read_text(encoding="utf-8")
        text = re.sub(r"\A#\s+[^\n]*\n", "", text, count=1)
        # links between reports point at the .md files in the repository; on the site they go to the report's page
        text = re.sub(r"\]\((\d\d-[a-z0-9-]+)\.md\)", r"](../\1/)", text)
        # the YAML files beside a report are in the repository only, so name them instead of linking
        text = re.sub(r"\[[^\]]+\]\((\d\d-[a-z0-9-]+\.yaml)\)", r"`research/\1`", text)
        archived = ("Archived (decision H9): the record from before the LandCruiser 79 plan, kept as written. Where it differs "
                    "from the Truck, Bike box and Trailer pages, those pages are current.\n\n" if order <= 11 else "")
        body = (f"---\ntitle: '{title}'\nsidebar:\n  order: {order}\n---\n\n" + archived +
                f"Research report {fname[:2]}, copied from `research/{fname}` apart from its first heading.\n\n"
                + text)
        (DOCS / "research" / fname).write_text(body, encoding="utf-8")
    research_index()
    print(f"site data written: {len(RESEARCH)} research pages, {len(live)} live drawings "
          f"({len(reg['drawings']) - len(live)} retired), tow vehicle page with {n_parts} parts, box parts list with {len(box['lines'])} lines, "
          f"trailer parts list with {len(trailer['lines'])} lines")


if __name__ == "__main__":
    main()
