#!/usr/bin/env python3
"""Pobiera plan z wme.amw.gdynia.pl (Plansoft), odczytuje tabelę i generuje stronę HTML.
Użycie:  python build_plan.py --out site/index.html            (pobiera z internetu)
         python build_plan.py --src plan.html --out out.html   (z zapisanego pliku)"""
import argparse, datetime as dt, json, math, re, sys, time, urllib.request
from pathlib import Path
from bs4 import BeautifulSoup

URL = "https://www.wme.amw.gdynia.pl/xml/245IC_.htm"
DAYS = ["pon.", "wt.", "śr.", "czw.", "pt."]
ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12}
DATE_RE = re.compile(r"(\d\d) (I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII)")
norm = lambda td: re.sub(r"\s+", " ", td.get_text(" ", strip=True))

def load(src):
    if re.match(r"https?://", src):
        last = None
        for i in range(3):                                   # 3 próby, bo serwery uczelni bywają kapryśne
            try:
                req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0 plan-builder"})
                raw = urllib.request.urlopen(req, timeout=30).read(); break
            except Exception as e:
                last = e; time.sleep(5 * (i + 1))
        else:
            sys.exit(f"Nie udało się pobrać planu: {last}")
    else:
        raw = Path(src).read_bytes()
    for enc in ("utf-8", "cp1250"):
        try: return raw.decode(enc)
        except UnicodeDecodeError: pass
    return raw.decode("utf-8", "replace")

def span(td, name):
    try: return max(1, int(td.get(name, 1)))
    except (TypeError, ValueError): return 1

def grid(soup):
    tables = [t for t in soup.find_all("table") if not t.find_parent("table")]
    table = max(tables, key=lambda t: len(t.find_all("td")), default=None)
    if table is None: sys.exit("Na stronie nie ma tabeli z planem.")
    occ, cells = set(), []
    for r, tr in enumerate(table.find_all("tr")):
        c = 0
        for td in tr.find_all(["td", "th"], recursive=False):
            while (r, c) in occ: c += 1
            rs, cs = span(td, "rowspan"), span(td, "colspan")
            for dr in range(rs):
                for dc in range(cs): occ.add((r + dr, c + dc))
            cells.append(dict(r=r, c=c, rs=rs, cs=cs, td=td)); c += cs
    return table, cells

def pretty(name):  # "dr hab. inż. ŻAK Andrzej" -> "dr hab. inż. Andrzej Żak"
    tok = name.split(); i = next((k for k, t in enumerate(tok) if t.isupper()), None)
    if i is None or i + 1 >= len(tok): return name
    fam = "-".join(p.capitalize() for p in tok[i].split("-"))
    return " ".join(tok[:i] + [" ".join(tok[i + 1:]), fam])

def parts(td):  # kolejne linie komórki; każdy fragment tekstu osobno, białe znaki wewnątrz sklejone
    return [re.sub(r"\s+", " ", s).strip() for s in td.stripped_strings]

def iso_dates(labels, weekday, ref):
    """['28 IX', ...] -> ['2026-09-28', ...]; rok dobrany tak, by pierwszy dzień wypadał we właściwy dzień tygodnia."""
    d0, m0 = int(labels[0][:2]), ROMAN[labels[0][3:]]
    cand = []
    for y in (ref.year - 1, ref.year, ref.year + 1):
        try: x = dt.date(y, m0, d0)
        except ValueError: continue
        if x.weekday() == weekday: cand.append(x)
    if not cand: sys.exit(f"Data {labels[0]} nie pasuje do dnia tygodnia – zmienił się układ strony?")
    cur = min(cand, key=lambda x: abs((x - ref).days)); out = []; pm = m0
    for s in labels:
        d, m = int(s[:2]), ROMAN[s[3:]]
        if m < pm: cur = cur.replace(year=cur.year + 1)
        pm = m
        out.append(cur.replace(month=m, day=d).isoformat())
    return out

def extract(html):
    soup = BeautifulSoup(html, "lxml"); table, cells = grid(soup)
    um = re.search(r"Data aktualizacji:\s*(\d\d)\.(\d\d)\.(\d{4}) (\d\d:\d\d)", html)
    ref = dt.date(int(um.group(3)), int(um.group(2)), int(um.group(1))) if um else dt.date.today()
    upd = f"{um.group(1)}.{um.group(2)}.{um.group(3)} {um.group(4)}" if um else "brak daty"
    head = [re.sub(r"\s+", " ", s).strip() for s in reversed(list(table.find_all_previous(string=True)))
            if type(s).__name__ == "NavigableString" and s.parent.name not in ("script", "style", "title") and s.strip()]
    head = [h for h in head if h][:3]
    group = (head[0] if head else "plan").rstrip("_ ")
    meta = dict(h1=f"Plan zajęć {group}", sub=" · ".join(head[1:]) if len(head) > 1 else "", dates=[None] * 5, nr=[0] * 5, upd=upd)
    events = []
    for dc in cells:
        if dc["c"] == 0 and norm(dc["td"]) in DAYS:
            d, r0, nr = DAYS.index(norm(dc["td"])), dc["r"], dc["rs"] - 1
            hdr = sorted((x for x in cells if x["r"] == r0 and DATE_RE.fullmatch(norm(x["td"]))), key=lambda x: x["c"])
            if not hdr: continue
            wcols = [x["c"] for x in hdr]
            meta["dates"][d] = iso_dates([norm(x["td"]) for x in hdr], d, ref); meta["nr"][d] = nr
            for x in cells:
                if not (r0 < x["r"] <= r0 + nr and x["c"] >= 3 and x["td"].find("b")): continue
                weeks = [i for i, wc in enumerate(wcols) if x["c"] <= wc < x["c"] + x["cs"]]
                if not weeks: continue
                code = norm(x["td"].find("b"))
                p = [q for q in parts(x["td"]) if q]
                p = p[1:] + ["", "", "", ""] if p and p[0] == code else p + ["", "", "", ""]   # pomiń linię z kodem
                who, room, grp = p[0], p[1], p[2]
                if code.startswith("SPOTKANIE"): code, who, room, grp = "SPOTKANIE", "", p[0], p[1]
                events.append([d, weeks[0], weeks[-1], x["r"] - r0, x["r"] - r0 + x["rs"] - 1, code, who, room, grp])
    if not events or any(v is None for v in meta["dates"]) or any(n < 1 for n in meta["nr"]):
        sys.exit("Nie znaleziono zajęć albo dni tygodnia – zmienił się układ strony?")
    lc = max(x["c"] for x in cells) - 1                     # kolumna z legendą po prawej (kody), obok niej nazwy
    def partner(x):
        return next((y for y in cells if y["c"] == x["c"] + 1 and y["r"] <= x["r"] < y["r"] + y["rs"] and norm(y["td"])), None)
    names, subj = {}, {}
    for x in cells:
        if x["c"] != lc: continue
        t, y = norm(x["td"]), partner(x)
        m = re.match(r"^(\S+) (?:lab|wy|pr|ćw|ćw\.|ćw\.) \d+$", t)
        bg = re.search(r"background-color:\s*(#[0-9A-Fa-f]{3,6})", x["td"].get("style", "") or "")
        if m and y: names[m.group(1)] = pretty(norm(y["td"]))
        elif bg and y and re.fullmatch(r"\S+", t): subj[t] = dict(n=norm(y["td"]), c=bg.group(1))
    meta["names"], meta["subj"] = names, subj
    return events, meta

LESSONS = ["08:10", "09:00", "09:55", "10:45", "11:40", "12:30", "13:25", "14:15", "15:10", "16:05", "16:55", "17:45", "18:35", "19:25", "20:10"]
_m = lambda s: int(s.split(":")[0]) * 60 + int(s.split(":")[1])

def rowpos(t):
    """Godzina -> położenie w siatce (0 = początek 1. lekcji, 12 = koniec 12.); wiersz i trwa od początku lekcji i do początku lekcji i+1."""
    x, st = _m(t), [_m(v) for v in LESSONS]
    if x <= st[0]: return 0.0
    if x >= st[-1]: return float(len(st) - 1)
    i = max(k for k in range(len(st) - 1) if st[k] <= x)
    return i + (x - st[i]) / (st[i + 1] - st[i])

def apply_overrides(events, meta, path):
    """Ręczne korekty z overrides.json: "remove" (odwołane zajęcia danego dnia) i "add" (nowe/przeniesione zajęcia)."""
    if not path.exists(): return events
    def bad(msg):  # prawdziwy błąd w korektach: do logu i na czerwony pasek na stronie
        print("UWAGA: " + msg); meta.setdefault("warn", []).append(msg)
    try:
        ov = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        bad(f"Błąd w overrides.json (linia {e.lineno}, kolumna {e.colno}): {e.msg}. Korekty NIE zostały zastosowane. "
            "Najczęstsza przyczyna: przecinek po ostatnim wpisie na liście albo brak przecinka między wpisami.")
        return events
    where = {iso: (d, w) for d, row in enumerate(meta["dates"]) for w, iso in enumerate(row)}
    def dates_in(v):  # -> (lista dat, czy_podane_pojedynczo)
        out, explicit = [], True
        for t in (v if isinstance(v, list) else [v]):
            t = str(t).strip()
            if re.fullmatch(r"\d{4}-\d{2}", t): out += [k for k in sorted(where) if k.startswith(t)]; explicit = False        # cały miesiąc
            elif re.fullmatch(r"\d{4}-\d{2}-\d{2}\s*\.\.\s*\d{4}-\d{2}-\d{2}", t):                                 # zakres dat
                lo, hi = re.findall(r"\d{4}-\d{2}-\d{2}", t); out += [k for k in sorted(where) if lo <= k <= hi]; explicit = False
            else: out += re.findall(r"\d{4}-\d{2}-\d{2}", t)
        return out, explicit
    def same(ec, code):  # kod z planu uczelni bywa skrócony ("Bsp1(" zamiast "Bsp1(lab)"): zgodność = jeden jest początkiem drugiego
        a, b = ec.lower(), code.lower()
        return len(a) >= 3 and (a.startswith(b) or b.startswith(a))
    crosses, log = [], []   # log = raport "co zrobiła każda korekta" (pokazywany pod planem)
    def canon(code):  # "Bsp(wy)" -> "Bsp1(wy)": dopasuj kod do tego, który naprawdę jest w planie (bez względu na cyfrę)
        base, sep, rest = code.partition("(")
        keys = set(meta["subj"]) | {e[5].split("(")[0] for e in events}
        strip = lambda x: x.rstrip("0123456789").lower()      # wielkość liter i cyfra na końcu nie mają znaczenia
        hit = [k for k in keys if k.lower() == base.lower()] or [k for k in keys if strip(k) == strip(base)]
        if len(hit) == 1: return hit[0] + sep + rest
        bad(f"kod {code} nie występuje w planie – blok będzie bez koloru"); return code
    for r in ov.get("remove", []):
        code = canon(r["code"]); ds, explicit = dates_in(r["dates"]); nday = 0
        if not ds: bad(f"brak poprawnych dat (RRRR-MM-DD) w wpisie usuwającym {r['code']}")
        for iso in ds:
            if iso not in where: bad(f"data {iso} jest spoza planu – pomijam usunięcie"); continue
            d, w = where[iso]; out = []; hit = False; rows = []; short = False
            for e in events:
                if e[0] == d and e[1] <= w <= e[2] and same(e[5], code) and (not r.get("hours") or e[3] <= r["hours"][1] and e[4] >= r["hours"][0]):
                    hit = True; rows.append(f"{e[3]}–{e[4]}"); short = short or not e[5].lower().startswith(code.lower()) and e[5]
                    crosses.append([e[0], w, w, e[3], e[4], e[5], e[6], e[7], e[8], r.get("note") or "Odwołane", None, None, None, 1])
                    if e[1] <= w - 1: out.append(e[:2] + [w - 1] + e[3:])
                    if w + 1 <= e[2]: out.append([e[0], w + 1] + e[2:])
                else: out.append(e)
            events = out
            if hit: nday += 1
            if hit and explicit: log.append(f"✓ usunięto {iso} {code} (godz. {', '.join(rows)})" + (f" – uwaga: uczelnia skróciła kod do „{short}”, dopasowano po początku" if short else ""))
            if not hit and explicit:
                print(f"UWAGA: {iso} {code} – nie ma takich zajęć w planie (już usunięte przez uczelnię?)")
                log.append(f"✗ {iso} {code}: w planie uczelni nie ma takich zajęć (inny kod lub godziny?)")
        if not explicit: log.append(f"✓ {code}: usunięto zajęcia w {nday} dniach ({', '.join(map(str, r['dates']))})")
    for a in ov.get("add", []):
        ds, _ = dates_in(a["date"])
        if not ds or ds[0] not in where: bad(f"data {a['date']} jest spoza planu – pomijam dodanie"); continue
        code = canon(a["code"]); d, w = where[ds[0]]; extra = []; exam = bool(a.get("exam"))
        if exam and not a.get("time") and not a.get("hours"):   # egzamin bez godzin: oznacz tylko dzień (fioletowa data w nagłówku)
            meta.setdefault("exams", []).append({"d": ds[0], "code": code, "note": a.get("note", "Egzamin")})
            log.append(f"✓ oznaczono dzień egzaminu {ds[0]} {code}"); continue
        if a.get("time"):                                   # niestandardowe godziny, np. ["13:15", "15:30"]
            tm = [x.strip() for x in a["time"]]
            if len(tm) != 2 or not all(re.fullmatch(r"\d{1,2}:\d{2}", x) for x in tm) or _m(tm[0]) >= _m(tm[1]):
                bad(f"zły zapis godzin {a['time']} (ma być [\"13:15\", \"15:30\"]) – pomijam wpis"); continue
            top, bot = rowpos(tm[0]), rowpos(tm[1])
            r1, r2 = int(top) + 1, max(int(top) + 1, math.ceil(bot - 1e-9))
            extra = [round(top - int(top), 3), round(bot - top, 3), f"{tm[0]}–{tm[1]}"]
        else:
            r1, r2 = a["hours"]
        clash = [e for e in events if e[0] == d and e[1] <= w <= e[2] and e[3] <= r2 and e[4] >= r1]
        if not exam and any(same(e[5], code) for e in clash):
            print(f"INFO: {ds[0]} {code} – uczelnia już ma takie zajęcia w tym terminie, pomijam korektę")
            log.append(f"• {ds[0]} {code}: pominięto dodanie – uczelnia już ma takie zajęcia w tym terminie"); continue
        if clash: print(f"UWAGA: {ds[0]} godz. {r1}-{r2} nakłada się na: {[e[5] for e in clash]}")
        ev = [d, w, w, r1, r2, code, a.get("who", ""), a.get("room", ""), a.get("grp", ""), a.get("note", "Egzamin" if exam else "Zmiana ręczna")] + extra
        if exam:                                            # znacznik egzaminu na pozycji 14 (fioletowy wzór) + oznaczenie daty w nagłówku
            ev += [None] * (14 - len(ev)) + [1]
            meta.setdefault("exams", []).append({"d": ds[0], "code": code, "note": a.get("note", "Egzamin")})
        events.append(ev)
        log.append(f"✓ dodano {'egzamin' if exam else 'zajęcia'} {ds[0]} {code} (godz. {r1}–{r2})")
    for l in log: print(l)                      # raport zawsze w logu Actions; na stronie tylko gdy w overrides.json jest "debug": true
    if ov.get("debug"): meta["log"] = log
    return crosses + events        # krzyżyki (odwołane zajęcia) rysowane jako pierwsze, pod nowymi blokami

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--src", default=URL); ap.add_argument("--out", required=True)
    a = ap.parse_args()
    ev, meta = extract(load(a.src))
    ev = apply_overrides(ev, meta, Path(__file__).parent / "overrides.json")
    for line in meta.pop("log", []): print(line)          # raport korekt tylko w logu Actions, nie na stronie
    t = (Path(__file__).parent / "template.html").read_text(encoding="utf-8")
    dump = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    t = t.replace("__EVENTS__", dump(ev)).replace("__META__", dump(meta)).replace("__UPD__", meta["upd"])
    Path(a.out).parent.mkdir(parents=True, exist_ok=True); Path(a.out).write_text(t, encoding="utf-8")
    print(f"OK: {len(ev)} zajęć, stan planu: {meta['upd']} -> {a.out}")

if __name__ == "__main__": main()
