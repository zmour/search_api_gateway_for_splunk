"""| apigw action=list|add|delete|test [endpoint=<name>] [spl=<template>] [params="host=^[\\w.-]+$;limit=^\\d{1,4}$"]
          [defaults="limit=100"] [description=] [roles=power,admin] [earliest=-24h] [latest=now] [max_rows=10000] [args="host=web01"]"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from splunklib.searchcommands import Configuration, GeneratingCommand, Option, dispatch, validators  # noqa: E402

import apigw_lib as al  # noqa: E402
import splunkrest as sr  # noqa: E402

FIELDS = ("endpoint", "description", "spl", "params", "defaults", "roles", "earliest", "latest", "max_rows", "url", "status", "result")


@Configuration(distributed=False, type="reporting")
class ApiGwCommand(GeneratingCommand):
    action = Option(require=False, default="list", validate=validators.Set("list", "add", "delete", "test"))
    endpoint = Option(require=False, default=None)
    spl = Option(require=False, default=None)
    params = Option(require=False, default="")
    defaults = Option(require=False, default="")
    description = Option(require=False, default="")
    roles = Option(require=False, default="")
    earliest = Option(require=False, default="-24h")
    latest = Option(require=False, default="now")
    max_rows = Option(require=False, default=10000, validate=validators.Integer(1, 50000))
    args = Option(require=False, default="", doc="Test call parameters: k=v,k2=v2")

    def row(self, d, status="", result=""):
        return {"endpoint": d.get("name"), "description": d.get("description") or "", "spl": d.get("spl"), "params": d.get("params") or "",
                "defaults": d.get("defaults") or "", "roles": d.get("roles") or "", "earliest": d.get("earliest") or "-24h",
                "latest": d.get("latest") or "now", "max_rows": d.get("max_rows") or 10000,
                "url": "/services/search_api/v1/run/" + (d.get("name") or ""), "status": status, "result": result}

    def generate(self):
        rest = sr.Rest(self.service)
        try:
            defs = {d.get("name"): d for d in rest.kv_list(al.APP, al.COLL)}
            if self.action == "list":
                rows = [self.row(d, "enabled" if str(d.get("enabled", "true")) != "false" else "disabled") for d in defs.values()]
            elif self.action == "add":
                d = {"name": self.endpoint, "spl": self.spl, "params": self.params, "defaults": self.defaults, "description": self.description,
                     "roles": self.roles, "earliest": self.earliest, "latest": self.latest, "max_rows": self.max_rows, "enabled": "true",
                     "created_by": self.metadata.searchinfo.username}
                al.check_definition(d)
                if self.endpoint in defs:
                    d["_key"] = defs[self.endpoint]["_key"]
                rest.kv_save(al.APP, al.COLL, d)
                rows = [self.row(d, "saved")]
            elif self.action == "delete":
                if self.endpoint not in defs:
                    raise al.ApiError(404, "no endpoint named {}".format(self.endpoint))
                rest.kv_delete(al.APP, al.COLL, defs[self.endpoint]["_key"])
                rows = [self.row(defs[self.endpoint], "deleted")]
            else:
                if self.endpoint not in defs:
                    raise al.ApiError(404, "no endpoint named {}".format(self.endpoint))
                query = dict(p.split("=", 1) for p in self.args.split(",") if "=" in p)
                roles = rest.entries("/services/authentication/current-context")[0]["content"].get("roles") or []
                res = al.execute(rest, defs[self.endpoint], query, roles)
                rows = [self.row(defs[self.endpoint], "{} rows".format(res["count"]), json.dumps(res["results"][:20])[:20000])]
        except Exception as e:
            self.write_error("apigw: {}", e)
            return
        for r in rows:
            yield r


if __name__ == "__main__":
    dispatch(ApiGwCommand, sys.argv, sys.stdin, sys.stdout, __name__)
