import os
import re
import subprocess
import sys
import uvicorn
from pyngrok import ngrok, conf

def update_frontend_ngrok_url(new_url: str):
    index_path = os.path.join("frontend-app", "index.html")
    if not os.path.exists(index_path):
        print(f"[!] Error: Could not find {index_path}")
        return

    print(f"[*] Updating NGROK_URL in {index_path}...")
    with open(index_path, "r", encoding="utf-8") as f:
        content = f.read()

    # Replace const NGROK_URL = "..."; with the new URL
    pattern = r'(const\s+NGROK_URL\s*=\s*)(["\'].*?["\'])(\s*;?)'
    new_content, count = re.subn(pattern, f'\\1"{new_url}"\\3', content)

    if count == 0:
        print("[!] Warning: Could not find 'const NGROK_URL = ...' in index.html.")
    else:
        with open(index_path, "w", encoding="utf-8") as f:
            f.write(new_content)
        print(f"[+] Successfully injected NGROK_URL: {new_url}")

def push_to_github():
    print("[*] Committing and pushing updated index.html to GitHub for Render...")
    try:
        subprocess.run(["git", "add", "frontend-app/index.html"], check=True)
        # Commit might fail if there are no differences, so check=False
        subprocess.run(["git", "commit", "-m", "chore: automatically update NGROK_URL for tunnel"], check=False)
        subprocess.run(["git", "push"], check=True)
        print("[+] Successfully pushed updates to GitHub!")
    except Exception as e:
        print(f"[!] Warning: Automatic Git push encountered an issue: {e}")

def main():
    print("==================================================")
    print("   Kinetic Gateway - Automated Ngrok Tunneled Run")
    print("==================================================")

    # 1. Check or ask for ngrok authtoken
    authtoken = os.getenv("NGROK_AUTHTOKEN")
    if not authtoken and not conf.get_default().auth_token:
        print("\n[!] No ngrok authtoken detected in your system environment.")
        authtoken = input("Please paste your ngrok authtoken: ").strip()
        if authtoken:
            ngrok.set_auth_token(authtoken)
        else:
            print("[!] No token entered. Tunneling may fail if your account requires authentication.")

    # 2. Start ngrok tunnel on port 8000
    print("\n[*] Initializing ngrok tunnel on port 8000...")
    try:
        tunnel = ngrok.connect(8000)
        public_url = tunnel.public_url
        print(f"[+] Live Tunnel Open at: {public_url}")
    except Exception as e:
        print(f"[!] Failed to initiate ngrok tunnel: {e}")
        sys.exit(1)

    # 3. Inject URL into frontend
    update_frontend_ngrok_url(public_url)

    # 4. Push changes to GitHub so Render gets the URL update
    push_to_github()

    # 5. Run Uvicorn FastApi server
    print("\n[*] Starting FastAPI Server on http://127.0.0.1:8000 ...")
    try:
        uvicorn.run("main:app", host="127.0.0.1", port=8000)
    except KeyboardInterrupt:
        print("\n[*] Shutting down server...")
    finally:
        print("[*] Disconnect ngrok tunnel...")
        ngrok.disconnect(public_url)
        ngrok.kill()
        print("[+] Goodbye!")

if __name__ == "__main__":
    main()
