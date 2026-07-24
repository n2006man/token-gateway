import requests
import time

url = "http://127.0.0.1:8000/v1/chat/completions"
headers = {
    "Content-Type": "application/json",
    "x-compress-prompt": "true",
    "x-compress-ratio": "0.5"
}
data = {
    "model": "gateway-llmlingua",
    "messages": [{"role": "user", "content": "What is the capital of France? Please tell me the answer directly."}]
}

print("--- Request 1 (Expect MISS) ---")
start = time.time()
res1 = requests.post(url, headers=headers, json=data)
print(res1.status_code)
try:
    print("Cache hit:", res1.json().get("gateway_telemetry", {}).get("cache_hit"))
except Exception as e:
    print(res1.text)
print(f"Time: {time.time()-start:.2f}s")

print("\n--- Request 2 (Expect HIT) ---")
start = time.time()
res2 = requests.post(url, headers=headers, json=data)
print(res2.status_code)
try:
    print("Cache hit:", res2.json().get("gateway_telemetry", {}).get("cache_hit"))
except Exception as e:
    print(res2.text)
print(f"Time: {time.time()-start:.2f}s")
