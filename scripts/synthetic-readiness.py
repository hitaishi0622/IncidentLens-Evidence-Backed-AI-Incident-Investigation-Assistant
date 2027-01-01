import json
import urllib.request

for path in ("/health/live", "/health/ready", "/metrics"):
    with urllib.request.urlopen("http://localhost:8000" + path, timeout=5) as response:
        body = response.read()
        if response.status != 200:
            raise SystemExit(f"{path} returned {response.status}")
        if path.endswith("ready"):
            payload = json.loads(body)
            if payload["status"] != "ready":
                raise SystemExit(f"{path} reported {payload['status']}")
print("Synthetic readiness passed.")
