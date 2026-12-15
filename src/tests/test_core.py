"""Run: python3 -m unittest discover -s tests
All data is synthetic: MACs from the IEEE documentation range 00:00:5e:00:53:xx (RFC 7042)."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "functions"))
import core  # noqa: E402

UTC = timezone.utc
T0 = datetime(2026, 9, 26, 15, 0, tzinfo=UTC)
ABS = timedelta(minutes=10)
MAC = "00:00:5e:00:53:01"

V3 = {
    "version": "3.0", "secret": "not-a-real-secret", "type": "WiFi",
    "data": {"networkId": "N_TEST", "observations": [{
        "clientMac": "00-00-5E-00-53-01", "ssid": "TEST", "os": None, "manufacturer": None,
        "ipv4": None, "ipv6": None, "userId": None,
        "latestRecord": {"time": "2026-09-26T15:00:00Z", "nearestApMac": "00:00:5e:00:53:aa", "nearestApRssi": -62},
        "locations": [],
    }, {
        "clientMac": "02:00:5e:00:53:02",  # locally administered -> randomized
        "latestRecord": {"time": "2026-09-26T14:59:30Z"},
        "locations": [{"time": "2026-09-26T14:59:40Z", "lat": 0.0, "lng": 0.0, "floorPlanId": "g_test",
                       "rssiRecords": [{"apMac": "00:00:5e:00:53:aa", "rssi": -70}, {"apMac": "00:00:5e:00:53:bb", "rssi": -58}]}],
    }]},
}

V2 = {"version": "2.0", "secret": "x", "type": "DevicesSeen",
      "data": {"apMac": "00:00:5e:00:53:aa", "observations": [
          {"clientMac": "00:00:5e:00:53:03", "seenTime": "2026-09-26T15:00:00Z", "rssi": 30,
           "location": {"lat": 0.0, "lng": 0.0}}]}}


def s(t, mac=MAC):
    return {"time": t, "network_id": "N_TEST", "mac": mac, "rssi_dbm": -60, "nearest_ap_mac": None}


class Parse(unittest.TestCase):
    def test_v3(self):
        out = core.parse_payload(json.dumps(V3))
        self.assertEqual(len(out), 2)
        a, b = out
        self.assertEqual(a["mac"], MAC)
        self.assertFalse(a["randomized"])
        self.assertEqual(a["rssi_dbm"], -62)
        self.assertEqual(a["network_id"], "N_TEST")
        self.assertTrue(b["randomized"])
        self.assertEqual(b["rssi_dbm"], -58)                    # best rssiRecord
        self.assertEqual(b["time"], datetime(2026, 9, 26, 14, 59, 40, tzinfo=UTC))
        self.assertNotIn("secret", a)

    def test_v2_rssi_conversion(self):
        (o,) = core.parse_payload(V2)
        self.assertEqual(o["rssi_dbm"], -65)                    # 30 - 95
        self.assertEqual(o["nearest_ap_mac"], "00:00:5e:00:53:aa")

    def test_bad_mac_skipped(self):
        self.assertEqual(core.parse_payload([{"clientMac": "nope"}]), [])


class Presence(unittest.TestCase):
    def test_first_sighting_detects(self):
        doc, ev = core.transition(None, s(T0), T0, ABS, "Phone")
        self.assertEqual(doc["state"], "present")
        self.assertEqual([e["type"] for e in ev], ["mac.detected"])
        self.assertEqual(ev[0]["label"], "Phone")

    def test_repeat_sighting_silent(self):
        doc, _ = core.transition(None, s(T0), T0, ABS)
        doc2, ev = core.transition(doc, s(T0 + timedelta(minutes=2)), T0 + timedelta(minutes=2), ABS)
        self.assertEqual(ev, [])
        self.assertEqual(doc2["lastSeen"], T0 + timedelta(minutes=2))
        self.assertEqual(doc2["firstSeen"], T0)

    def test_duplicate_or_old_ignored(self):
        doc, _ = core.transition(None, s(T0), T0, ABS)
        self.assertEqual(core.transition(doc, s(T0), T0, ABS), (None, []))
        self.assertEqual(core.transition(None, s(T0 - timedelta(minutes=30)), T0, ABS), (None, []))

    def test_sweeper_departure(self):
        doc, _ = core.transition(None, s(T0), T0, ABS)
        self.assertEqual(core.departure(doc, T0 + timedelta(minutes=9), ABS), (None, None))
        doc2, ev = core.departure(doc, T0 + timedelta(minutes=11), ABS)
        self.assertEqual(doc2["state"], "absent")
        self.assertEqual(ev["type"], "mac.no_longer_detected")

    def test_return_after_absence(self):
        doc, _ = core.transition(None, s(T0), T0, ABS)
        gone, _ = core.departure(doc, T0 + timedelta(minutes=11), ABS)
        t = T0 + timedelta(minutes=30)
        back, ev = core.transition(gone, s(t), t, ABS)
        self.assertEqual([e["type"] for e in ev], ["mac.detected"])
        self.assertEqual(back["firstSeen"], t)

    def test_missed_sweep_emits_both(self):
        doc, _ = core.transition(None, s(T0), T0, ABS)
        t = T0 + timedelta(minutes=25)
        _, ev = core.transition(doc, s(t), t, ABS)
        self.assertEqual([e["type"] for e in ev], ["mac.no_longer_detected", "mac.detected"])


class V2Real(unittest.TestCase):
    """Shape captured from {{GCP_PROJECT_ID}} on 2026-10-01 (values synthetic)."""
    BODY = {"version": "2.0", "secret": "x", "type": "DevicesSeen",
            "data": {"apMac": "00:00:5e:00:53:aa", "apFloors": [], "apTags": ["", "recently-added", ""],
                     "observations": [
                         {"ipv4": "/192.0.2.1", "location": {"lat": "NaN", "lng": "NaN", "unc": "NaN", "x": [], "y": []},
                          "seenTime": "2026-10-01T04:06:36Z", "ssid": "TEST", "os": None,
                          "clientMac": "00:00:5e:00:53:01", "seenEpoch": 1790827596, "rssi": 0,
                          "ipv6": None, "manufacturer": "Google"},
                         {"ipv4": None, "location": {"lat": 1.5, "lng": -2.5, "unc": 49.0, "x": [], "y": []},
                          "seenTime": "2026-10-01T04:06:04Z", "ssid": None, "os": None,
                          "clientMac": "00:00:5e:00:53:03", "seenEpoch": 1790827564, "rssi": 3,
                          "ipv6": None, "manufacturer": None}]}}

    def test_nan_and_rssi_zero(self):
        a, b = core.parse_payload(self.BODY)
        self.assertIsNone(a["lat"]); self.assertIsNone(a["rssi_dbm"])
        self.assertEqual(a["nearest_ap_mac"], "00:00:5e:00:53:aa")
        self.assertEqual((b["lat"], b["lng"], b["rssi_dbm"]), (1.5, -2.5, -92))
        self.assertNotIn("NaN", json.dumps({k: v for k, v in a.items() if k != "time"}))


class Site(unittest.TestCase):
    SITES = "Rancho=00:00:5e:00:53:aa; Quinta JoTe=00:00:5E:00:53:bb,00-00-5e-00-53-cc ;bad"

    def test_parse_sites(self):
        m = core.parse_sites(self.SITES)
        self.assertEqual(m, {"00:00:5e:00:53:aa": "Rancho", "00:00:5e:00:53:bb": "Quinta JoTe",
                             "00:00:5e:00:53:cc": "Quinta JoTe"})

    def test_site_of(self):
        a, b = core.parse_payload(V3)          # a heard via ..aa, b via strongest ..bb
        m = core.parse_sites(self.SITES)
        self.assertEqual(core.site_of(a, m), "Rancho")
        self.assertEqual(core.site_of(b, m), "Quinta JoTe")
        self.assertIsNone(core.site_of({**a, "nearest_ap_mac": "00:00:5e:00:53:99"}, m))
        self.assertEqual(core.site_of(a, {}), "N_TEST")   # no mapping -> network id

    def test_two_aps_one_site_one_alert(self):
        """ONC HQ = Rancho AP + Aparta AP. v2 sends one message per AP, so the same phone
        arrives twice per minute; only one 'detected' may come out."""
        m = core.parse_sites("ONC HQ=00:00:5e:00:53:aa,00:00:5e:00:53:bb")
        a = {**s(T0), "nearest_ap_mac": "00:00:5e:00:53:aa"}
        b = {**s(T0 + timedelta(seconds=20)), "nearest_ap_mac": "00:00:5e:00:53:bb"}
        a["site"], b["site"] = core.site_of(a, m), core.site_of(b, m)
        self.assertEqual((a["site"], b["site"]), ("ONC HQ", "ONC HQ"))
        doc, ev1 = core.transition(None, a, T0, ABS)
        doc2, ev2 = core.transition(doc, b, T0 + timedelta(seconds=20), ABS)
        self.assertEqual(([e["type"] for e in ev1], ev2), (["mac.detected"], []))
        self.assertEqual(core.transition(doc2, a, T0 + timedelta(seconds=20), ABS), (None, []))  # late copy

    def test_events_carry_site(self):
        sg = {**s(T0), "site": "Rancho"}
        doc, ev = core.transition(None, sg, T0, ABS, "Phone")
        self.assertEqual((doc["site"], ev[0]["site"]), ("Rancho", "Rancho"))
        _, ev2 = core.departure(doc, T0 + timedelta(minutes=11), ABS)
        self.assertEqual(ev2["site"], "Rancho")


class Misc(unittest.TestCase):
    def test_hash_stable_and_salted(self):
        self.assertEqual(core.hash_mac(MAC, "a"), core.hash_mac(MAC, "a"))
        self.assertNotEqual(core.hash_mac(MAC, "a"), core.hash_mac(MAC, "b"))

    def test_signature(self):
        self.assertTrue(core.sign("k", b"{}", "1").startswith("sha256="))

    def test_verify(self):
        sig = core.sign("k", b"{}", "1000")
        self.assertTrue(core.verify("k", b"{}", "1000", sig, 1100))
        self.assertFalse(core.verify("k", b"{}", "1000", sig, 2000))        # too old
        self.assertFalse(core.verify("x", b"{}", "1000", sig, 1100))        # wrong secret
        self.assertFalse(core.verify("k", b"{ }", "1000", sig, 1100))       # tampered
        self.assertFalse(core.verify("k", b"{}", None, sig, 1100))


class Heartbeat(unittest.TestCase):
    LIMIT = timedelta(minutes=30)

    def beat(self, newest, sites):
        return core.heartbeat(newest, sites, T0, self.LIMIT)

    def test_fresh(self):
        newest = {"A": T0 - timedelta(minutes=2), "B": T0 - timedelta(minutes=30)}
        self.assertEqual(self.beat(newest, ["A", "B"]), {"ok": True, "ageMinutes": {"A": 2.0, "B": 30.0}})

    def test_one_silent_site_fails(self):
        newest = {"A": T0 - timedelta(minutes=2)}
        self.assertEqual(self.beat(newest, ["A", "B"]), {"ok": False, "ageMinutes": {"A": 2.0, "B": None}})

    def test_stale_future_and_no_sites(self):
        self.assertFalse(self.beat({"A": T0 - timedelta(minutes=31)}, ["A"])["ok"])
        self.assertEqual(self.beat({"A": T0 + timedelta(minutes=1)}, ["A"])["ageMinutes"]["A"], 0.0)
        self.assertFalse(self.beat({}, [])["ok"])



class AnomalyEndpointTest(unittest.TestCase):
    H = datetime(2026, 12, 14, 23, 0, tzinfo=UTC)
    ROW = {"site": "Site A", "unknown_now": 21, "unknown_usual": 9, "usual_low": 8, "usual_high": 11,
           "baseline_weeks": 8, "score": 3.236, "anomaly": "high", "data_ok": True}

    def test_hour_waits_for_late_posts(self):
        self.assertEqual(core.anomaly_hour(datetime(2026, 12, 15, 0, 3, tzinfo=UTC)), datetime(2026, 12, 14, 22, 0, tzinfo=UTC))
        self.assertEqual(core.anomaly_hour(datetime(2026, 12, 15, 0, 6, tzinfo=UTC)), self.H)

    def test_reply_counts_only_and_missing_site(self):
        r = core.anomaly_reply([self.ROW], ["Site A", "Site B"], self.H)
        self.assertFalse(r["ok"])                      # Site B sent nothing
        self.assertEqual(r["sites"]["Site A"]["score"], 3.24)
        self.assertEqual(r["sites"]["Site A"]["flag"], 1)
        self.assertEqual(r["sites"]["Site B"]["flag"], 0)
        self.assertFalse(r["sites"]["Site B"]["dataOk"])
        self.assertNotIn("mac", json.dumps(r).lower())

    def test_prtg_format(self):
        r = core.anomaly_reply([self.ROW], ["Site A"], self.H)
        p = core.prtg_anomaly(r, "Site A")["prtg"]
        ch = {c["channel"]: c["value"] for c in p["result"]}
        self.assertEqual(ch["Anomaly"], 1)
        self.assertEqual(ch["Unknown devices"], 21)
        self.assertEqual(core.prtg_anomaly(r, "Nope")["prtg"]["error"], 1)
        quiet = dict(self.ROW, unknown_now=9, score=0.0, anomaly=None)
        self.assertEqual({c["channel"]: c["value"] for c in core.prtg_anomaly(core.anomaly_reply([quiet], ["Site A"], self.H), "Site A")["prtg"]["result"]}["Anomaly"], 0)
        down = dict(self.ROW, data_ok=False)
        self.assertEqual(core.prtg_anomaly(core.anomaly_reply([down], ["Site A"], self.H), "Site A")["prtg"]["error"], 1)

if __name__ == "__main__":
    unittest.main()
