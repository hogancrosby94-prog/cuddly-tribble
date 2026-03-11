"""CLI commands for the case file management system."""

import click
from datetime import date
from tabulate import tabulate

from .database import (
    Case,
    CASE_TYPES,
    STATUSES,
    SORT_FIELDS,
    init_db,
    add_case,
    get_case,
    list_cases,
    update_case,
    delete_case,
    get_stale_cases,
    load_config,
    save_config,
)
from .notifier import send_reminder


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _case_table(cases: list[Case], show_notes: bool = False) -> str:
    headers = ["Case #", "Client", "Type", "Status", "Attorney", "Opened", "Last Updated", "Days Since Update"]
    rows = []
    for c in cases:
        days = c.days_since_update()
        rows.append([
            c.case_number,
            c.client_name,
            c.case_type,
            c.status,
            c.attorney or "—",
            c.date_opened,
            c.last_updated,
            days,
        ])
    return tabulate(rows, headers=headers, tablefmt="rounded_outline")


def _require_case(case_number: str) -> Case:
    c = get_case(case_number)
    if not c:
        raise click.ClickException(f"Case '{case_number}' not found.")
    return c


def _prompt_choice(prompt: str, choices: list[str], default: str = None) -> str:
    click.echo(f"\n{prompt}")
    for i, ch in enumerate(choices, 1):
        marker = " (default)" if ch == default else ""
        click.echo(f"  {i}. {ch}{marker}")
    while True:
        raw = click.prompt(
            "Enter number",
            default=str(choices.index(default) + 1) if default and default in choices else "1",
        )
        try:
            idx = int(raw) - 1
            if 0 <= idx < len(choices):
                return choices[idx]
        except ValueError:
            pass
        click.echo("  Invalid choice, please try again.")


# ---------------------------------------------------------------------------
# Root group
# ---------------------------------------------------------------------------

@click.group()
def cli():
    """PI Case File Management System\n
    Manage, sort, and track plaintiff personal injury case files.
    Run any command with --help for details.
    """
    init_db()


# ---------------------------------------------------------------------------
# add
# ---------------------------------------------------------------------------

@cli.command()
@click.option("--case-number", "-n", help="Unique case identifier (e.g. 2024-PI-001)")
@click.option("--client", "-c", help="Client full name")
@click.option("--attorney", "-a", help="Assigned attorney name")
@click.option("--description", "-d", help="Brief case description")
def add(case_number, client, attorney, description):
    """Add a new case file."""
    click.echo("\n--- New Case File ---")

    if not case_number:
        case_number = click.prompt("Case number (e.g. 2024-PI-001)")
    if get_case(case_number):
        raise click.ClickException(f"Case '{case_number}' already exists.")

    if not client:
        client = click.prompt("Client full name")

    case_type = _prompt_choice("Case type:", CASE_TYPES, default="Auto Accident")
    status = _prompt_choice("Status:", STATUSES, default="Active")

    if not attorney:
        attorney = click.prompt("Assigned attorney", default="")
    if description is None:
        description = click.prompt("Short description", default="")

    notes = click.prompt("Initial notes", default="")
    today = date.today().isoformat()

    new_case = Case(
        case_number=case_number,
        client_name=client,
        case_type=case_type,
        status=status,
        date_opened=today,
        last_updated=today,
        attorney=attorney,
        description=description,
        notes=notes,
    )
    add_case(new_case)
    click.echo(f"\nCase {case_number} created successfully.")


# ---------------------------------------------------------------------------
# list
# ---------------------------------------------------------------------------

@cli.command("list")
@click.option(
    "--sort-by", "-s",
    default="updated",
    show_default=True,
    type=click.Choice(list(SORT_FIELDS.keys()), case_sensitive=False),
    help="Field to sort by.",
)
@click.option(
    "--order", "-o",
    default="asc",
    show_default=True,
    type=click.Choice(["asc", "desc"], case_sensitive=False),
    help="Sort direction.",
)
@click.option("--status", help="Filter by status (e.g. Active, Settled).")
@click.option("--attorney", help="Filter by attorney name (partial match).")
@click.option("--type", "case_type", help="Filter by case type (partial match).")
def list_cmd(sort_by, order, status, attorney, case_type):
    """List and sort case files."""
    cases = list_cases(sort_by=sort_by, order=order, status=status, attorney=attorney, case_type=case_type)
    if not cases:
        click.echo("No cases found matching the given filters.")
        return
    click.echo(f"\n{len(cases)} case(s) found:\n")
    click.echo(_case_table(cases))


# ---------------------------------------------------------------------------
# view
# ---------------------------------------------------------------------------

@cli.command()
@click.argument("case_number")
def view(case_number):
    """View full details for a single case."""
    c = _require_case(case_number)
    click.echo(f"""
╔══════════════════════════════════════════════════════════════╗
  Case File: {c.case_number}
╚══════════════════════════════════════════════════════════════╝
  Client:       {c.client_name}
  Type:         {c.case_type}
  Status:       {c.status}
  Attorney:     {c.attorney or '(unassigned)'}
  Date Opened:  {c.date_opened}
  Last Updated: {c.last_updated}  ({c.days_since_update()} day(s) ago)

  Description:
    {c.description or '(none)'}

  Notes:
    {c.notes or '(none)'}
""")


# ---------------------------------------------------------------------------
# update
# ---------------------------------------------------------------------------

@cli.command()
@click.argument("case_number")
@click.option("--client", help="Update client name.")
@click.option("--attorney", help="Update assigned attorney.")
@click.option("--status", help="Update case status.")
@click.option("--case-type", help="Update case type.")
@click.option("--description", help="Update description.")
@click.option("--notes", help="Update notes.")
def update(case_number, client, attorney, status, case_type, description, notes):
    """Update fields on an existing case (resets last-updated timestamp)."""
    _require_case(case_number)

    fields = {}
    if client:
        fields["client_name"] = client
    if attorney:
        fields["attorney"] = attorney
    if status:
        if status not in STATUSES:
            raise click.ClickException(f"Invalid status. Choose from: {', '.join(STATUSES)}")
        fields["status"] = status
    if case_type:
        fields["case_type"] = case_type
    if description:
        fields["description"] = description
    if notes:
        fields["notes"] = notes

    if not fields:
        # Interactive mode — prompt for what to change
        click.echo("No options provided. Entering interactive update mode.\n")
        update_map = {
            "client_name": ("Client name", client),
            "attorney": ("Attorney", attorney),
            "status": ("Status", status),
            "case_type": ("Case type", case_type),
            "description": ("Description", description),
            "notes": ("Notes", notes),
        }
        c = get_case(case_number)
        for field, (label, _) in update_map.items():
            current = getattr(c, field)
            val = click.prompt(f"{label}", default=current)
            if val != current:
                fields[field] = val

    if not fields:
        click.echo("No changes made.")
        return

    updated = update_case(case_number, fields)
    click.echo(f"\nCase {case_number} updated. Last updated: {updated.last_updated}")


# ---------------------------------------------------------------------------
# delete
# ---------------------------------------------------------------------------

@cli.command()
@click.argument("case_number")
@click.confirmation_option(prompt="Are you sure you want to permanently delete this case?")
def delete(case_number):
    """Permanently delete a case file."""
    _require_case(case_number)
    delete_case(case_number)
    click.echo(f"Case {case_number} deleted.")


# ---------------------------------------------------------------------------
# flag
# ---------------------------------------------------------------------------

@cli.command()
@click.option(
    "--days", "-d",
    type=int,
    default=None,
    help="Days without update to flag (overrides config).",
)
def flag(days):
    """Show cases that haven't been updated within the threshold period."""
    cfg = load_config()
    threshold = days if days is not None else cfg["stale_threshold_days"]
    stale = get_stale_cases(threshold)

    if not stale:
        click.echo(f"\nNo stale cases found (threshold: {threshold} days). All active cases are up to date.")
        return

    click.echo(f"\n{len(stale)} stale case(s) not updated in {threshold}+ days:\n")
    click.echo(_case_table(stale))


# ---------------------------------------------------------------------------
# remind
# ---------------------------------------------------------------------------

@cli.command()
@click.option(
    "--days", "-d",
    type=int,
    default=None,
    help="Days without update to trigger reminder (overrides config).",
)
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Preview the email without actually sending it.",
)
def remind(days, dry_run):
    """Send an email reminder for all stale cases."""
    cfg = load_config()
    threshold = days if days is not None else cfg["stale_threshold_days"]

    if not dry_run:
        if not cfg.get("smtp_user") or not cfg.get("smtp_password"):
            raise click.ClickException(
                "Email credentials not configured. Run `config` first, or use --dry-run to preview."
            )
        if not cfg.get("email_to"):
            raise click.ClickException(
                "No recipient address configured. Run `config` to set email_to."
            )

    stale = get_stale_cases(threshold)
    click.echo(f"\n{len(stale)} stale case(s) found (threshold: {threshold} days).")

    result = send_reminder(stale, threshold, cfg, dry_run=dry_run)

    if result["success"]:
        click.echo(result["message"])
    else:
        raise click.ClickException(result["message"])


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

@cli.command("config")
@click.option("--show", is_flag=True, help="Display current configuration.")
@click.option("--threshold", type=int, help="Stale threshold in days.")
@click.option("--smtp-host", help="SMTP server hostname.")
@click.option("--smtp-port", type=int, help="SMTP server port.")
@click.option("--smtp-user", help="SMTP login username / email address.")
@click.option("--smtp-password", help="SMTP login password or app password.")
@click.option("--email-from", help="Sender address shown in reminder emails.")
@click.option("--email-to", multiple=True, help="Recipient address(es) for reminders (repeatable).")
def config_cmd(show, threshold, smtp_host, smtp_port, smtp_user, smtp_password, email_from, email_to):
    """View or update system configuration (email, stale threshold)."""
    cfg = load_config()

    if show or not any([threshold, smtp_host, smtp_port, smtp_user, smtp_password, email_from, email_to]):
        click.echo("\nCurrent configuration:")
        click.echo(f"  stale_threshold_days : {cfg['stale_threshold_days']}")
        click.echo(f"  smtp_host            : {cfg['smtp_host']}")
        click.echo(f"  smtp_port            : {cfg['smtp_port']}")
        click.echo(f"  smtp_user            : {cfg['smtp_user'] or '(not set)'}")
        click.echo(f"  smtp_password        : {'***' if cfg['smtp_password'] else '(not set)'}")
        click.echo(f"  email_from           : {cfg['email_from'] or '(not set)'}")
        click.echo(f"  email_to             : {', '.join(cfg['email_to']) or '(not set)'}")
        return

    if threshold is not None:
        cfg["stale_threshold_days"] = threshold
    if smtp_host:
        cfg["smtp_host"] = smtp_host
    if smtp_port:
        cfg["smtp_port"] = smtp_port
    if smtp_user:
        cfg["smtp_user"] = smtp_user
    if smtp_password:
        cfg["smtp_password"] = smtp_password
    if email_from:
        cfg["email_from"] = email_from
    if email_to:
        cfg["email_to"] = list(email_to)

    save_config(cfg)
    click.echo("Configuration saved.")
