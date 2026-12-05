import httpx
import re

c = httpx.Client()

print("--- ShelfSense ---")
t1 = c.get('http://127.0.0.1:46100/').text
print("IDs:", re.findall(r'id=["\']([^"\']+)["\']', t1))
print("Inputs:", re.findall(r'<input[^>]*name=["\']([^"\']+)["\']', t1))
for m in re.finditer(r'<button[^>]*id=["\']([^"\']+)["\'][^>]*>(.*?)</button>', t1, re.DOTALL):
    print(f"Button: id={m.group(1)} text={m.group(2).strip()}")

print("\n--- Verdant AI ---")
t2 = c.get('http://127.0.0.1:46101/').text
print("IDs:", re.findall(r'id=["\']([^"\']+)["\']', t2)[:30])
print("Inputs:", re.findall(r'<input[^>]*name=["\']([^"\']+)["\']', t2)[:20])
for m in list(re.finditer(r'<button[^>]*id=["\']([^"\']+)["\'][^>]*>(.*?)</button>', t2, re.DOTALL))[:10]:
    print(f"Button: id={m.group(1)} text={m.group(2).strip()[:40]}")
