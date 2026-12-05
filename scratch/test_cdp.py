import asyncio
import json
import subprocess
import time
import httpx
import websockets

CHROME_PATH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

async def test_cdp():
    # Check if Chrome is already on 9222
    running = False
    try:
        r = httpx.get("http://127.0.0.1:9222/json/version", timeout=1.0)
        if r.status_code == 200:
            running = True
    except Exception:
        pass

    proc = None
    if not running:
        proc = subprocess.Popen([
            CHROME_PATH,
            "--headless=new",
            "--remote-debugging-port=9222",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--user-data-dir=C:\\Users\\Siddhi\\AppData\\Local\\Temp\\chrome-cdp-test",
        ])
        time.sleep(2)

    r = httpx.get("http://127.0.0.1:9222/json/version", timeout=3.0)
    print("Chrome version:", r.json().get("Browser"))

    # Create new target / page
    r = httpx.put("http://127.0.0.1:9222/json/new")
    target = r.json()
    ws_url = target["webSocketDebuggerUrl"]
    print("Target created:", target["id"], ws_url)

    async with websockets.connect(ws_url) as ws:
        # Navigate to ShelfSense
        msg_id = 1
        await ws.send(json.dumps({"id": msg_id, "method": "Page.navigate", "params": {"url": "http://127.0.0.1:46100"}}))
        resp = await ws.recv()
        print("Navigate response:", resp[:100])
        await asyncio.sleep(1.5)

        # Evaluate document title and text
        msg_id += 1
        await ws.send(json.dumps({
            "id": msg_id,
            "method": "Runtime.evaluate",
            "params": {"expression": "document.title + ' | ' + document.querySelector('h1').innerText"}
        }))
        eval_resp = json.loads(await ws.recv())
        print("Evaluated:", eval_resp.get("result", {}).get("result", {}).get("value"))

    if proc:
        proc.terminate()

if __name__ == "__main__":
    asyncio.run(test_cdp())
