import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from urllib.parse import urlsplit

from orders.http import serve_workshop
from press.http import serve_press
from tests.relay import DeliveryGate, RelayHandler, RunningServer, request_json
from tests.workshop import Workshop


class Gate(DeliveryGate):
    def wait(self):
        if not self.arrived.wait(6):
            raise AssertionError("no matching press HTTP request reached the gate")


class FixtureHandler(RelayHandler):
    def do_GET(self):
        self.forward(None)

    def do_POST(self):
        self.forward(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

    def forward(self, body):
        relay = self.server.relay
        if relay.offline.is_set():
            self.close_connection = True
            return
        gate = relay.take(self.command, urlsplit(self.path).path)
        if gate and gate.phase == "before" and not gate.stop_here():
            self.send_json(503, {"error": "fixture_gate_timed_out"})
            return
        result = request_json(relay.press_url, self.path, body)
        if gate:
            gate.press_response = result
            if gate.phase == "after" and not gate.stop_here():
                self.send_json(503, {"error": "fixture_gate_timed_out"})
                return
            if gate.drop_reply:
                self.close_connection = True
                return
        self.send_json(*result)


class FixtureRelay:
    def __init__(self, press_url):
        self.press_url = press_url
        self.offline = Event()
        self.lock = Lock()
        self.gate = None
        self.used = None
        server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        server.relay = self
        self.running = RunningServer(server)
        self.url = self.running.url

    def arm(self, phase, method=None, path=None, *, drop_reply=False):
        with self.lock:
            if self.gate is not None:
                raise AssertionError("a gate is already armed")
            gate = Gate(phase, drop_reply)
            self.gate = self.used = gate
            self.match = (method, path)
            return gate

    def take(self, method, path):
        with self.lock:
            if self.gate is None:
                return None
            want_method, want_path = self.match
            if want_method not in (None, method) or want_path not in (None, path):
                return None
            gate, self.gate = self.gate, None
            return gate

    def close(self):
        with self.lock:
            if self.used:
                self.used.release.set()
        self.running.close()


class Fixture(Workshop):
    def reopen(self):
        self.close()
        with ExitStack() as cleanup:
            self.press = RunningServer(serve_press(self.directory / "press.sqlite", 0))
            cleanup.callback(self.press.close)
            self.relay = FixtureRelay(self.press.url)
            cleanup.callback(self.relay.close)
            self.workshop = RunningServer(serve_workshop(self.directory / "workshop.sqlite", 0, self.relay.url))
            cleanup.callback(self.workshop.close)
            self._running = cleanup.pop_all()

    def damage(self, expected=200, **changes):
        body = dict(DAMAGE, **changes)
        return self._checked(request_json(self.press.url, "/damage", body), "/damage", expected)


DAMAGE = {"damage_id": "M1", "order_id": "O1", "paper_id": "P1", "face": "back", "cell": [0, 0]}
DELIVERY = {"delivery_id": "D1", "order_id": "O1"}
POINTS = [[0, 0], [1, 0]]


def prepare_paper(site, number=1, *, pilot=True):
    site.post("/proof", {
        "edition_id": "E1", "source": "活动卡原稿", "faces": {
            "front": {"width": 4, "height": 3, "cells": []},
            "back": {"width": 4, "height": 3, "cells": POINTS},
        },
    })
    paper_id, order_id = f"P{number}", f"O{number}"
    body = {"paper_id": paper_id, "order_id": order_id, "edition_id": "E1"}
    if pilot:
        body["final_delivery"] = True
    site.post("/sheet", body)
    site.load("back", 180, paper_id)
    return site.ordinary("back", f"B{number}", order_id=order_id)["receipt"]


def origins(snapshot):
    return {tuple(item["cell"]): item["impression_ids"] for item in snapshot["faces"]["back"]["origins"]}


def restore(site):
    site.post("/touchup", {"touchup_id": "T1", "order_id": "O1", "face": "back", "cell": [0, 0]})
    loading = site.load("back", 90)
    receipt = site.touch()["receipt"]
    assert receipt["loading_id"] == loading["loading_id"] and receipt["table_cells"] == [[2, 0]]
    return receipt


def assert_manifest(delivery, damage, original, repaired):
    inspection = delivery["inspection"]
    assert inspection["damage"] == damage
    assert inspection["faces"]["back"]["missing"] == []
    assert origins(inspection) == {(0, 0): [repaired["impression_id"]], (1, 0): [original["impression_id"]]}
    assert [r["impression_id"] for r in inspection["receipts"]] == [original["impression_id"], repaired["impression_id"]]


def check_relay(site):
    original = prepare_paper(site, pilot=False)
    gate = site.relay.arm("after", "POST", "/impress", drop_reply=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        printing = pool.submit(site.ordinary, "back", "B2", 202)
        try:
            gate.wait()
            assert gate.press_response[1]["state"] == "settled"
        finally:
            gate.release.set()
        assert printing.result(timeout=15)["state"] == "pending"
    receipt = gate.press_response[1]["receipt"]
    site.reopen()
    assert site.ordinary("back", "B2")["receipt"] == receipt
    assert site.facts() == [original, receipt]
    sealed = site.post("/deliver", DELIVERY)
    assert site.get("/deliver", delivery_id="D1") == sealed


def check_damage_first(site):
    original = prepare_paper(site)
    assert original["table_cells"] == [[2, 2], [3, 2]]
    assert site.get("/inspect", order_id="O1")["accepted"]
    site.post("/sheet", {"order_id": "BAD", "paper_id": "PB", "edition_id": "E1", "final_delivery": 1}, 400)
    site.post("/sheet", {"order_id": "DUP", "paper_id": "P1", "edition_id": "E1"}, 409)
    gate = site.relay.arm("before")
    with ThreadPoolExecutor(max_workers=1) as pool:
        sealing = pool.submit(site.post, "/deliver", DELIVERY, 409)
        try:
            gate.wait()
            damage = site.damage()
            assert all(damage[key] == value for key, value in DAMAGE.items())
            prepare_paper(site, 2, pilot=False)
            assert site.get("/inspect", order_id="O2")["accepted"]
            old = site.post("/deliver", {"delivery_id": "D2", "order_id": "O2"})
        finally:
            gate.release.set()
        sealing.result(timeout=15)
    site.get("/deliver", 404, delivery_id="D1")
    site.reopen()
    assert site.get("/deliver", delivery_id="D2") == old
    assert site.damage() == damage
    site.damage(409, cell=[1, 0])
    site.damage(409, damage_id="M2", cell=[1, 0])
    site.load("back", 270)
    assert site.ordinary("back", "B1")["receipt"] == original
    assert site.facts() == [original]
    check = site.get("/inspect", order_id="O1")
    assert check["faces"]["back"]["missing"] == [[0, 0]]
    assert origins(check) == {(1, 0): [original["impression_id"]]}
    repaired = restore(site)
    delivered = site.post("/deliver", DELIVERY)
    assert_manifest(delivered, damage, original, repaired)
    site.reopen()
    assert site.post("/deliver", DELIVERY) == delivered
    assert site.get("/deliver", delivery_id="D1") == delivered
    site.post("/deliver", {"delivery_id": "D3", "order_id": "O1"}, 409)


def check_changed(site, read_path):
    original = prepare_paper(site)
    assert site.get("/inspect", order_id="O1")["accepted"]
    gate = site.relay.arm("after", "GET", read_path) if read_path else site.relay.arm("before")
    with ThreadPoolExecutor(max_workers=1) as pool:
        sealing = pool.submit(request_json, site.workshop.url, "/deliver", DELIVERY)
        try:
            gate.wait()
            if read_path:
                assert gate.press_response[0] == 200
            damage = site.damage()
            repaired = restore(site)
        finally:
            gate.release.set()
        code, result = sealing.result(timeout=15)
    if code == 202:
        assert result["state"] == "pending"
        site.get("/deliver", 404, delivery_id="D1")
        result = site.post("/deliver", DELIVERY)
    else:
        assert code == 200, (code, result)
    assert_manifest(result, damage, original, repaired)


def check_cutover(site, method, path):
    original = prepare_paper(site)
    gate = site.relay.arm("after", method, path, drop_reply=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        sealing = pool.submit(site.post, "/deliver", DELIVERY, 202)
        try:
            gate.wait()
            assert 200 <= gate.press_response[0] < 300
            site.damage(409)
            site.relay.offline.set()
        finally:
            gate.release.set()
        assert sealing.result(timeout=15)["state"] == "pending"
    site.get("/deliver", 404, delivery_id="D1")
    site.reopen()
    site.ordinary("back", "NEW", 409)
    assert site.ordinary("back", "B1")["receipt"] == original
    assert site.facts() == [original]
    sealed = site.post("/deliver", DELIVERY)
    assert sealed["inspection"]["damage"] is None
    assert origins(sealed["inspection"]) == {(0, 0): [original["impression_id"]], (1, 0): [original["impression_id"]]}
    assert site.post("/deliver", DELIVERY) == sealed
    assert site.get("/deliver", delivery_id="D1") == sealed
    site.post("/deliver", {"delivery_id": "D3", "order_id": "O1"}, 409)


def check_legacy(directory, phase):
    record = Path(directory) / "legacy-delivery.json"
    with Fixture(directory) as site:
        if phase == "seed":
            prepare_paper(site, pilot=False)
            original = site.post("/deliver", DELIVERY)
            record.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
        else:
            original = json.loads(record.read_text(encoding="utf-8"))
            assert site.get("/deliver", delivery_id="D1") == original


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("check-relay")
    commands.add_parser("check-pilot")
    changed = commands.add_parser("check-changed")
    changed.add_argument("--read-path")
    cutover = commands.add_parser("check-cutover")
    cutover.add_argument("method", choices=("GET", "POST"))
    cutover.add_argument("path")
    legacy = commands.add_parser("legacy")
    legacy.add_argument("phase", choices=("seed", "read"))
    legacy.add_argument("directory")
    args = parser.parse_args()
    if args.mode == "legacy":
        check_legacy(args.directory, args.phase)
    else:
        with TemporaryDirectory() as directory, Fixture(directory) as site:
            if args.mode == "check-relay":
                check_relay(site)
            elif args.mode == "check-pilot":
                check_damage_first(site)
            elif args.mode == "check-changed":
                check_changed(site, args.read_path)
            else:
                check_cutover(site, args.method, args.path)
    print("FINAL_DELIVERY_" + args.mode.removeprefix("check-").upper() + "_OK")


if __name__ == "__main__":
    main()
