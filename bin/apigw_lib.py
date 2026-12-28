"""Named search endpoints: definition checks, safe parameter rendering, execution and output formats."""
import csv
import io
import json
import re

APP, COLL = "search_api_gateway_for_splunk", "api_endpoints"
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
PARAM_RE = re.compile(r"\$([a-z][a-z0-9_]*)\$")
TIME_RE = re.compile(r"^(now|-?\d+[smhdwy]?(@[smhdwy])?|\d{9,10}|-?\d+[smhdwy]@[smhdwy]\d*)$")
RESERVED = ("format", "earliest", "latest", "output_mode")


class ApiError(Exception):
    def __init__(self, status, msg):
        super(ApiError, self).__init__(msg)
        self.status = status


def parse_params(spec):
    """'host=^[\\w.-]+$;limit=^\\d{1,4}$' -> {'host': compiled, ...}"""
    out = {}
    for part in [p for p in (spec or "").split(";") if p.strip()]:
        if "=" not in part:
            raise ApiError(400, "parameter spec '{}' must be name=regex".format(part))
        name, rx = part.split("=", 1)
        name = name.strip()
        if not re.match(r"^[a-z][a-z0-9_]*$", name) or name in RESERVED:
            raise ApiError(400, "invalid parameter name " + name)
        try:
            out[name] = re.compile(rx.strip())
        except re.error as e:
            raise ApiError(400, "invalid regex for {}: {}".format(name, e))
    return out


def parse_defaults(spec):
    return dict(p.split("=", 1) for p in (spec or "").split(";") if "=" in p)


def check_definition(d):
    if not NAME_RE.match(d.get("name") or ""):
        raise ApiError(400, "name must be lower case letters, digits and _ (2-64 chars)")
    spl = (d.get("spl") or "").strip()
    if not spl:
        raise ApiError(400, "spl is required")
    params = parse_params(d.get("params"))
    used = set(PARAM_RE.findall(spl))
    missing = used - set(params)
    if missing:
        raise ApiError(400, "every $parameter$ of the SPL needs a regex: " + ", ".join(sorted(missing)))
    for t in (d.get("earliest") or "-24h", d.get("latest") or "now"):
        if not TIME_RE.match(t):
            raise ApiError(400, "invalid time " + t)
    if re.search(r"\|\s*(delete|outputlookup|collect|sendemail|script|run|map)\b", spl, re.I):
        raise ApiError(400, "endpoints are read-only: delete, outputlookup, collect, sendemail, script, run and map are not allowed")
    return params


def render(d, query):
    """Fill $param$ with validated values. Values must fully match their regex and are escaped for double quotes."""
    params = check_definition(d)
    values = dict(parse_defaults(d.get("defaults")), **{k: v for k, v in query.items() if k not in RESERVED})
    unknown = set(values) - set(params)
    if unknown:
        raise ApiError(400, "unknown parameter(s): " + ", ".join(sorted(unknown)))
    spl = d["spl"].strip()
    for name, rx in params.items():
        if name not in PARAM_RE.findall(spl):
            continue
        if name not in values:
            raise ApiError(400, "missing parameter " + name)
        v = values[name]
        if any(ord(c) < 32 for c in v) or not rx.fullmatch(v):
            raise ApiError(400, "parameter {} does not match {}".format(name, rx.pattern))
        if '"${}$"'.format(name) not in spl and re.search(r'[|\[\]`"\s=]', v):  # unquoted placeholder: no SPL syntax at all
            raise ApiError(400, "parameter {} contains characters not allowed outside quotes".format(name))
        spl = spl.replace("$" + name + "$", v.replace("\\", "\\\\").replace('"', '\\"'))
    if not spl.startswith("|") and not spl.lower().startswith("search "):
        spl = "search " + spl
    return spl


def allowed(d, roles):
    want = [r.strip() for r in (d.get("roles") or "").split(",") if r.strip()]
    return not want or bool(set(want) & set(roles))


def execute(rest, d, query, roles):
    if str(d.get("enabled", "true")).lower() == "false":
        raise ApiError(404, "endpoint disabled")
    if not allowed(d, roles):
        raise ApiError(403, "your roles cannot call this endpoint")
    spl = render(d, query)
    earliest = query.get("earliest") or d.get("earliest") or "-24h"
    latest = query.get("latest") or d.get("latest") or "now"
    for t in (earliest, latest):
        if not TIME_RE.match(t):
            raise ApiError(400, "invalid time " + t)
    max_rows = min(int(d.get("max_rows") or 10000), 50000)
    body = rest.post("/services/search/jobs", search=spl, exec_mode="oneshot", earliest_time=earliest, latest_time=latest, count=max_rows)
    return {"endpoint": d["name"], "earliest": earliest, "latest": latest, "count": len(body.get("results") or []),
            "results": body.get("results") or []}


def _num(v):
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def to_format(res, fmt):
    rows = res["results"]
    if fmt == "csv":
        fields = []
        for r in rows:
            fields += [k for k in r if k not in fields and (k == "_time" or not k.startswith("_"))]
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (" ".join(v) if isinstance(v, list) else v) for k, v in r.items()})
        return "text/csv", buf.getvalue()
    if fmt == "prometheus":
        lines = []
        metric = "splunk_" + res["endpoint"]
        for r in rows:
            labels = {k: v for k, v in r.items() if not k.startswith("_") and _num(v) is None and isinstance(v, str)}
            lab = ",".join('{}="{}"'.format(re.sub(r"\W", "_", k), v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " "))
                           for k, v in sorted(labels.items()))
            for k, v in sorted(r.items()):
                n = _num(v) if not isinstance(v, list) else None
                if n is not None and not k.startswith("_"):
                    lines.append("{}_{}{} {}".format(metric, re.sub(r"\W", "_", k), "{" + lab + "}" if lab else "", repr(n) if n != int(n) else int(n)))
        return "text/plain; version=0.0.4", "\n".join(lines) + "\n"
    if fmt != "json":
        raise ApiError(400, "format must be json, csv or prometheus")
    return "application/json", json.dumps(res)
