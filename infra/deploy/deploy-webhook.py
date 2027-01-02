#!/usr/bin/env python3
"""JEBAT auto-deploy webhook listener.

Listens for GitHub push webhooks and triggers the deploy script.

Usage:
  ./deploy-webhook.py                    # port 8081, no secret check
  ./deploy-webhook.py --port 8082        # custom port
  ./deploy-webhook.py --secret mysecret  # validate X-Hub-Signature-256

Systemd service (create /etc/systemd/system/jebat-deploy-webhook.service):
  [Unit]
  Description=JEBAT Auto-Deploy Webhook
  After=network.target

  [Service]
  ExecStart=/path/to/infra/deploy/deploy-webhook.py --secret mys3cr3t
  WorkingDirectory=/var/www/jebat-core
  Restart=always
  User=root

  [Install]
  WantedBy=multi-user.target
"""

import argparse
import hashlib
import hmac
import json
import logging
import os
import subprocess
import sys
import tempfile
from http.server import HTTPServer, BaseHTTPRequestHandler

DEPLOY_SCRIPT = os.path.join(os.path.dirname(__file__), "auto-deploy.sh")
if not os.path.exists(DEPLOY_SCRIPT):
    DEPLOY_SCRIPT = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "scripts", "auto-deploy.sh",
    )

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("deploy-webhook")


class DeployHandler(BaseHTTPRequestHandler):
    secret = None

    def log_message(self, fmt, *args):
        log.info("%s - %s", self.client_address[0], fmt % args)

    def _verify_signature(self, body):
        if not self.secret:
            return True
        sig_header = self.headers.get("X-Hub-Signature-256", "")
        expected = "sha256=" + hmac.new(
            self.secret.encode(), body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(sig_header, expected)

    def _respond(self, code, msg):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"status": msg}).encode())

    def do_POST(self):
        if self.path != "/deploy-webhook":
            self._respond(404, "not found")
            return

        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)

        event = self.headers.get("X-GitHub-Event", "")
        delivery = self.headers.get("X-GitHub-Delivery", "")

        if not self._verify_signature(body):
            log.warning("invalid signature (delivery=%s)", delivery)
            self._respond(403, "invalid signature")
            return

        if event != "push":
            log.info("ignoring event=%s (delivery=%s)", event, delivery)
            self._respond(200, f"ignored event={event}")
            return

        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            self._respond(400, "invalid json")
            return

        branch = payload.get("ref", "")
        commit = (payload.get("head_commit") or {}).get("id", "")[:8]
        repo = (payload.get("repository") or {}).get("full_name", "?")

        log.info(
            "push event: repo=%s branch=%s commit=%s delivery=%s",
            repo, branch, commit, delivery,
        )

        if not branch.endswith("/main"):
            log.info("not main branch, skipping deploy")
            self._respond(200, f"not main branch ({branch})")
            return

        self._respond(202, "deploy triggered")

        log.info("running auto-deploy.sh ...")
        env = os.environ.copy()
        env["JEBAT_DEPLOY_COMMIT"] = commit
        env["JEBAT_DEPLOY_DELIVERY"] = delivery
        # Copy to a temp file before running: auto-deploy.sh does
        # `git reset --hard`, which replaces the very file bash is reading.
        # Bash reads scripts incrementally, so a longer incoming version
        # would resume at a stale byte offset and execute garbage.
        # Stage the script from the commit being deployed, not from whatever
        # the checkout held when the webhook fired: auto-deploy.sh resets the
        # repo to origin/main, so a script change in this very push would
        # otherwise run the previous script (and skip new mirrored dirs).
        tmp_script = None
        try:
            repo_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(DEPLOY_SCRIPT))))
            rel = os.path.relpath(DEPLOY_SCRIPT, repo_dir)
            # refresh the ref first: the webhook fires right after the push, so
            # the local origin/main may still point at the previous commit
            subprocess.run(["git", "-C", repo_dir, "fetch", "--quiet", "origin", "main"],
                           capture_output=True, timeout=60)
            fetched = subprocess.run(
                ["git", "-C", repo_dir, "show", f"origin/main:{rel.replace(os.sep, '/')}"],
                capture_output=True, timeout=30,
            )
            if fetched.returncode == 0 and fetched.stdout:
                payload_bytes = fetched.stdout
            else:
                payload_bytes = None
        except Exception as exc:  # noqa: BLE001 - fall back to the on-disk script
            log.warning("could not read script from origin/main (%s)", exc)
            payload_bytes = None
        if payload_bytes is None:
            try:
                with open(DEPLOY_SCRIPT, "rb") as src:
                    payload_bytes = src.read()
            except OSError as exc:
                log.warning("could not stage temp script (%s); running in place", exc)
                payload_bytes = None
        if payload_bytes is not None:
            try:
                tmp_script = tempfile.NamedTemporaryFile(
                    mode="wb", suffix=".sh", delete=False, prefix="jebat-deploy-"
                )
                tmp_script.write(payload_bytes)
                tmp_script.close()
                os.chmod(tmp_script.name, 0o755)
                script_to_run = tmp_script.name
            except OSError as exc:
                log.warning("could not stage temp script (%s); running in place", exc)
                script_to_run = DEPLOY_SCRIPT
        else:
            script_to_run = DEPLOY_SCRIPT
        result = subprocess.run(
            ["bash", script_to_run],
            cwd=os.path.dirname(DEPLOY_SCRIPT) or "/",
            capture_output=True, text=True, env=env,
        )
        if tmp_script is not None:
            try:
                os.unlink(tmp_script.name)
            except OSError:
                pass

        for line in result.stdout.splitlines():
            log.info("[deploy] %s", line)
        for line in result.stderr.splitlines():
            log.warning("[deploy] %s", line)

        if result.returncode == 0:
            log.info("deploy SUCCESS (commit=%s)", commit)
        else:
            log.error("deploy FAILED (commit=%s exit=%d)", commit, result.returncode)

    def do_GET(self):
        if self.path == "/health":
            self._respond(200, "ok")
        else:
            self._respond(404, "not found")


def main():
    parser = argparse.ArgumentParser(description="JEBAT auto-deploy webhook")
    parser.add_argument("--port", type=int, default=8081, help="listen port")
    parser.add_argument("--secret", default=os.getenv("GITHUB_WEBHOOK_SECRET", ""), help="GitHub webhook secret")
    parser.add_argument("--host", default="127.0.0.1", help="bind address")
    args = parser.parse_args()

    if not args.secret:
        log.error("Fatal: webhook secret is required (--secret or GITHUB_WEBHOOK_SECRET env)")
        sys.exit(1)

    DeployHandler.secret = args.secret
    if not os.path.exists(DEPLOY_SCRIPT):
        log.error("deploy script not found: %s", DEPLOY_SCRIPT)
        sys.exit(1)

    server = HTTPServer((args.host, args.port), DeployHandler)
    log.info(
        "listening on %s:%s  secret=%s  script=%s",
        args.host, args.port,
        "yes" if args.secret else "no",
        DEPLOY_SCRIPT,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
        log.info("shutdown")


if __name__ == "__main__":
    main()
