"""Send minimal data-only notifications to the Android staff app via FCM v1."""
import base64
import hashlib
import json
import re
import threading
import time
from pathlib import Path

_PROJECT = "malesthetic-android-503759"
_ACCOUNT = f"staff-push@{_PROJECT}.iam.gserviceaccount.com"
_OAUTH = "https://oauth2.googleapis.com/token"
_SEND = f"https://fcm.googleapis.com/v1/projects/{_PROJECT}/messages:send"
_lock = threading.Lock()
_cached = ("", 0.0)
_EVENTS = {"record.create", "record.update", "record.transfer", "record.delete", "team_chat",
           "shift.reminder", "tip.sent", "push.test", "security.login"}


def subscription(token, binding, staff_id):
    if not (isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_:.-]{40,4096}", token)
            and isinstance(binding, str)
            and re.fullmatch(r"[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}", binding)):
        raise ValueError("invalid_subscription")
    return {"endpoint": "fcm:" + hashlib.sha256(token.encode()).hexdigest(), "provider": "fcm",
            "token": token, "binding": binding, "staff_id": int(staff_id)}


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def _access_token(rejected=None):
    global _cached
    with _lock:
        if _cached[0] and _cached[0] != rejected and _cached[1] > time.monotonic():
            return _cached[0]
        import requests
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        now = int(time.time())
        claims = {"iss": _ACCOUNT, "aud": _OAUTH, "iat": now, "exp": now + 3500,
                  "scope": "https://www.googleapis.com/auth/firebase.messaging"}
        data = _b64(b'{"alg":"RS256","typ":"JWT"}') + b"." + _b64(json.dumps(claims).encode())
        key = serialization.load_pem_private_key(Path("/etc/malesthetic-fcm/sender.pem").read_bytes(), password=None)
        sig = key.sign(data, padding.PKCS1v15(), hashes.SHA256())
        resp = requests.post(_OAUTH, data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                           "assertion": (data + b"." + _b64(sig)).decode()},
                             timeout=(4, 6), allow_redirects=False)
        resp.raise_for_status()
        reply = resp.json()
        _cached = (reply["access_token"], time.monotonic() + int(reply["expires_in"]) - 120)
        return _cached[0]


def message(sub, staff_id, event, tag, date="", title="", body=""):
    # Never forward YCLIENTS payload, staff names, URLs, chat text or client data.
    if sub != subscription(sub.get("token"), sub.get("binding"), staff_id):
        raise ValueError("wrong_subscription")
    # Released Android clients already route private application chat alerts to tab=chat.
    # For master.upsell and staff.birthday, keep event="schedule" so older APKs don't drop it,
    # while newer APKs render the safe title/body passed in data.
    destination = "team_chat" if event == "maya.offer" else event
    data = {"event": destination if destination in _EVENTS else "schedule", "binding": sub["binding"],
            "tag": hashlib.sha256((sub["binding"] + str(tag)).encode()).hexdigest()[:24]}
    if event in ("master.upsell", "staff.birthday"):
        clean_title = re.sub(r"\+?\d[\d\s().-]{7,}", "", str(title or "")).strip()[:80]
        clean_body = re.sub(r"\+?\d[\d\s().-]{7,}", "", str(body or "")).strip()[:220]
        if clean_title:
            data["title"] = clean_title
        if clean_body:
            data["body"] = clean_body
        data["kind"] = event
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", str(date)):
        data["date"] = str(date)
    return {"token": sub["token"], "data": data, "android": {
        "priority": "high", "ttl": {
            "push.test": "60s", "maya.offer": "60s", "shift.reminder": "120s",
            "master.upsell": "600s", "master.day_plan": "600s",
        }.get(event, "3600s"),
        "restricted_package_name": "pro.malesthetic.twa"}}


def send(sub, staff_id, event, tag, date="", title="", body=""):
    import requests
    payload = {"message": message(sub, staff_id, event, tag, date, title=title, body=body)}
    bearer = _access_token()
    for attempt in range(2):
        resp = requests.post(_SEND, json=payload, headers={"Authorization": "Bearer " + bearer},
                             timeout=(4, 8), allow_redirects=False)
        if resp.status_code == 200:
            return "sent"
        if resp.status_code == 401 and not attempt:
            bearer = _access_token(rejected=bearer)
            continue
        if resp.status_code == 404 and any(
            item.get("errorCode") == "UNREGISTERED"
            for item in resp.json().get("error", {}).get("details", [])
        ):
            return "unregistered"
        return "http_" + str(resp.status_code)
