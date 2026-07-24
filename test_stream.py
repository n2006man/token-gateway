import requests
import time
import json

url = "http://127.0.0.1:8000/v1/chat/completions"
headers = {
    "Content-Type": "application/json",
    "x-compress-prompt": "true",
    "x-compress-ratio": "0.5"
}
data = {
    "model": "gateway-llmlingua",
    "messages": [{"role": "user", "content": "What is the capital of France? Stream your reply."}],
    "stream": True
}

print("--- Request (Stream) ---")
start = time.time()
res = requests.post(url, headers=headers, json=data, stream=True)
print(res.status_code)
print("Headers:", res.headers.get("x-gateway-original-tokens"), res.headers.get("x-gateway-cache-hit"))

for line in res.iter_lines():
    if line:
        print(line.decode('utf-8'))
print(f"Time: {time.time()-start:.2f}s")
