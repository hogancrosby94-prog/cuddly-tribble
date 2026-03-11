"""Email notification module for stale case reminders."""

import smtplib
import textwrap
from datetime import date
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .database import Case


def _build_plain_text(cases: list["Case"], threshold_days: int) -> str:
    lines = [
        f"CASE FILE REMINDER — {date.today().isoformat()}",
        "=" * 60,
        f"The following cases have not been updated in {threshold_days}+ days",
        "and require your attention:",
        "",
    ]
    for c in cases:
        lines += [
            f"  Case #:    {c.case_number}",
            f"  Client:    {c.client_name}",
            f"  Type:      {c.case_type}",
            f"  Status:    {c.status}",
            f"  Attorney:  {c.attorney or '(unassigned)'}",
            f"  Opened:    {c.date_opened}",
            f"  Last Upd:  {c.last_updated}  ({c.days_since_update()} days ago)",
            f"  Notes:     {c.notes[:120] + '…' if len(c.notes) > 120 else c.notes or '—'}",
            "-" * 60,
        ]
    lines += [
        "",
        "Please log in to the Case Management System to review and",
        "update these files at your earliest convenience.",
    ]
    return "\n".join(lines)


def _build_html(cases: list["Case"], threshold_days: int) -> str:
    rows = ""
    for c in cases:
        days = c.days_since_update()
        badge_color = "#d9534f" if days >= threshold_days * 2 else "#f0ad4e"
        rows += f"""
        <tr>
          <td style="padding:8px;border:1px solid #ddd">{c.case_number}</td>
          <td style="padding:8px;border:1px solid #ddd">{c.client_name}</td>
          <td style="padding:8px;border:1px solid #ddd">{c.case_type}</td>
          <td style="padding:8px;border:1px solid #ddd">{c.status}</td>
          <td style="padding:8px;border:1px solid #ddd">{c.attorney or '<em>unassigned</em>'}</td>
          <td style="padding:8px;border:1px solid #ddd">{c.last_updated}</td>
          <td style="padding:8px;border:1px solid #ddd;text-align:center">
            <span style="background:{badge_color};color:#fff;padding:2px 8px;
                         border-radius:12px;font-weight:bold">{days}d</span>
          </td>
        </tr>"""

    return f"""<!DOCTYPE html>
<html>
<body style="font-family:Arial,sans-serif;color:#333;max-width:900px;margin:auto;padding:20px">
  <h2 style="color:#8b0000">&#9888; Case File Reminder — {date.today().isoformat()}</h2>
  <p>The following <strong>{len(cases)} case(s)</strong> have not been updated in
     <strong>{threshold_days}+ days</strong> and require your attention:</p>
  <table style="width:100%;border-collapse:collapse;font-size:14px">
    <thead>
      <tr style="background:#8b0000;color:#fff">
        <th style="padding:10px;text-align:left">Case #</th>
        <th style="padding:10px;text-align:left">Client</th>
        <th style="padding:10px;text-align:left">Type</th>
        <th style="padding:10px;text-align:left">Status</th>
        <th style="padding:10px;text-align:left">Attorney</th>
        <th style="padding:10px;text-align:left">Last Updated</th>
        <th style="padding:10px;text-align:center">Days Stale</th>
      </tr>
    </thead>
    <tbody>
      {rows}
    </tbody>
  </table>
  <p style="margin-top:20px;color:#666;font-size:13px">
    Please log in to the Case Management System to review and update these files
    at your earliest convenience.
  </p>
</body>
</html>"""


def send_reminder(
    cases: list["Case"],
    threshold_days: int,
    cfg: dict,
    dry_run: bool = False,
) -> dict:
    """
    Send an email reminder for stale cases.

    Returns a result dict with keys: success (bool), message (str).
    If dry_run=True, prints the email but does not send it.
    """
    if not cases:
        return {"success": True, "message": "No stale cases — nothing to send."}

    recipients = cfg.get("email_to", [])

    subject = (
        f"[PI Case Reminder] {len(cases)} case(s) require review — {date.today().isoformat()}"
    )
    plain = _build_plain_text(cases, threshold_days)
    html = _build_html(cases, threshold_days)

    if not dry_run and not recipients:
        return {"success": False, "message": "No recipient email addresses configured. Run `config` to set email_to."}

    if dry_run:
        print("=" * 70)
        print("DRY RUN — Email would be sent to:", ", ".join(recipients))
        print(f"Subject: {subject}")
        print("=" * 70)
        print(plain)
        return {"success": True, "message": "Dry run complete. No email sent."}

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = cfg.get("email_from") or cfg.get("smtp_user", "")
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(plain, "plain"))
    msg.attach(MIMEText(html, "html"))

    try:
        with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"]) as server:
            server.ehlo()
            server.starttls()
            server.login(cfg["smtp_user"], cfg["smtp_password"])
            server.sendmail(msg["From"], recipients, msg.as_string())
        return {
            "success": True,
            "message": f"Reminder sent to {', '.join(recipients)} for {len(cases)} case(s).",
        }
    except smtplib.SMTPAuthenticationError:
        return {"success": False, "message": "SMTP authentication failed. Check smtp_user and smtp_password."}
    except smtplib.SMTPException as exc:
        return {"success": False, "message": f"SMTP error: {exc}"}
    except OSError as exc:
        return {"success": False, "message": f"Network error: {exc}"}
