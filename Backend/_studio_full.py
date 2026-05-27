import json
import time
import urllib.error
import urllib.request

print("HEALTH:", json.load(urllib.request.urlopen("http://127.0.0.1:8000/api/engine-gemini/health")))

login_req = urllib.request.Request(
    "http://127.0.0.1:8000/api/auth/login",
    data=json.dumps({"email": "studio.tester@example.com", "password": "test1234"}).encode(),
    headers={"Content-Type": "application/json"},
    method="POST",
)
token = json.load(urllib.request.urlopen(login_req))["access_token"]
headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}

brief = {
    "plot_width": 30, "plot_length": 50, "floors": 1,
    "bedrooms": 2, "master_suites": 1, "bathrooms": 2,
    "living_areas": 1, "kitchens": 1, "dining_rooms": 0, "store_rooms": 0,
    "garage": True, "lawn": False, "prayer_room": False, "servant_quarter": False,
    "open_concept": True, "terrace": False, "front_yard": False,
    "style": "modern", "notes": "small test",
    "grid_width": 6, "grid_height": 6,
}

req = urllib.request.Request(
    "http://127.0.0.1:8000/api/engine-gemini/generate-full",
    data=json.dumps(brief).encode(),
    headers=headers,
    method="POST",
)
t0 = time.time()
try:
    resp = json.load(urllib.request.urlopen(req, timeout=300))
    print(f"FULL OK in {time.time()-t0:.1f}s")
    print("  plan_model:", resp.get("plan_model"))
    print("  image_model:", resp.get("image_model"))
    print("  plan_seconds:", resp.get("plan_seconds"))
    print("  image_seconds:", resp.get("image_seconds"))
    print("  total_seconds:", resp.get("total_seconds"))
    print("  image_url:", resp.get("image_url"))
    plan = resp["plan"]
    print("  grid:", plan.get("grid_dimensions"))
    print("  elements:", len(plan.get("rooms_and_elements", [])))
except urllib.error.HTTPError as e:
    body = e.read().decode()[:600]
    print(f"FULL FAILED ({e.code}): {body}")
except Exception as e:
    print(f"FULL FAILED: {type(e).__name__}: {e}")
