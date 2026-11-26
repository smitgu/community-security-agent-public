"""Nightly reconciliation: bank statement vs on-chain redemptions, emailed to finance."""
import os
import smtplib
import sys
from email.message import EmailMessage

import psycopg2
import requests
import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

with open(os.environ.get("RECON_CONFIG", "/etc/vantmoor/recon.yaml")) as fh:
    CONFIG = yaml.safe_load(fh)

session = requests.Session()
session.verify = CONFIG["bank"]["ca_bundle"]  # pinned bank CA bundle
session.headers["Authorization"] = f"Bearer {os.environ['BANK_API_TOKEN']}"

templates = Environment(
    loader=FileSystemLoader(os.path.join(os.path.dirname(__file__), "templates")),
    autoescape=select_autoescape(["html", "j2"]),
)


def fetch_statement(day: str) -> list[dict]:
    url = f"{CONFIG['bank']['base_url']}/v2/accounts/{CONFIG['bank']['account']}/statements"
    r = session.get(url, params={"date": day}, timeout=30)
    r.raise_for_status()
    return r.json()["entries"]


def fetch_redemptions(day: str) -> list[dict]:
    with psycopg2.connect(os.environ["RECON_DB_URL"]) as db, db.cursor() as cur:
        cur.execute("select key, merchant, amount_usdc from redemptions where day = %s", (day,))
        return [{"key": k, "merchant": m, "amount": a} for k, m, a in cur.fetchall()]


def main(day: str) -> None:
    bank = fetch_statement(day)
    chain = fetch_redemptions(day)
    diff = sum(e["amount"] for e in bank) - sum(x["amount"] for x in chain)
    html = templates.get_template("statement.html.j2").render(day=day, bank=bank, chain=chain, diff=diff)

    msg = EmailMessage()
    msg["Subject"] = f"Reconciliation {day}"
    msg["From"] = "recon@vantmoor.example"
    msg["To"] = CONFIG["report_to"]
    msg.add_alternative(html, subtype="html")
    with smtplib.SMTP(CONFIG["smtp"]["host"], 587) as s:
        s.starttls()
        s.send_message(msg)


if __name__ == "__main__":
    main(sys.argv[1])
