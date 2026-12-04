"""Command line: ``netbox-sot validate``."""

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from netbox_sot_bootstrap.validate import Severity, validate_dataset

app = typer.Typer(
    help="Validate and load a NetBox Source of Truth from version-controlled CSV data.",
    no_args_is_help=True,
    add_completion=False,
)


@app.callback()
def main() -> None:
    """Validate and load a NetBox Source of Truth from version-controlled CSV data."""


@app.command()
def validate(
    data_dir: Annotated[
        Path,
        typer.Option("--data-dir", "-d", help="Folder that holds the NN_*.csv files."),
    ] = Path("data"),
) -> None:
    """Check data/ offline. Exits 1 if there are errors (warnings alone exit 0)."""
    console = Console()
    if not data_dir.is_dir():
        console.print(f"[red]error:[/] {data_dir} is not a folder")
        raise typer.Exit(2)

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
