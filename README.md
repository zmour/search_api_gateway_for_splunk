Search API Gateway for Splunk

**Download:** [search_api_gateway_for_splunk-1.1.0.tgz](https://github.com/zmour/search_api_gateway_for_splunk/releases/latest)
=============================

Turn a Splunk search into a clean REST endpoint for applications, scripts, Grafana or any HTTP client, without
writing code and without giving callers the right to run arbitrary SPL. Splunk Enterprise and Splunk Cloud
Platform (management port, allowed through the search-api IP allow list in Splunk Cloud). Zero configuration.

Define an endpoint (admin)
  | apigw action=add endpoint=host_errors
          spl="index=_internal log_level=ERROR host=\"$host$\" | stats count by component | head $limit$"
          params="host=^[A-Za-z0-9._-]{1,128}$;limit=^[0-9]{1,4}$" defaults="limit=20"
          roles=power,admin earliest=-1h max_rows=1000 description="Errors by component"
  | apigw action=test endpoint=host_errors args="host=sh1"
  | apigw                      (list)
  | apigw action=delete endpoint=host_errors

Call it
  curl -H "Authorization: Bearer <token>" \
    "https://<splunk>:8089/services/search_api/v1/run/host_errors?host=sh1&limit=5&format=json"
  GET /services/search_api/v1/endpoints          list of endpoints with their parameters
  format=json (default) | csv | prometheus       earliest= and latest= override the default time range

Security
- Every $parameter$ must have a regex and the value must match it completely; values are escaped for double
  quotes. A caller can only fill parameters, never change the search.
- Endpoints are read-only: templates with delete, outputlookup, collect, sendemail, script, run or map are refused.
- Calls run with the caller's own session: Splunk applies their roles, index access and search filters. roles=
  restricts an endpoint further.
- Definitions are stored in the api_endpoints KV Store collection, writable by admin and sc_admin only.

Grafana: use the Infinity data source (JSON, URL above, root "results") or scrape format=prometheus.
Prometheus format: numeric fields become metrics named splunk_<endpoint>_<field>, text fields become labels.

Support: ali.zemour@gmail.com

## License

Apache-2.0. Bundled libraries keep their own license.
