#!/usr/bin/env python3
"""Gera data.json do painel "Bitcoin em reais" (RR INTEGRA).

Fontes:
  Bitstamp API  - OHLC diario BTC/USD (candle UTC)
  BCB SGS 1     - PTAX venda (R$/US$)
  BCB SGS 11    - Taxa Selic diaria (% a.d.), referencia do Tesouro Selic
  BCB SGS 433   - IPCA mensal (%)

Uso: python3 update_data.py [saida.json] [data.json anterior, usado se o BCB estiver fora do ar]
Somente biblioteca padrao. Janela movel: ultimos 10 anos ate "ontem" (fuso America/Sao_Paulo).
"""
import json, math, os, ssl, sys, time, urllib.request
from datetime import date, datetime, timedelta, timezone

OUT = sys.argv[1] if len(sys.argv) > 1 else "data.json"
BRT = timezone(timedelta(hours=-3))
TODAY = datetime.now(BRT).date()
YEST = TODAY - timedelta(days=1)

def ctx():
    for p in (os.environ.get("SSL_CERT_FILE"), os.path.expanduser("~/.ccr/ca-bundle.crt")):
        if p and os.path.exists(p):
            return ssl.create_default_context(cafile=p)
    return ssl.create_default_context()
CTX = ctx()

def get(url, tries=4):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "rr-integra-btc/1.0"})
            with urllib.request.urlopen(req, timeout=40, context=CTX) as r:
                return json.loads(r.read().decode())
        except Exception as e:
            if k == tries - 1:
                raise
            time.sleep(3 * (k + 1))

def sgs(serie, d0, d1):
    out = {}
    a = d0
    while a <= d1:
        b = min(d1, date(a.year + 5, a.month, 1) - timedelta(days=1))
        url = ("https://api.bcb.gov.br/dados/serie/bcdata.sgs.%d/dados?formato=json&dataInicial=%s&dataFinal=%s"
               % (serie, a.strftime("%d/%m/%Y"), b.strftime("%d/%m/%Y")))
        rows = get(url)
        if isinstance(rows, list):
            for r in rows:
                out[datetime.strptime(r["data"], "%d/%m/%Y").date()] = float(r["valor"])
        a = b + timedelta(days=1)
    return out

# ---------------------------------------------------------------- janela
END = YEST
START = date(END.year - 10, END.month, END.day) + timedelta(days=1)
days = [START + timedelta(days=k) for k in range((END - START).days + 1)]
N = len(days)

# ---------------------------------------------------------------- Bitstamp
ohlc = {}
t = int(datetime(START.year, START.month, START.day, tzinfo=timezone.utc).timestamp()) - 5 * 86400
while True:
    j = get("https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=86400&limit=1000&start=%d" % t)
    rows = j["data"]["ohlc"]
    if not rows:
        break
    for c in rows:
        d = datetime.fromtimestamp(int(c["timestamp"]), timezone.utc).date()
        ohlc[d] = tuple(float(c[k]) for k in ("open", "high", "low", "close"))
    last_t = int(rows[-1]["timestamp"])
    if len(rows) < 1000 or last_t + 86400 > time.time():
        break
    t = last_t + 86400

# ---------------------------------------------------------------- BCB
def from_previous(path):
    """Se a API do BCB estiver fora do ar, reconstroi PTAX, Selic e IPCA a partir do data.json anterior."""
    p = json.load(open(path))
    pst = date.fromisoformat(p["meta"]["inicio"])
    pd_ = lambda k: pst + timedelta(days=k)
    pt = {pd_(k): v for k, v in enumerate(p["fx"])}
    se = {}
    for k in range(len(p["s"]) - 1):
        r = (p["s"][k + 1] / p["s"][k] - 1) * 100
        if r > 0: se[pd_(k)] = r
    ip = {}
    ly, lm = map(int, p["meta"]["ipca_ultimo"].split("-"))
    for k, d in enumerate(pd_(j) for j in range(len(p["i"]))):
        if d.day != 1: continue
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        j = (nxt - pst).days
        if j < len(p["i"]) and (d.year, d.month) <= (ly, lm):
            ip[(d.year, d.month)] = (p["i"][j] / p["i"][k] - 1) * 100
    return pt, se, ip

BCB_FALLBACK = False
try:
    ptax = sgs(1, START - timedelta(days=20), END)
    selic = sgs(11, START - timedelta(days=20), END)
    ipca_rows = get("https://api.bcb.gov.br/dados/serie/bcdata.sgs.433/dados?formato=json&dataInicial=01/%02d/%d&dataFinal=%s"
                    % (START.month, START.year - 1, END.strftime("%d/%m/%Y")))
    ipca = {}
    for r in ipca_rows:
        dd = datetime.strptime(r["data"], "%d/%m/%Y").date()
        ipca[(dd.year, dd.month)] = float(r["valor"])
except Exception as e:
    prev = sys.argv[2] if len(sys.argv) > 2 else OUT
    if not os.path.exists(prev):
        raise
    print("aviso: BCB indisponivel (%s); usando series do data.json anterior" % e)
    ptax, selic, ipca = from_previous(prev)
    BCB_FALLBACK = True

# ---------------------------------------------------------------- series diarias
def ffill(src, d, back=15):
    for k in range(back):
        v = src.get(d - timedelta(days=k))
        if v is not None:
            return v
    return None

O, H, L, C, Ou, Hu, Lu, Cu, FX = ([] for _ in range(9))
for d in days:
    c = ohlc.get(d)
    if c is None:
        c = ohlc.get(d - timedelta(days=1)) or (Cu[-1],) * 4
    fx = ffill(ptax, d, 30)
    O.append(c[0] * fx); H.append(c[1] * fx); L.append(c[2] * fx); C.append(c[3] * fx)
    Ou.append(c[0]); Hu.append(c[1]); Lu.append(c[2]); Cu.append(c[3]); FX.append(fx)

# Selic acumulada (indice = 1 no inicio). Dia util sem taxa publicada no fim da serie: usa a ultima taxa (estimado).
last_selic_rate = selic[max(selic)]
selic_last_date = max(selic)
S = [1.0]
selic_est = None
for k in range(N - 1):
    d = days[k]
    r = selic.get(d)
    if r is None and d > selic_last_date and d.weekday() < 5:
        r = last_selic_rate
        selic_est = selic_est or d.isoformat()
    S.append(S[-1] * (1 + (r or 0) / 100))

# IPCA pro rata die. Meses ainda nao divulgados: repete a ultima variacao (estimado).
last_m = max(ipca)
def ipca_p(y, m):
    return ipca.get((y, m), ipca[last_m])
I = []
base = None
cache = {}
def month_end_index(y, m):
    # indice acumulado ao fim do mes (y,m), relativo ao fim do mes anterior a START
    key = (y, m)
    if key in cache:
        return cache[key]
    sy, sm = (START.year, START.month - 1) if START.month > 1 else (START.year - 1, 12)
    if (y, m) == (sy, sm):
        v = 1.0
    else:
        py, pm = (y, m - 1) if m > 1 else (y - 1, 12)
        v = month_end_index(py, pm) * (1 + ipca_p(y, m) / 100)
    cache[key] = v
    return v
sys.setrecursionlimit(5000)
for d in days:
    py, pm = (d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12)
    dim = (date(d.year + (d.month == 12), d.month % 12 + 1, 1) - date(d.year, d.month, 1)).days
    I.append(month_end_index(py, pm) * (1 + ipca_p(d.year, d.month) / 100) ** ((d.day - 1) / dim))
ipca_est = None
if (END.year, END.month) > last_m:
    ny, nm = (last_m[0], last_m[1] + 1) if last_m[1] < 12 else (last_m[0] + 1, 1)
    ipca_est = "%04d-%02d" % (ny, nm)

# ---------------------------------------------------------------- zigzag (maxima/minima intradiarias)
ticks = []
for i in range(N):
    seq = [(H[i], i), (L[i], i)] if C[i] < O[i] else [(L[i], i), (H[i], i)]
    ticks += [(v, i) for v, i in seq]

def zigzag(th):
    piv = []
    trend = 0
    eh = el = ticks[0]
    for t in ticks[1:]:
        v = t[0]
        if trend == 0:
            if v > eh[0]: eh = t
            if v < el[0]: el = t
            if v >= el[0] * (1 + th): piv.append((el[1], "F", el[0])); trend = 1; eh = t
            elif v <= eh[0] * (1 - th): piv.append((eh[1], "T", eh[0])); trend = -1; el = t
        elif trend == 1:
            if v > eh[0]: eh = t
            elif v <= eh[0] * (1 - th): piv.append((eh[1], "T", eh[0])); trend = -1; el = t
        else:
            if v < el[0]: el = t
            elif v >= el[0] * (1 + th): piv.append((el[1], "F", el[0])); trend = 1; eh = t
    last = (eh[1], "T", eh[0]) if trend == 1 else (el[1], "F", el[0])
    return piv, last

W = 548
piv20, last20 = zigzag(0.20)
maj, lastM = zigzag(0.50)
major_idx = {p[0] for p in maj} | {lastM[0]}

pivots = []
allp = piv20 + [last20]
for k, (i, tp, v) in enumerate(allp):
    u = Hu[i] if tp == "T" else Lu[i]
    prev = allp[k - 1] if k else None
    vb = (v / prev[2] - 1) if prev else None
    pu = (Hu[prev[0]] if prev[1] == "T" else Lu[prev[0]]) if prev else None
    vu = (u / pu - 1) if prev else None
    dd = (i - prev[0]) if prev else None
    fl = []
    if k == len(allp) - 1: fl.append("aberto")
    if dd == 0: fl.append("mesmo_dia")
    if vb is not None and dd <= W and vb > 1: fl.append("alta100")
    if vb is not None and dd <= W and vb < -0.5: fl.append("queda50")
    if i in major_idx: fl.append("ciclo")
    pivots.append([i, tp, round(v, 2), round(u, 2), None if vb is None else round(vb, 5),
                   None if vu is None else round(vu, 5), dd, round(FX[i], 4), fl])

def best(i0, i1, up):
    bi = bj = None; br = None
    for i in range(i0, i1 + 1):
        for j in range(i + 1, min(i1, i + W) + 1):
            r = H[j] / L[i] if up else L[j] / H[i]
            if br is None or (up and r > br) or ((not up) and r < br):
                br, bi, bj = r, i, j
    return bi, bj, br - 1

def row(kind, i, j, up, extra=None):
    p0 = L[i] if up else H[i]; p1 = H[j] if up else L[j]
    u0 = Lu[i] if up else Hu[i]; u1 = Hu[j] if up else Lu[j]
    r = {"k": kind, "up": up, "i0": i, "i1": j, "p0": round(p0, 2), "p1": round(p1, 2),
         "v": round(p1 / p0 - 1, 5), "u0": round(u0, 2), "u1": round(u1, 2), "vu": round(u1 / u0 - 1, 5),
         "dias": j - i}
    r["ok"] = (up and r["v"] > 1) or ((not up) and r["v"] < -0.5)
    if extra: r.update(extra)
    return r

cycles = []
mm = maj + [lastM]
for (a0, k0, _), (a1, k1, _) in zip(mm[:-1], mm[1:]):
    up = k0 == "F"
    full = (H[a1] / L[a0] - 1) if up else (L[a1] / H[a0] - 1)
    i, j, r = best(a0, a1, up)
    cycles.append(row("perna", i, j, up, {"leg": [a0, a1, round(full, 5), a1 - a0]}))
# queda acumulada: a partir de cada topo principal, menor minima em ate 18 meses antes de o preco superar o topo
pairs = {(c["i0"], c["i1"]) for c in cycles}
leg_from = {c["leg"][0]: c["leg"][1] for c in cycles}
for (a, tp, v) in mm:
    if tp != "T": continue
    lim = min(N - 1, a + W)
    bj = None
    for j in range(a + 1, lim + 1):
        if H[j] > H[a]: break
        if bj is None or L[j] < L[bj]: bj = j
    if bj is not None and L[bj] / H[a] - 1 < -0.5 and leg_from.get(a) != bj and (a, bj) not in pairs:
        cycles.append(row("acumulada", a, bj, False))
        pairs.add((a, bj))
# perna em curso apos o ultimo pivo principal
a = lastM[0]
if lastM[1] == "T" and a < N - 1:
    bj = min(range(a + 1, N), key=lambda j: L[j])
    if (a, bj) not in pairs: cycles.append(row("curso", a, bj, False))
elif lastM[1] == "F" and a < N - 1:
    bj = max(range(a + 1, N), key=lambda j: H[j])
    if (a, bj) not in pairs: cycles.append(row("curso", a, bj, True))
cycles.sort(key=lambda c: (c["i0"], c["i1"]))

def moves(up, thr=0.25, span=6):
    pairs = []
    for i in range(N):
        for j in range(i + 1, min(N, i + span + 1)):
            r = H[j] / L[i] - 1 if up else L[j] / H[i] - 1
            if (up and r > thr) or ((not up) and r < -thr):
                pairs.append((i, j, r))
    eps = []
    for p in sorted(pairs):
        if eps and p[0] <= eps[-1]["end"]:
            e = eps[-1]; e["end"] = max(e["end"], p[1])
            if (up and p[2] > e["b"][2]) or ((not up) and p[2] < e["b"][2]): e["b"] = p
        else:
            eps.append({"end": p[1], "b": p})
    return [row("mov", e["b"][0], e["b"][1], up) for e in eps]

mv = sorted(moves(True) + moves(False), key=lambda m: m["i0"])

data = {
    "meta": {
        "gerado": datetime.now(BRT).strftime("%Y-%m-%dT%H:%M:%S-03:00"),
        "inicio": START.isoformat(), "fim": END.isoformat(), "n": N,
        "ipca_ultimo": "%04d-%02d" % last_m, "ipca_estimado_desde": ipca_est,
        "selic_ultima": selic_last_date.isoformat(), "selic_estimada_desde": selic_est,
        "ptax_ultima": max(d for d in ptax if d <= END).isoformat(),
        "bcb_contingencia": BCB_FALLBACK,
    },
    "c": [round(x, 2) for x in C], "h": [round(x, 2) for x in H], "l": [round(x, 2) for x in L],
    "cu": [round(x, 2) for x in Cu], "fx": [round(x, 4) for x in FX],
    "s": [round(x, 8) for x in S], "i": [round(x, 8) for x in I],
    "pivots": pivots, "cycles": cycles, "moves": mv,
}
with open(OUT, "w") as f:
    json.dump(data, f, separators=(",", ":"))
print("ok", OUT, START, END, N, "pivos", len(pivots), "ciclos", len(cycles), "movimentos", len(mv),
      "bytes", os.path.getsize(OUT))
