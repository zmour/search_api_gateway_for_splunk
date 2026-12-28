"""REST handler: /services/search_api/v1/endpoints and /services/search_api/v1/run/<name>.

Runs with the caller's session (passSession), so Splunk applies the caller's roles, indexes and search filters."""
import json
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, HERE)
try:
    from splunk.persistconn.application import PersistentServerConnectionApplication
except ImportError:  # outside splunkd (tests)
    PersistentServerConnectionApplication = object
from splunklib import client  # noqa: E402

import apigw_lib as al  # noqa: E402
import splunkrest as sr  # noqa: E402


def service_for(req):
    u = urllib.parse.urlsplit(req["server"]["rest_uri"])
    return client.Service(scheme=u.scheme, host=u.hostname, port=u.port, token=req["session"]["authtoken"], app=al.APP, owner="nobody")


def handle_request(req, service_factory=service_for):
    path = (req.get("path_info") or "").strip("/")
    query = {k: v for k, v in (req.get("query") or [])}
    if req.get("method", "GET") != "GET":
        return {"status": 405, "payload": json.dumps({"error": "GET only"})}
    rest = sr.Rest(service_factory(req))
    try:
        defs = {d.get("name"): d for d in rest.kv_list(al.APP, al.COLL)}
        if path in ("v1/endpoints", "v1", ""):
            out = [{"name": d["name"], "description": d.get("description") or "", "params": sorted(al.parse_params(d.get("params"))),
                    "formats": ["json", "csv", "prometheus"], "url": "/services/search_api/v1/run/" + d["name"]}
                   for d in defs.values() if str(d.get("enabled", "true")).lower() != "false"]
            return {"status": 200, "payload": json.dumps({"endpoints": out}), "headers": {"Content-Type": "application/json"}}
        if path.startswith("v1/run/"):
            name = path[len("v1/run/"):]
            if name not in defs:
                raise al.ApiError(404, "no endpoint named " + name)
            roles = rest.entries("/services/authentication/current-context")[0]["content"].get("roles") or []
            res = al.execute(rest, defs[name], query, roles)
            ctype, body = al.to_format(res, query.get("format", "json"))
            return {"status": 200, "payload": body, "headers": {"Content-Type": ctype}}
        raise al.ApiError(404, "unknown path " + path)
    except al.ApiError as e:
        return {"status": e.status, "payload": json.dumps({"error": str(e)}), "headers": {"Content-Type": "application/json"}}
    except Exception as e:
        return {"status": 500, "payload": json.dumps({"error": "search failed: " + str(e)[:300]}), "headers": {"Content-Type": "application/json"}}


class SearchApiHandler(PersistentServerConnectionApplication):
    def __init__(self, command_line=None, command_arg=None):
        pass

    def handle(self, in_string):
        return handle_request(json.loads(in_string))
