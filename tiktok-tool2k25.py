#!/usr/bin/env python3
# smm_auto_order.py
# Interactive auto-order tool for SMM API (educational)
# Requirements: pip install requests

import requests
import time
import sys
import signal
from typing import Optional, Dict, Any

# ----- CONFIG -----
API_URL = "https://sathernal.site/api/v2"
API_KEY = "c6c135a121bb36683a3b84dd67b82e17"

# Services offered (from prompt)
SERVICES = {
    "620": {"id": "620", "name": "TikTok Likes", "fixed_quantity": 10},
    "623": {"id": "623", "name": "TikTok Views", "fixed_quantity": 100},
}

# Default timing
DEFAULT_POLL_INTERVAL = 8    # seconds between status checks
DEFAULT_COOLDOWN = 60       # seconds to wait between completed orders (ask user to set ideally)
REQUEST_TIMEOUT = 20        # seconds for HTTP requests

# ----- Globals for graceful stop -----
STOPPED = False

def signal_handler(sig, frame):
    global STOPPED
    STOPPED = True
    print("\n[!] Interrupted by user (Ctrl+C). Exiting gracefully...")
    # allow main loop to exit
signal.signal(signal.SIGINT, signal_handler)

# ----- API helpers -----
def api_post(payload: dict) -> Dict[str, Any]:
    """
    POST payload to API_URL and return parsed JSON or error dict.
    """
    try:
        resp = requests.post(API_URL, data=payload, timeout=REQUEST_TIMEOUT)
        try:
            return {"ok": True, "status_code": resp.status_code, "json": resp.json(), "text": resp.text}
        except ValueError:
            return {"ok": False, "error": "Invalid JSON response", "status_code": resp.status_code, "text": resp.text}
    except requests.RequestException as e:
        return {"ok": False, "error": str(e)}

def add_order(service_id: str, link: str, quantity: Optional[int] = None) -> Dict[str, Any]:
    """
    Send add order request. Returns dict containing API response and normalized order_id if found.
    """
    data = {"key": API_KEY, "action": "add", "service": service_id, "link": link}
    if quantity is not None:
        data["quantity"] = str(quantity)
    res = api_post(data)
    result = {"api_raw": res, "order_id": None, "error": None}
    if not res.get("ok"):
        result["error"] = res.get("error") or "Request failed"
        return result
    body = res.get("json", {})
    # Attempt to extract order id from common fields
    for k in ("order", "id", "order_id"):
        if k in body:
            result["order_id"] = str(body[k])
            break
    # Some panels return {"status":"success", "order":12345}
    if result["order_id"] is None and isinstance(body, dict):
        # look deeper if e.g. body.get('data', {'order':123})
        if "data" in body and isinstance(body["data"], dict):
            for k in ("order", "id", "order_id"):
                if k in body["data"]:
                    result["order_id"] = str(body["data"][k])
                    break
    # If still None, try to parse text (last resort)
    if result["order_id"] is None and isinstance(res.get("text"), str):
        txt = res.get("text")
        import re
        m = re.search(r"(\d{4,})", txt)
        if m:
            result["order_id"] = m.group(1)
    if result["order_id"] is None:
        result["error"] = f"Could not determine order id from response: {body}"
    return result

def check_status(order_id: str) -> Dict[str, Any]:
    """
    Check order status. Returns the raw JSON/text and a normalized 'status' string if found.
    """
    payload = {"key": API_KEY, "action": "status", "order": order_id}
    res = api_post(payload)
    result = {"api_raw": res, "status": None}
    if not res.get("ok"):
        return result
    body = res.get("json", {})
    # Common status fields: status, order_status, state
    if isinstance(body, dict):
        for k in ("status", "order_status", "state"):
            if k in body:
                s = body[k]
                result["status"] = str(s).lower()
                return result
        # Some panels return numeric status codes (1=completed, 0=pending, 3=canceled)
        # Check common numeric fields
        for k in ("status",):
            if k in body:
                try:
                    n = int(body[k])
                    # interpret: many panels use 1=completed
                    if n == 1:
                        result["status"] = "completed"
                    else:
                        result["status"] = f"code_{n}"
                    return result
                except Exception:
                    pass
        # check nested data for 'status'
        if "data" in body and isinstance(body["data"], dict):
            for k in ("status",):
                if k in body["data"]:
                    result["status"] = str(body["data"][k]).lower()
                    return result
    # fallback: inspect text for keywords
    text = res.get("text", "") or ""
    if "completed" in text.lower() or "success" in text.lower():
        result["status"] = "completed"
    elif "pending" in text.lower() or "in progress" in text.lower():
        result["status"] = "pending"
    else:
        result["status"] = text[:200]
    return result

# ----- Utility -----
def choose_service_interactive():
    print("Available services:")
    for key, s in SERVICES.items():
        print(f"  {key} - {s['name']} (fixed quantity: {s['fixed_quantity']})")
    while True:
        chosen = input("Enter service ID (e.g. 620) from the list above: ").strip()
        if chosen in SERVICES:
            return SERVICES[chosen]
        print("Invalid selection. Try again.")

def prompt_positive_int(prompt_text: str, default: int) -> int:
    v = input(f"{prompt_text} [{default}]: ").strip()
    if v == "":
        return default
    try:
        n = int(v)
        if n <= 0:
            raise ValueError
        return n
    except ValueError:
        print("Invalid value, using default.")
        return default

# ----- Main loop -----
def main():
    print("SMM Auto Order Tool (interactive).")
    print("Reminder: Use Ctrl+C to stop gracefully. Use Ctrl+Z to suspend the process (shell-specific).")
    # Gather user choices
    service = choose_service_interactive()
    link = input("Enter the target link/post URL to order for: ").strip()
    if not link:
        print("No link provided. Exiting.")
        sys.exit(1)

    cooldown = prompt_positive_int("Enter cooldown in seconds to wait after each completed order", DEFAULT_COOLDOWN)
    poll_interval = prompt_positive_int("Enter status poll interval in seconds", DEFAULT_POLL_INTERVAL)
    limit = input("Enter number of total orders to place (or press Enter to run indefinitely): ").strip()
    try:
        limit_count = int(limit) if limit else None
    except ValueError:
        limit_count = None

    print("\nStarting ordering loop.")
    print(f"Service: {service['id']} - {service['name']} (qty {service['fixed_quantity']})")
    print(f"Target: {link}")
    print(f"Cooldown after completion: {cooldown}s; Poll interval: {poll_interval}s")
    if limit_count:
        print(f"Will place up to {limit_count} orders and stop.")
    print("Press Ctrl+C to stop early.\n")

    success = 0
    failed = 0
    placed = 0

    while True:
        if STOPPED:
            break
        if limit_count is not None and placed >= limit_count:
            print("[*] Reached requested order limit. Stopping.")
            break

        print(f"[{placed+1}] Placing order for service {service['id']} (qty {service['fixed_quantity']}) ...")
        add_res = add_order(service_id=service['id'], link=link, quantity=service.get("fixed_quantity"))
        placed += 1

        if not add_res.get("order_id"):
            failed += 1
            print(f"[FAIL] Order placement failed: {add_res.get('error')}. Raw API response: {add_res.get('api_raw')}")
            # on failure, short wait before trying next order
            wait_time = min(10, cooldown)
            print(f"Sleeping {wait_time}s before next attempt...")
            for _ in range(wait_time):
                if STOPPED:
                    break
                time.sleep(1)
            if STOPPED:
                break
            continue

        order_id = add_res["order_id"]
        print(f"[OK] Order placed; order id: {order_id}. Now polling status every {poll_interval}s...")

        # poll until completed or STOPPED
        while True:
            if STOPPED:
                break
            status_res = check_status(order_id)
            status = status_res.get("status")
            timestamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
            print(f"[{timestamp}] Order {order_id} status: {status}")
            # Check for completed (handle common variants)
            if status is None:
                print(f"[WARN] Could not determine status reliably. Raw API response: {status_res.get('api_raw')}")
            else:
                s = str(status).lower()
                if "complete" in s or "completed" in s or "success" in s or s == "completed" or s == "completed\r\n":
                    success += 1
                    print(f"[SUCCESS] Order {order_id} completed. Total success: {success}. Will wait {cooldown}s then place the next order.")
                    break
                # numeric code 1 interpreted as completed inside check_status, so above catches it
                # If status indicates cancellation/failure, break and count as fail
                if any(x in s for x in ("error", "cancel", "fail", "canceled", "refused")):
                    failed += 1
                    print(f"[FAIL] Order {order_id} ended with status '{status}'. Total failures: {failed}. Proceeding to next order after short wait.")
                    break
            # otherwise keep polling
            for _ in range(poll_interval):
                if STOPPED:
                    break
                time.sleep(1)
            if STOPPED:
                break

        if STOPPED:
            break

        # After completion/failure, wait cooldown (for completed we honour cooldown, for failure use short wait)
        if STOPPED:
            break
        # If last was success we waited above; now apply cooldown before placing next
        print(f"Sleeping {cooldown}s before next cycle (Ctrl+C to stop)...")
        for _ in range(cooldown):
            if STOPPED:
                break
            time.sleep(1)

    print("\nSummary:")
    print(f"  Orders placed: {placed}")
    print(f"  Successes: {success}")
    print(f"  Failures: {failed}")
    print("Stopped. Goodbye.")

if __name__ == "__main__":
    main()