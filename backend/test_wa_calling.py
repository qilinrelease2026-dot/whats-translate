"""Offline-only synthetic tests. No API credentials, HTTP network or customer data."""
import hashlib
import hmac
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from wa_calling import (CallEvent, InvalidWebhook, MAX_BODY, MAX_REPLAY, ReplayWindow,
                        Settings, build_inbound_action, checked_sdp, create_app,
                        parse_events, verify_signature)

NOW = 1700000010
SECRET = "offline-test-secret-aaaaaaaa"
VERIFY = "different-offline-challenge-secret"
SETTINGS = Settings(True, SECRET, VERIFY, "12345", "67890")
PATH = "/webhooks/whatsapp/calls"
CALL = "wacid.synthetic-001"
SDP = "\r\n".join([
    "v=0", "o=- 10 1 IN IP4 192.0.2.1", "s=-", "t=0 0",
    "m=audio 9 UDP/TLS/RTP/SAVPF 111 126", "c=IN IP4 192.0.2.1",
    "a=ice-ufrag:test", "a=ice-pwd:syntheticSDPnotALiveKey0123456",
    "a=fingerprint:sha-256 " + ":".join(["AA"] * 32),
    "a=setup:actpass", "a=sendrecv", "a=rtcp-mux", "a=rtpmap:111 opus/48000/2",
    "a=rtpmap:126 telephone-event/8000", "",
])
ANSWER = SDP.replace("a=setup:actpass", "a=setup:active")


def inbound(**overrides):
    return {"id": CALL, "event": "connect", "timestamp": str(NOW),
            "session": {"sdp_type": "offer", "sdp": SDP}, **overrides}


def webhook(calls=None, statuses=None, phone="67890", account="12345"):
    return {"object": "whatsapp_business_account", "entry": [{"id": account, "changes": [{
        "field": "calls", "value": {"messaging_product": "whatsapp",
                                    "metadata": {"phone_number_id": phone},
                                    "calls": calls or [], "statuses": statuses or [],
                                    "contacts": [{"profile": {"name": "Synthetic only"}}]},
    }]}]}


def encoded(payload):
    return json.dumps(payload, separators=(",", ":")).encode()


def signed(body, secret=SECRET):
    return {"content-type": "application/json",
            "x-hub-signature-256": "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()}


class WebhookTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(create_app(SETTINGS, clock=lambda: NOW))

    def post(self, payload=None, body=None, headers=None, expected=200):
        body = body if body is not None else encoded(payload)
        result = self.client.post(PATH, content=body, headers=headers if headers is not None else signed(body))
        self.assertEqual(expected, result.status_code, result.text)
        return result

    def test_default_disabled(self):
        client = TestClient(create_app(Settings()))
        self.assertEqual(404, client.get(PATH).status_code)
        self.assertEqual(404, client.post(PATH).status_code)
        with patch.dict("os.environ", {"WA_CALLING_PROBE": "1"}, clear=True):
            with self.assertRaises(ValueError):
                Settings.from_env()

    def test_challenge(self):
        result = self.client.get(PATH, params={"hub.mode": "subscribe", "hub.verify_token": VERIFY,
                                               "hub.challenge": "1234"})
        self.assertEqual(200, result.status_code)
        self.assertEqual("1234", result.text)
        self.assertEqual("no-store", result.headers["cache-control"])

    def test_invalid_challenge(self):
        for params in [
            {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1234"},
            {"hub.mode": "subscribe", "hub.verify_token": VERIFY},
            {"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "x" * 257},
            [("hub.mode", "subscribe"), ("hub.verify_token", VERIFY), ("hub.challenge", "1"),
             ("hub.challenge", "2")],
        ]:
            self.assertIn(self.client.get(PATH, params=params).status_code, (400, 403))

    def test_signed_inbound_no_fake_success(self):
        payload = webhook([inbound()])
        result = self.post(payload)
        self.assertEqual({"mode": "signalling_probe", "validated": 1, "duplicates": 0, "stale_connects": 0,
                          "call_accepted": False, "media_connected": False}, result.json())
        self.assertEqual("no-store", result.headers["cache-control"])
        self.assertNotIn("Synthetic", result.text)
        self.assertNotIn(CALL, result.text)
        self.assertNotIn(SDP, result.text)

    def test_signature_raw_bytes_and_no_key(self):
        body = encoded(webhook([inbound()]))
        self.post(body=body, headers={"content-type": "application/json"}, expected=401)
        self.post(body=body, headers=signed(body, "wrong"), expected=401)
        self.post(body=body + b" ", headers=signed(body), expected=401)
        self.assertFalse(verify_signature(body, "sha256=invalid", SECRET))
        self.assertFalse(verify_signature(body, signed(body)["x-hub-signature-256"], ""))

    def test_duplicate_signature_header(self):
        body = encoded(webhook([inbound()]))
        headers = list(signed(body).items())
        headers.append(headers[-1])
        self.post(body=body, headers=headers, expected=401)

    def test_body_limit_and_content_type(self):
        body = b" " * (MAX_BODY + 1)
        self.post(body=body, expected=413)
        body = encoded(webhook([inbound()]))
        headers = signed(body)
        headers["content-type"] = "text/plain"
        self.post(body=body, headers=headers, expected=415)

    def test_replay_and_stale(self):
        payload = webhook([inbound()])
        self.assertEqual(1, self.post(payload).json()["validated"])
        self.assertEqual(1, self.post(payload).json()["duplicates"])
        for timestamp in (NOW - 61, NOW + 31, NOW - 600):
            result = self.post(webhook([inbound(timestamp=str(timestamp))])).json()
            self.assertEqual(0, result["validated"])
            self.assertEqual(1, result["stale_connects"])

    def test_wrong_tenant(self):
        self.post(webhook([inbound()], phone="66666"), expected=400)
        self.post(webhook([inbound()], account="66666"), expected=400)
        payload = webhook([inbound()])
        payload["entry"] += webhook([inbound()], phone="66666")["entry"]
        self.post(payload, expected=400)
        self.assertEqual(1, self.post(webhook([inbound()])).json()["validated"])

    def test_malformed_json(self):
        for body in (b"{", b'{"object":"a","object":"b"}', b'{"foo":NaN}', b"\xff",
                     b"[" * 1500 + b"]" * 1500, b'{"n":' + b"1" * 5000 + b"}"):
            self.post(body=body, expected=400)

    def test_malformed_telephony_fields(self):
        for item in (
            inbound(id="invalid/path"), inbound(timestamp=NOW),
            inbound(event="terminate", direction=[]), inbound(direction="BUSINESS_INITIATED"),
            inbound(session={"sdp_type": []}),
            inbound(session={"sdp_type": "offer", "sdp": SDP.replace("m=audio", "m=video")}),
            inbound(session={"sdp_type": "offer", "sdp": SDP.replace("a=rtcp-mux", "a=inactive")}),
            inbound(session={"sdp_type": "offer", "sdp": SDP.replace("sha-256 ", "fake ")}),
            inbound(session={"sdp_type": "offer", "sdp": SDP.replace("UDP/TLS/RTP/SAVPF", "RTP/AVP")}),
            inbound(session={"sdp_type": "offer", "sdp": SDP.replace("opus/48000", "bad/8000")}),
            inbound(session={"sdp_type": "offer", "sdp": SDP + "a=extra:" + "X" * 32768}),
        ):
            self.post(webhook([item]), expected=400)

    def test_status_terminate_batch(self):
        calls = [inbound(), {"id": CALL, "event": "terminate", "timestamp": str(NOW),
                              "direction": "USER_INITIATED", "status": "FAILED"}]
        statuses = [{"id": "wacid.synthetic-outbound", "type": "call", "timestamp": str(NOW),
                     "status": x} for x in ("RINGING", "ACCEPTED", "REJECTED")]
        result = self.post(webhook(calls, statuses)).json()
        self.assertEqual(5, result["validated"])
        events = parse_events(encoded(webhook(calls, statuses)), SETTINGS)
        self.assertEqual(["connect", "terminate", "RINGING", "ACCEPTED", "REJECTED"],
                         [e.event for e in events])

    def test_unknown_adder_ignored(self):
        self.assertEqual(0, self.post(webhook([{"event": "future_feature"}])).json()["validated"])

    def test_no_contact_retention_or_secrets_repr(self):
        event = parse_events(encoded(webhook([inbound()])), SETTINGS)[0]
        self.assertNotIn("contacts", repr(event))
        self.assertNotIn("Synthetic", repr(event))
        self.assertNotIn(SDP, repr(event))
        self.assertNotIn(SECRET, repr(SETTINGS))
        self.assertNotIn(VERIFY, repr(SETTINGS))

    def test_build_graph_actions_without_network(self):
        event = parse_events(encoded(webhook([inbound()])), SETTINGS)[0]
        expected = {"messaging_product": "whatsapp", "call_id": CALL,
                    "action": "pre_accept", "session": {"sdp_type": "answer", "sdp": ANSWER}}
        self.assertEqual(expected, build_inbound_action(event, "pre_accept", ANSWER))
        self.assertEqual("123", build_inbound_action(event, "accept", ANSWER, "123")["messaging_account_id"])
        self.assertEqual({"messaging_product": "whatsapp", "call_id": CALL, "action": "reject"},
                         build_inbound_action(event, "reject"))
        self.assertEqual("terminate", build_inbound_action(event, "terminate")["action"])
        for action, sdp in (("connect", SDP), ("accept", ""), ("accept", SDP), ("reject", ANSWER)):
            with self.assertRaises(InvalidWebhook):
                build_inbound_action(event, action, sdp)
        outbound = parse_events(encoded(webhook([inbound(session={"sdp_type": "answer", "sdp": ANSWER})])), SETTINGS)[0]
        with self.assertRaises(InvalidWebhook):
            build_inbound_action(outbound, "accept", ANSWER)

    def test_parse_g711_audio(self):
        sdp = SDP.replace("111 126", "0 8").replace("a=rtpmap:111 opus/48000/2", "a=rtpmap:0 PCMU/8000")
        self.assertEqual(sdp, checked_sdp({"sdp_type":"offer", "sdp":sdp}, "offer"))

    def test_bounded_digest_replay_window(self):
        replay = ReplayWindow()
        for i in range(MAX_REPLAY + 5):
            self.assertTrue(replay.add(CallEvent(f"wacid.synthetic-{i}", "connect", "USER_INITIATED", NOW), NOW))
        self.assertEqual(MAX_REPLAY, len(replay.seen))
        self.assertTrue(all(isinstance(key, bytes) and len(key) == 32 for key in replay.seen))
        event = CallEvent("wacid.synthetic-new", "connect", "USER_INITIATED", NOW)
        self.assertTrue(replay.add(event, NOW + 301))
        self.assertEqual(1, len(replay.seen))
        self.assertFalse(replay.add(event, NOW + 301))


if __name__ == "__main__":
    unittest.main()
