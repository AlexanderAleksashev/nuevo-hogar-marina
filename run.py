"""Hourly run: collect listings, filter + score them, save data, email what's new.

Usage:  python finder/run.py            (normal run)
        python finder/run.py --no-email (just refresh the data)
"""
import hashlib, json, os, re, smtplib, sys, time
from datetime import datetime, timezone
from email.mime.text import MIMEText
from pathlib import Path
from urllib.parse import urljoin

import requests, yaml
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load((ROOT / "config.yaml").read_text())
DATA = ROOT / "site" / "listings.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

FEATURES = {
    "garage": r"garaje|parking|plaza de aparcamiento",
    "pool": r"piscina",
    "pets": r"(se )?admite[n]? mascotas|mascotas (permitidas|bienvenidas)|pet[- ]friendly",
    "no_pets": r"no se (admiten|aceptan) mascotas|sin mascotas",
    "seasonal": r"temporada|temporal|transitorio",
    "two_bathrooms": r"2 baños|dos baños",
    "lift": r"ascensor",
    "terrace": r"terraza",
    "storage": r"trastero",
    "gated": r"urbanizaci[oó]n( cerrada| privada)?",
    "doorman": r"portero|conserje|porter[ií]a",
    "private": r"particular|sin agencias?|no agencias|due[ñn]o directo|de propietario|sin comisi[oó]n",
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def num(pattern, text):
    m = re.search(pattern, text, re.I)
    return int(m.group(1).replace(".", "")) if m else None


def parse_text(text):
    t = " ".join(text.split())
    feats = {k: bool(re.search(p, t, re.I)) for k, p in FEATURES.items()}
    if feats["no_pets"]:
        feats["pets"] = False
    low = t.lower()
    furnished = ("semi" if re.search(r"semi ?amueblad", low) else "no" if re.search(r"sin amueblar|sin muebles", low)
                 else "yes" if re.search(r"amueblad|con muebles", low) else "?")
    company = re.search(r"vivenio|testa homes|avalon|greystar|nestar|ten brinke|culmia|habitat|vpp?l", low)
    seller_type = "private" if feats["private"] else "company" if company else "agency" if re.search(
        r"inmobiliaria|agencia|redpiso|tecnocasa|alquiler seguro|vohome|engel|housfy|clikalia|servicheck|presenta", low) else "unknown"
    return {
        "baths": num(r"(\d)\s?ba[ñn]os?", t) or (2 if feats["two_bathrooms"] else 1),
        "furnished": furnished, "seller_type": seller_type, "seller": "",
        "price": num(r"(\d{1,2}\.?\d{3})\s?€", t),
        "bedrooms": num(r"(\d)\s?(?:hab|dorm|bed)", t),
        "m2": num(r"(\d{2,3})\s?m(?:²|2)", t),
        "features": feats,
    }


# ---------- sources ----------
def scrape(src):
    """Generic: open a results page, find links to listings, read the card around each."""
    out = []
    try:
        r = requests.get(src["url"], headers={"User-Agent": UA, "Accept-Language": "es-ES"}, timeout=25)
        if r.status_code != 200:
            print(f"  {src['name']}: HTTP {r.status_code} (site may block scripts; AI pass covers it)")
            return out
    except Exception as e:
        print(f"  {src['name']}: {e}")
        return out
    soup = BeautifulSoup(r.text, "html.parser")
    seen = set()
    for a in soup.find_all("a", href=True):
        href = urljoin(src["url"], a["href"].split("?")[0])
        if src["link_pattern"] not in href or href in seen:
            continue
        seen.add(href)
        card = a
        for _ in range(6):  # climb to the listing card
            par = card.parent
            if par is None or len({x["href"] for x in par.find_all("a", href=True)
                                   if src["link_pattern"] in x["href"]}) > 1:
                break
            card = par
        text = card.get_text(" ", strip=True)
        img = card.find("img")
        photo = None
        if img:
            photo = img.get("data-src") or img.get("data-ondemand-img") or img.get("src")
            if photo and photo.startswith("data:"):
                photo = None
        item = parse_text(text)
        item.update(title=(a.get_text(" ", strip=True) or text[:90])[:120], url=href,
                    source=src["name"], photos=[urljoin(href, photo)] if photo else [],
                    description=text[:400])
        out.append(item)
    print(f"  {src['name']}: {len(out)} cards")
    return out


def ai_search(existing):
    """Ask Claude (with web search) for fresh listings. Needs ANTHROPIC_API_KEY."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    cfg = CFG.get("ai_search") or {}
    if not key:
        return []
    if datetime.now().hour % int(cfg.get("every_hours", 3)):
        return []
    s = CFG["search"]
    prompt = (
        "Find long-term rental flats in Madrid currently listed on idealista, fotocasa, "
        f"habitaclia, pisos.com, yaencontre, enalquiler or wallapop. Areas: {', '.join(a for v in CFG['regions'].values() for a in v)}. "
        f"At least {s['min_bedrooms']} bedrooms, max {s['max_price']} EUR/month, must have: "
        f"{', '.join(s['must_have'])}. Prefer a gated complex with a pool. Skip seasonal contracts. "
        "Return ONLY a JSON array, each item: {title,url,price,bedrooms,m2,source,description}. "
        "url must be the direct listing page. Max 15 items."
    )
    try:
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=180, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": cfg.get("model", "claude-haiku-5-5"), "max_tokens": 4000,
                  "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": int(cfg.get("max_searches", 4))}],
                  "messages": [{"role": "user", "content": prompt}]})
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        items = json.loads(text[text.index("["): text.rindex("]") + 1])
    except Exception as e:
        print(f"  AI search failed: {e}")
        return []
    out = []
    for it in items:
        base = parse_text(f"{it.get('description','')} {it.get('title','')}")
        base.update({k: it[k] for k in ("price", "bedrooms", "m2") if it.get(k)})
        base.update(title=it.get("title", "")[:120], url=it.get("url", ""), photos=[],
                    source=f"{it.get('source','web')} (AI)", description=it.get("description", "")[:400])
        out.append(base)
    print(f"  AI search: {len(out)} items")
    return out


def enrich(it):
    """Open the listing itself to grab real photos (og:image + gallery images)."""
    if it.get("photos") and len(it["photos"]) > 2:
        return it
    try:
        r = requests.get(it["url"], headers={"User-Agent": UA, "Accept-Language": "es-ES"}, timeout=20)
        if r.status_code != 200:
            return it
        soup = BeautifulSoup(r.text, "html.parser")
        pics = [m["content"] for m in soup.find_all("meta", property=re.compile("og:image")) if m.get("content")]
        for tag in soup.find_all("script", type="application/ld+json"):
            pics += re.findall(r'"(https?://[^"]+\.(?:jpe?g|webp|png))"', tag.text)
        for img in soup.find_all("img"):
            src = img.get("data-src") or img.get("src") or ""
            if re.search(r"\.(jpe?g|webp)", src) and not re.search(r"logo|icon|avatar|sprite", src):
                pics.append(urljoin(it["url"], src))
        seen, out = set(), []
        for u in pics + it.get("photos", []):
            if u not in seen:
                seen.add(u); out.append(u)
        it["photos"] = out[:8]
        text = soup.get_text(" ", strip=True)[:6000]
        more = parse_text(text)["features"]
        for k, v in more.items():
            it["features"][k] = it["features"].get(k) or v
    except Exception:
        pass
    return it


def zone_of(it):
    t = f"{it.get('title','')} {it.get('description','')} {it.get('url','')}".lower()
    for region, areas in CFG["regions"].items():
        for z in areas:
            if z.lower() in t:
                return region, z
    return "Madrid", "Madrid"


def fingerprint(it):
    """Same flat on two portals → same fingerprint (street words + price + size)."""
    street = re.sub(r"[^a-z0-9 ]", "", (it.get("title") or "").lower())
    street = " ".join(w for w in street.split() if len(w) > 3 and w not in
                      {"piso", "alquiler", "calle", "avenida", "madrid", "vallecas", "planta", "atico"})[:40]
    m2 = round((it.get("m2") or 0) / 5) * 5
    return f"{street}|{it.get('price')}|{m2}"


# ---------- judge ----------
def score(it):
    s, f, cfg = 50, it["features"], CFG["search"]
    notes, warn = [], []
    p = it.get("price")
    if p:
        s += max(-30, min(25, (cfg["target_price"] - p) / 10))
        if p > cfg["max_price"]:
            warn.append(f"Over budget (€{p - cfg['max_price']} more)")
    else:
        warn.append("Price not shown")
    for k, pts, label in [("garage", 12, "Garage"), ("pool", 10, "Pool"), ("gated", 6, "Gated complex"),
                          ("two_bathrooms", 6, "2 bathrooms"), ("lift", 3, "Lift"),
                          ("storage", 3, "Storage room"), ("doorman", 3, "Doorman"), ("terrace", 3, "Terrace")]:
        if f.get(k):
            s += pts
            notes.append(label)
    if f.get("pets"):
        s += 8; notes.append("Pets OK")
    if f.get("private"):
        s += 6; notes.append("No agency")
    if f.get("no_pets"):
        warn.append("Says no pets")
    if f.get("seasonal"):
        s -= 25; warn.append("Seasonal contract (weaker protection)")
    if (it.get("m2") or 0) >= 75:
        s += 5
    it["score"] = int(max(0, min(100, s)))
    it["good"], it["warnings"] = notes, warn
    return it


def keep(it):
    cfg, f = CFG["search"], it["features"]
    if it.get("bedrooms") and it["bedrooms"] < cfg["min_bedrooms"]:
        return False
    if it.get("price") and it["price"] > cfg["max_price"] * 1.15:
        return False
    if cfg.get("hide_seasonal") and f.get("seasonal"):
        return False
    if cfg.get("pets_mode") == "required" and not f.get("pets"):
        return False
    return all(f.get(m) for m in cfg.get("must_have", []))


def uid(it):
    key = it["url"] or f"{it['title']}{it.get('price')}"
    return hashlib.sha1(key.encode()).hexdigest()[:12]


# ---------- email ----------
JOKES = ["Tu robot ha trabajado mientras tú vivías tu vida. 🤖☕",
         "El gato ya ha elegido su ventana favorita. 🐈", "Menos scroll, más paella. 🥘"]


def email(new, site_url):
    host, user, pw, to = (os.environ.get(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS", "EMAIL_TO"))
    if not (user and pw and to) or not new:
        return False
    new = sorted(new, key=lambda i: -i["score"])
    rows = "".join(
        f"<tr><td style='padding:8px 0;width:110px'>"
        + (f"<img src='{i['photos'][0]}' width='100' style='border-radius:10px'>" if i.get("photos") else "🏠")
        + f"</td><td style='padding:8px 10px'><b style='font-size:18px'>€{i.get('price','?')}</b> · {i.get('m2','?')} m² · "
        f"{i['score']}% encaje<br><a href='{i['url']}' style='color:#2556d8'>{i['title']}</a><br>"
        f"<small>{', '.join(i['good'])} · {i['source']}</small></td></tr>" for i in new[:12])
    joke = JOKES[datetime.now().hour % len(JOKES)]
    msg = MIMEText(f"<div style='font-family:sans-serif;max-width:560px'><h2>¡Hola Marina! 🏠 {len(new)} piso(s) nuevo(s)</h2>"
                   f"<p>{joke}</p><table>{rows}</table>"
                   f"<p><a href='{site_url}' style='background:#2556d8;color:#fff;padding:12px 18px;border-radius:10px;"
                   f"text-decoration:none;font-weight:bold'>Abrir mis pisos</a></p>"
                   f"<p style='color:#888;font-size:12px'>Con cariño, tu robot buscapisos (de parte de Alex 💛)</p></div>", "html")
    msg["Subject"] = f"🏠 {len(new)} piso(s) nuevo(s) para ti — desde €{min(i.get('price') or 9999 for i in new)}"
    msg["From"], msg["To"] = user, to
    with smtplib.SMTP_SSL(host or "smtp.gmail.com", 465) as s:
        s.login(user, pw)
        s.sendmail(user, to.split(","), msg.as_string())
    print(f"  emailed {len(new)} new")
    return True


def main():
    db = json.loads(DATA.read_text()) if DATA.exists() else {"listings": []}
    known = {l["id"]: l for l in db["listings"]}
    found, log = [], db.get("log", [])
    for src in CFG["sources"]:
        got = scrape(src)
        found += got
        time.sleep(3)
    by = {}
    for g in found:
        by[g["source"]] = by.get(g["source"], 0) + 1
    found += ai_search(known)

    new = []
    prints = {fingerprint(l): l for l in known.values()}
    for it in found:
        if not it.get("url"):
            continue
        it = score(it)
        if not keep(it):
            continue
        i, fp = uid(it), fingerprint(it)
        twin = known.get(i) or prints.get(fp)
        if twin:  # duplicate: same listing again, or same flat on another portal
            twin.update(last_seen=now(), price=it.get("price") or twin.get("price"))
            if it["source"] != twin["source"]:
                twin.setdefault("also_on", [])
                if it["source"] not in [a["source"] for a in twin["also_on"]]:
                    twin["also_on"].append({"source": it["source"], "url": it["url"]})
            continue
        it = score(enrich(it))
        reg, zn = zone_of(it)
        it.update(id=i, region=reg, zone=zn, first_seen=now(), last_seen=now(), status="new")
        known[i] = prints[fp] = it
        new.append(it)
        time.sleep(1)

    # anything unseen for 3 days is probably rented
    cutoff = time.time() - 3 * 86400
    for l in known.values():
        if l.get("pinned"):
            continue
        if datetime.fromisoformat(l["last_seen"]).timestamp() < cutoff:
            l["status"] = "gone"
        elif l["status"] == "new" and l not in new:
            l["status"] = "active"

    listings = sorted(known.values(), key=lambda l: (l["status"] == "gone", -l["score"]))
    names = ", ".join(f"{k} ({v})" for k, v in by.items()) or "—"
    log = ([{"t": now(), "es": f"Revisados los portales: {names}. {len(new)} nuevos.",
             "en": f"Checked the sites: {names}. {len(new)} new."}] + log)[:30]
    # email digest: collect new flats, send at most every N hours
    pending = db.get("pending", []) + [n["id"] for n in new]
    last = db.get("last_email", "2000-01-01T00:00:00+00:00")
    every = CFG.get("notify", {}).get("every_hours", 3) * 3600
    if pending and "--no-email" not in sys.argv and time.time() - datetime.fromisoformat(last).timestamp() >= every:
        items = [known[p] for p in pending if p in known and known[p]["status"] != "gone"]
        if email(items, os.environ.get("SITE_URL", "")):
            pending, last = [], now()
    DATA.write_text(json.dumps({"updated": now(), "area_eur_m2": db.get("area_eur_m2", 17.3),
                                "notify_hours": CFG.get("notify", {}).get("every_hours", 3),
                                "log": log, "pending": pending, "last_email": last, "listings": listings},
                               ensure_ascii=False, indent=1))
    print(f"Done: {len(new)} new, {len(listings)} total, {len(pending)} waiting for the next email")


if __name__ == "__main__":
    main()
