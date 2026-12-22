"""Small example decision app for the simulator auto-test mode (POST /decide).

Run from the simulator folder (no extra packages needed):

    .venv314/Scripts/python.exe examples/decision_app.py

Then open the dashboard Simple view -> Step 3 -> mode Auto ->
decision URL http://127.0.0.1:9000/decide -> Start timer.

It only shows the connector shape: read public facts, return simulator commands.
It decides one fixed task (send T1 to bin B1 and collect it). Replace decide()
with your own logic. It contains no hidden data and no simulator logic.
"""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 9000
TARGET_NODE = "N2"  # bin B1 is at N2 (KIIT Campus)
TARGET_BIN = "B1"
PATH = ["N10", "N11", "N9", "N7", "N1", "N2"]


def decide(facts: dict) -> dict:
    """Receive public facts, return simulator commands for this round."""
    t1 = next(t for t in facts["trucks"] if t["truck_id"] == "T1")
    if facts["tick"] == 0:
        return {"commands": [
            {"path": "/dispatch", "body": {"truck_id": "T1", "target_node_id": TARGET_NODE}},
            {"path": "/route", "body": {"truck_id": "T1", "path": PATH}},
        ]}
    if t1["current_location"]["node_id"] == TARGET_NODE:
        return {"commands": [{"path": "/collect", "body": {"truck_id": "T1", "bin_id": TARGET_BIN}}], "done": True}
    if t1["status"] == "MOVING":
        return {"commands": [{"path": "/move", "body": {"truck_id": "T1"}}]}
    return {"commands": [], "done": True}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/decide":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            facts = json.loads(self.rfile.read(length) or b"{}")
            answer = decide(facts)
        except Exception as error:  # bad input: stop the test cleanly
            answer = {"commands": [], "done": True, "error": str(error)}
        data = json.dumps(answer).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"Example decision app is running on http://{HOST}:{PORT}/decide (Ctrl+C to stop).")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
