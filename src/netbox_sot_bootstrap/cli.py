"""Command line: ``netbox-sot validate`` · ``plan`` · ``apply``."""

from pathlib import Path
from typing import Annotated, NoReturn

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from netbox_sot_bootstrap import __version__
from netbox_sot_bootstrap.engine import Action, FilePlan, LoadError, Plan, apply_changes, make_plan
from netbox_sot_bootstrap.netbox import Api, NetBoxError, Settings, connect
from netbox_sot_bootstrap.specs import SPECS
from netbox_sot_bootstrap.validate import Severity, validate_dataset

app = typer.Typer(
    help="Validate and load a NetBox Source of Truth from version-controlled CSV data.",
    no_args_is_help=True,
    add_completion=False,
)

DataDir = Annotated[
    Path,
    typer.Option("--data-dir", "-d", help="Folder that holds the NN_*.csv files."),
]
Verbose = Annotated[
    bool,
    typer.Option("--verbose", "-v", help="List every object to create, not only the updates."),
]


def _show_version(value: bool) -> None:
    if value:
        Console().print(f"netbox-sot {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_show_version, is_eager=True, help="Show the version and exit."
        ),
    ] = False,
) -> None:
    """Validate and load a NetBox Source of Truth from version-controlled CSV data."""


def _check_folder(console: Console, data_dir: Path) -> None:
    if not data_dir.is_dir():
        console.print(f"[red]error:[/] {data_dir} is not a folder")
        raise typer.Exit(2)


@app.command()
def validate(data_dir: DataDir = Path("data")) -> None:
    """Check data/ offline. Exits 1 if there are errors (warnings alone exit 0)."""
    console = Console()
    _check_folder(console, data_dir)
    report = validate_dataset(data_dir)

    for name, count in report.rows_checked.items():
        # A folder (device_types/) or a file pattern (29_config_context_*.json) counts files.
        unit = "files" if name.endswith("/") or "*" in name else "rows"
        console.print(f"checked {name}: {count} {unit}")

    if report.issues:
        table = Table(show_lines=False)
        for heading in ("", "where", "column", "value", "problem"):
            table.add_column(heading, overflow="fold")
        for issue in report.issues:
            style = "red" if issue.severity is Severity.ERROR else "yellow"
            where = f"{issue.file}:{issue.line}" if issue.line else issue.file
            table.add_row(
                f"[{style}]{issue.severity}[/]", where, issue.column, issue.value, issue.message
            )
        console.print(table)

    errors, warnings = len(report.errors), len(report.warnings)
    colour = "red" if errors else "green"
    console.print(f"[{colour}]{errors} error(s)[/], {warnings} warning(s)")
    raise typer.Exit(1 if errors else 0)


# --- plan / apply --------------------------------------------------------------------------------


def _fail(console: Console, message: str, code: int = 1) -> NoReturn:
    console.print(f"[red]error:[/] {escape(message)}")
    raise typer.Exit(code)


def _preflight(console: Console, data_dir: Path) -> None:
    """Refuse to touch NetBox unless the validator passes: bad data fails before any API call."""
    _check_folder(console, data_dir)
    errors = validate_dataset(data_dir).errors
    if errors:
        _fail(
            console,
            f"{data_dir} has {len(errors)} error(s); run `netbox-sot validate` to see them. "
            "Nothing was sent to NetBox.",
        )


def _connect(console: Console) -> tuple[Api, str]:
    try:
        settings = Settings.from_env()
        return connect(settings), settings.url
    except NetBoxError as exc:
        _fail(console, str(exc), code=2)


def _summary_table(plan: Plan, columns: tuple[str, str, str]) -> Table:
    table = Table(show_lines=False)
    table.add_column("file")
    for heading in columns:
        table.add_column(heading, justify="right")
    for file in plan.files:
        table.add_row(
            file.label,
            str(file.count(Action.CREATE)),
            str(file.count(Action.UPDATE)),
            str(file.count(Action.UNCHANGED)),
        )
    return table


def _print_details(console: Console, files: list[FilePlan], verbose: bool) -> None:
    for file in files:
        for change in file.changes:
            # YAML rows (device types and their components) have no line number.
            where = f"{file.label}:{change.line}" if change.line else file.label
            if change.action is Action.UPDATE:
                console.print(f"[yellow]~[/] {where} {escape(change.label)}")
                for f in change.fields:
                    old, new = f.old or "(empty)", f.new or "(empty)"
                    console.print(f"    {f.name}: {escape(old)} -> {escape(new)}")
            elif change.action is Action.CREATE and verbose:
                console.print(f"[green]+[/] {where} {escape(change.label)}")


def _print_plan(console: Console, plan: Plan, data_dir: Path, verbose: bool) -> None:
    _print_details(console, plan.files, verbose)
    console.print(_summary_table(plan, ("create", "update", "unchanged")))
    for pattern in plan.missing:
        console.print(f"[yellow]skipped:[/] no {pattern} file in {data_dir}")

    # A data file that no spec reads (a new file, or a typo in a name) would be skipped silently.
    loaded = {path.name for file in plan.files for path in data_dir.glob(file.file)}
    unread = sorted(
        p.name for p in data_dir.iterdir() if p.suffix in {".csv", ".json"} and p.name not in loaded
    )
    if unread:
        console.print(f"[yellow]not loaded:[/] no loader reads {', '.join(unread)}")
    console.print(
        f"Plan: [green]{plan.total(Action.CREATE)} to create[/], "
        f"[yellow]{plan.total(Action.UPDATE)} to update[/], "
        f"{plan.total(Action.UNCHANGED)} unchanged."
    )


@app.command()
def plan(
    data_dir: DataDir = Path("data"),
    verbose: Verbose = False,
    detailed_exitcode: Annotated[
        bool,
        typer.Option(
            "--detailed-exitcode", help="Exit 2 when there are changes (0 = NetBox matches data/)."
        ),
    ] = False,
) -> None:
    """Show what `apply` would change in NetBox. Only reads; never writes."""
    console = Console()
    _preflight(console, data_dir)
    api, url = _connect(console)
    console.print(f"planning against {url}")
    try:
        result = make_plan(api, data_dir, SPECS)
    except (LoadError, NetBoxError) as exc:
        _fail(console, str(exc))
    _print_plan(console, result, data_dir, verbose)
    raise typer.Exit(2 if detailed_exitcode and result.has_changes else 0)


@app.command()
def apply(
    data_dir: DataDir = Path("data"),
    verbose: Verbose = False,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Apply without asking (for CI).")
    ] = False,
) -> None:
    """Create and update objects so NetBox matches data/. Never deletes anything."""
    console = Console()
    _preflight(console, data_dir)
    api, url = _connect(console)
    console.print(f"planning against {url}")
    try:
        planned = make_plan(api, data_dir, SPECS)
    except (LoadError, NetBoxError) as exc:
        _fail(console, str(exc))
    _print_plan(console, planned, data_dir, verbose)
    if not planned.has_changes:
        console.print("[green]No changes: NetBox already matches data/.[/]")
        raise typer.Exit(0)
    if not yes:
        typer.confirm(f"Apply these changes to {url}?", abort=True)

    def progress(file: FilePlan) -> None:
        created, updated = file.count(Action.CREATE), file.count(Action.UPDATE)
        console.print(f"{file.label}: {created} created, {updated} updated")

    try:
        done = apply_changes(api, data_dir, SPECS, on_file=progress)
    except (LoadError, NetBoxError) as exc:
        _fail(console, f"{exc}\nFiles before this one are loaded; fix the problem and re-run.")
    console.print(
        f"[green]Applied:[/] {done.total(Action.CREATE)} created, "
        f"{done.total(Action.UPDATE)} updated, {done.total(Action.UNCHANGED)} unchanged."
    )
