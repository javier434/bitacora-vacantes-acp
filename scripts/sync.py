#!/usr/bin/env python3
import hashlib, html, json, os, re, sys
from datetime import datetime, timezone, timedelta

PTY = timezone(timedelta(hours=-5))
SEC_ORDER = ["companyDescription", "jobDescription", "qualifications", "additionalInformation", "videos"]
PERIODOS = {"HOURLY": "por hora", "MONTHLY": "por mes", "YEARLY": "por año", "WEEKLY": "por semana", "DAILY": "por día"}


def strip_html(s):
    s = re.sub(r"<(br|/p|/li|/h\d|/div)[^>]*>", "\n", s or "", flags=re.I)
    s = re.sub(r"<li[^>]*>", "• ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n", s).strip()


def label(o):
    return (o or {}).get("label") or ""


def salario(c):
    if not c:
        return ""
    per = PERIODOS.get(c.get("period"), (c.get("period") or "").lower())
    mn, mx, cur = c.get("min"), c.get("max"), c.get("currency") or ""
    if mn is None and mx is None:
        return ""
    f = lambda x: "?" if x is None else f"{x:,.2f}"
    if mn is None or mx is None or mn == mx:
        rng = f(mn if mn is not None else mx)
    else:
        rng = f"{f(mn)} – {f(mx)}"
    return f"{cur} {rng} {per}".strip()


def normalize(p):
    loc = p.get("location") or {}
    mod = "Remoto" if loc.get("remote") else ("Híbrido" if loc.get("hybrid") else "Presencial")
    d = {"titulo": (p.get("name") or "").strip(), "referencia": p.get("refNumber") or "",
         "publicada": p.get("releasedDate") or "", "ubicacion": loc.get("fullLocation") or "",
         "direccion": loc.get("address") or "", "modalidad": mod, "salario": salario(p.get("compensation")),
         "tipoEmpleo": label(p.get("typeOfEmployment")), "nivelExperiencia": label(p.get("experienceLevel")),
         "funcion": label(p.get("function")), "industria": label(p.get("industry")),
         "departamento": label(p.get("department")), "idioma": label(p.get("language")),
         "visibilidad": p.get("visibility") or "", "urlVacante": p.get("postingUrl") or "",
         "urlAplicar": p.get("applyUrl") or "", "jobId": p.get("jobId") or "", "jobAdId": p.get("jobAdId") or ""}
    if p.get("compensation"):
        d["compensacionRaw"] = json.dumps(p["compensation"], sort_keys=True, ensure_ascii=False)
    cf = {}
    for fld in p.get("customField") or []:
        k = (fld.get("fieldLabel") or fld.get("fieldId") or "").strip()
        v = fld.get("valueLabel")
        cf[k] = "" if v in (None, "null") else str(v)
    d["campos"] = dict(sorted(cf.items()))
    secs = (p.get("jobAd") or {}).get("sections") or {}
    keys = [k for k in SEC_ORDER if k in secs] + sorted(k for k in secs if k not in SEC_ORDER)
    out = {}
    for k in keys:
        v = secs[k] or {}
        if isinstance(v, dict) and ("text" in v or "title" in v):
            out[k] = {"titulo": v.get("title") or k, "html": v.get("text") or ""}
        else:
            out[k] = {"titulo": k, "html": json.dumps(v, ensure_ascii=False)}
    d["secciones"] = out
    return d


def flat(d):
    r = {}
    for k, v in d.items():
        if k == "campos":
            r.update({"Campo: " + a: b for a, b in v.items()})
        elif k == "secciones":
            r.update({"Sección: " + s["titulo"]: s["html"] for s in v.values()})
        else:
            r[k] = v
    return r


def digest(d):
    return hashlib.sha256(json.dumps(d, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def search_text(d):
    parts = [d[k] for k in ("titulo", "referencia", "ubicacion", "direccion", "salario", "tipoEmpleo",
                            "nivelExperiencia", "funcion", "modalidad")]
    parts += [f"{k}: {v}" for k, v in d["campos"].items()]
    parts += [s["titulo"] + "\n" + strip_html(s["html"]) for s in d["secciones"].values()]
    return "\n".join(x for x in parts if x)


def resumen(d):
    c = d["campos"]
    return {"categoria": c.get("Categoría de trabajo", ""), "contratacion": c.get("Tipo de Contratación del puesto", ""),
            "grado": c.get("Grado", ""), "area": c.get("Área Geográfica", ""),
            "vicepresidencia": c.get("Vicepresidencia", ""), "siglas": c.get("Siglas de oficina", ""),
            "ubicacion": d["direccion"] or d["ubicacion"], "salario": d["salario"], "publicada": d["publicada"]}


def load(db, coll):
    res, p = {}, os.path.join(db, coll)
    if os.path.isdir(p):
        for fn in os.listdir(p):
            if fn.endswith(".json"):
                o = json.load(open(os.path.join(p, fn)))
                if isinstance(o, dict) and isinstance(o.get("data"), dict):
                    res[fn[:-5]] = (o["data"], o.get("version"))
                else:
                    res[fn[:-5]] = (o, o.get("_rev") or 1)
    return res


def main():
    raw_path, db, out = sys.argv[1:4]
    now = datetime.now(PTY).replace(microsecond=0).isoformat()
    over = json.load(open(sys.argv[sys.argv.index("--versions") + 1])) if "--versions" in sys.argv else {}
    raw = json.load(open(raw_path))
    posts, total = raw["postings"], raw.get("totalFound")
    if total is None or len(posts) != total or any("jobAd" not in p for p in posts):
        print(f"ABORTADO: descarga incompleta (totalFound={total}, recibidas={len(posts)})"); sys.exit(2)
    vac, meta = load(db, "vacantes"), load(db, "meta")
    os.makedirs(out, exist_ok=True)
    writes = []

    def put(coll, did, data, ver):
        ver = over.get(f"{coll}/{did}", ver)
        data["_rev"] = (ver or 0) + 1
        fp = os.path.abspath(os.path.join(out, f"{coll}__{did}.json"))
        json.dump(data, open(fp, "w"), ensure_ascii=False)
        w = {"op": "set", "collection": coll, "doc_id": did, "file_path": fp}
        if ver:
            w["if_version"] = ver
        writes.append(w)

    seen, st = set(), {"nuevas": [], "cambios": [], "desactivadas": [], "reactivadas": []}
    camposCambio = {}
    for p in posts:
        pid = str(p["id"]); seen.add(pid)
        d = normalize(p); hh = digest(d)
        if pid not in vac:
            put("vacantes", pid, {"id": pid, "titulo": d["titulo"], "estado": "activa", "primeraVez": now,
                                  "ultimaVez": now, "versionActual": 1, "numVersiones": 1, "hash": hh,
                                  "periodos": [{"desde": now, "hasta": None}],
                                  "eventos": [{"fecha": now, "tipo": "nueva", "version": 1, "campos": []}],
                                  "resumen": resumen(d), "texto": search_text(d), "datos": d}, None)
            put("versiones", f"{pid}__v1", {"vacanteId": pid, "version": 1, "hash": hh, "desde": now,
                                            "hasta": None, "cambios": [], "datos": d}, None)
            st["nuevas"].append(pid); continue
        doc, ver = vac[pid]
        doc = json.loads(json.dumps(doc)); doc["ultimaVez"] = now
        if doc.get("estado") != "activa":
            doc["estado"] = "activa"
            doc.setdefault("periodos", []).append({"desde": now, "hasta": None})
            doc.setdefault("eventos", []).append({"fecha": now, "tipo": "reactivada", "version": doc["versionActual"], "campos": []})
            st["reactivadas"].append(pid)
        if doc.get("hash") != hh:
            old, new = flat(doc.get("datos") or {}), flat(d)
            campos = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
            n = int(doc.get("versionActual", 1)) + 1
            put("versiones", f"{pid}__v{n}", {"vacanteId": pid, "version": n, "hash": hh, "desde": now,
                                             "hasta": None, "cambios": campos, "datos": d}, None)
            doc.update({"versionActual": n, "numVersiones": n, "hash": hh, "titulo": d["titulo"],
                        "resumen": resumen(d), "texto": search_text(d), "datos": d})
            doc.setdefault("eventos", []).append({"fecha": now, "tipo": "cambio", "version": n, "campos": campos})
            st["cambios"].append(pid); camposCambio[pid] = campos
        put("vacantes", pid, doc, ver)

    for pid, (doc, ver) in vac.items():
        if pid in seen or doc.get("estado") != "activa":
            continue
        doc = json.loads(json.dumps(doc)); doc["estado"] = "inactiva"
        for per in doc.get("periodos", []):
            if per.get("hasta") is None:
                per["hasta"] = now
        doc.setdefault("eventos", []).append({"fecha": now, "tipo": "desactivada", "version": doc.get("versionActual"), "campos": []})
        doc["desactivadaEn"] = now
        put("vacantes", pid, doc, ver); st["desactivadas"].append(pid)

    m, mver = meta.get("estado", ({}, None))
    m = json.loads(json.dumps(m or {}))
    cor = m.get("corridas", []) + [{"fecha": now, "totalApi": total, **st}]
    m.update({"ultimaSync": now, "totalApi": total, "activas": len(seen),
              "inactivas": sum(1 for pid in vac if pid not in seen), "corridas": cor[-180:]})
    put("meta", "estado", m, mver)

    batches, cur, size = [], [], 0
    for w in writes:
        s = os.path.getsize(w["file_path"])
        if cur and (len(cur) >= 50 or size + s > 900_000):
            batches.append(cur); cur, size = [], 0
        cur.append(w); size += s
    if cur:
        batches.append(cur)
    json.dump(batches, open(os.path.join(out, "batches.json"), "w"), indent=1)
    tit = lambda pid: (vac[pid][0].get("titulo") if pid in vac else next(normalize(p)["titulo"] for p in posts if str(p["id"]) == pid))
    print(json.dumps({"fecha": now, "totalApi": total, "activas": len(seen), **{k: len(v) for k, v in st.items()},
                      "escrituras": len(writes), "lotes": len(batches),
                      "detalle": {k: [{"id": x, "titulo": tit(x), **({"campos": camposCambio[x]} if x in camposCambio else {})} for x in v] for k, v in st.items()}},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
