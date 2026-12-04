# clab_connector/cli/main.py

import logging
from collections.abc import Callable
from enum import StrEnum
from functools import wraps
from pathlib import Path
from typing import ParamSpec, TypeVar

import typer
import urllib3
from rich import print as rprint

from clab_connector.cli.common import create_eda_client
from clab_connector.cli.versioning import (
    AUTO_VERSION_CHECK_TIMEOUT,
    EXPLICIT_VERSION_CHECK_TIMEOUT,
    LATEST_RELEASE_URL,
    REPO_URL,
    UPGRADE_COMMAND,
    fetch_latest_release_tag,
    get_cli_version,
    get_upgrade_notice,
    is_newer_version,
)
from clab_connector.models.c9s import parse_c9s_topology
from clab_connector.models.topology import Topology, parse_topology_file
from clab_connector.services.export.topology_exporter import TopologyExporter
from clab_connector.services.integration.topology_integrator import (
    TopologyIntegrator,
)
from clab_connector.services.manifest.manifest_generator import ManifestGenerator
from clab_connector.services.removal.topology_remover import TopologyRemover
from clab_connector.services.status.node_sync_checker import NodeSyncChecker
from clab_connector.utils.exceptions import ClabConnectorError
from clab_connector.utils.logging_config import setup_logging

# Disable urllib3 warnings (optional)
urllib3.disable_warnings()

SUPPORTED_KINDS = ["nokia_srlinux", "nokia_sros", "nokia_srsim", "arista_ceos"]
NODE_DISPLAY_LIMIT = 5

P = ParamSpec("P")
T = TypeVar("T")


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class InterfaceEncapsulation(StrEnum):
    UNTAGGED = "untagged"
    DOT1Q = "dot1q"


app = typer.Typer(
    name="clab-connector",
    help="Integrate or remove an existing containerlab topology with EDA (Event-Driven Automation)",
    add_completion=True,
)

version_app = typer.Typer(
    name="version",
    help="Show clab-connector version or check for updates",
    invoke_without_command=True,
    no_args_is_help=False,
)

log_level_option = typer.Option(
    LogLevel.INFO,
    "--log-level",
    "-l",
    help="Set logging level",
)

log_file_option = typer.Option(
    None,
    "--log-file",
    "-f",
    help="Optional log file path",
)

edge_encapsulation_option = typer.Option(
    None,
    "--edge-encapsulation",
    help="Encapsulation type for generated edge interfaces",
    case_sensitive=False,
)

isl_encapsulation_option = typer.Option(
    None,
    "--isl-encapsulation",
    help="Encapsulation type for generated inter-switch link interfaces",
    case_sensitive=False,
)


def print_cli_version() -> None:
    """Print the installed CLI version for command diagnostics."""

    typer.echo(f"clab-connector version: {get_cli_version()}", err=True)


def print_upgrade_notice(timeout: float = AUTO_VERSION_CHECK_TIMEOUT) -> None:
    """Print a newer-version notice when one is available."""

    notice = get_upgrade_notice(timeout=timeout)
    if notice:
        typer.echo(notice, err=True)


def with_cli_lifecycle(command: Callable[P, T]) -> Callable[P, T]:
    """Add common version diagnostics around a CLI command."""

    @wraps(command)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
        print_cli_version()
        try:
            return command(*args, **kwargs)
        finally:
            print_upgrade_notice()

    return wrapper


def complete_json_files(
    _ctx: typer.Context, _param: typer.Option, incomplete: str
) -> list[str]:
    """Complete JSON file paths for CLI autocomplete."""

    current = Path(incomplete) if incomplete else Path.cwd()
    if not current.is_dir():
        current = current.parent
    return [str(path) for path in current.glob("*.json") if incomplete in str(path)]


def complete_eda_url(
    _ctx: typer.Context, _param: typer.Option, incomplete: str
) -> list[str]:
    """
    Complete EDA URL for CLI autocomplete.
    """
    if not incomplete:
        return ["https://"]
    if not incomplete.startswith("https://"):
        return ["https://" + incomplete]
    return []


topology_data_option = typer.Option(
    None,
    "--topology-data",
    "-t",
    help="Path to containerlab topology JSON file",
    exists=True,
    file_okay=True,
    dir_okay=False,
    readable=True,
    shell_complete=complete_json_files,
)

c9s_namespace_option = typer.Option(
    None,
    "--c9s-namespace",
    help="Namespace of a clabernetes (c9s) lab to read instead of a topology JSON file",
)

c9s_topology_option = typer.Option(
    None,
    "--c9s-topology",
    help="Name of the c9s Topology, when the namespace holds more than one",
)

c9s_context_option = typer.Option(
    None,
    "--c9s-context",
    help="kubeconfig context of the cluster running the c9s lab (default: current)",
)


def read_c9s_topology(
    topology_data: Path | None,
    c9s_namespace: str | None,
    c9s_topology: str | None = None,
    c9s_context: str | None = None,
    namespace_override: str | None = None,
    require_addresses: bool = True,
) -> Topology | None:
    """Return the topology of the selected c9s lab.

    Returns None when a containerlab topology file is the topology source.
    """

    if (topology_data is None) == (c9s_namespace is None):
        raise ClabConnectorError(
            "Provide either --topology-data or --c9s-namespace as the topology source"
        )
    if c9s_namespace is None:
        if c9s_topology or c9s_context:
            raise ClabConnectorError(
                "--c9s-topology and --c9s-context require --c9s-namespace"
            )
        return None
    return parse_c9s_topology(
        c9s_namespace,
        c9s_topology=c9s_topology,
        context=c9s_context,
        namespace=namespace_override,
        require_addresses=require_addresses,
    )


@app.command(name="integrate", help="Integrate containerlab with EDA")
@with_cli_lifecycle
def integrate_cmd(  # noqa: PLR0913, PLR0917
    topology_data: Path | None = topology_data_option,
    c9s_namespace: str | None = c9s_namespace_option,
    c9s_topology: str | None = c9s_topology_option,
    c9s_context: str | None = c9s_context_option,
    eda_url: str = typer.Option(
        ...,
        "--eda-url",
        "-e",
        help="EDA deployment URL (hostname or IP)",
        shell_complete=complete_eda_url,
    ),
    eda_user: str = typer.Option(
        "admin", "--eda-user", help="EDA username (realm='eda')"
    ),
    eda_password: str = typer.Option(
        "admin", "--eda-password", help="EDA user password (realm='eda')"
    ),
    kc_user: str = typer.Option(
        "admin", "--kc-user", help="Keycloak master realm admin user (default: admin)"
    ),
    kc_password: str = typer.Option(
        "admin",
        "--kc-password",
        help="Keycloak master realm admin password (default: admin)",
    ),
    kc_secret: str | None = typer.Option(
        None,
        "--kc-secret",
        help="If given, use this as the EDA client secret and skip Keycloak admin flow",
    ),
    namespace_override: str | None = typer.Option(
        None,
        "--namespace",
        "-n",
        help="Namespace to use instead of deriving from the topology name",
    ),
    log_level: LogLevel = log_level_option,
    log_file: str | None = log_file_option,
    verify: bool = typer.Option(False, "--verify", help="Enable TLS cert verification"),
    skip_edge_intfs: bool = typer.Option(
        False,
        "--skip-edge-intfs",
        help="Skip creation of edge links and their interfaces",
    ),
    enable_sync_check: bool = typer.Option(
        True,
        "--enable-sync-check/--disable-sync-check",
        help="Enable/disable node synchronization checking after integration",
    ),
    sync_timeout: int = typer.Option(
        90,
        "--sync-timeout",
        help="Timeout for node synchronization check in seconds",
    ),
    edge_encapsulation: InterfaceEncapsulation | None = edge_encapsulation_option,
    isl_encapsulation: InterfaceEncapsulation | None = isl_encapsulation_option,
):
    """CLI command to integrate a containerlab topology with EDA."""

    # Set up logging now
    setup_logging(log_level.value, log_file)
    logger = logging.getLogger(__name__)
    logger.warning(f"Supported containerlab kinds are: {SUPPORTED_KINDS}")

    # Construct a small Args-like object to pass around (optional)
    class Args:
        pass

    args = Args()
    args.topology_data = topology_data
    args.c9s_namespace = c9s_namespace
    args.c9s_topology = c9s_topology
    args.c9s_context = c9s_context
    args.eda_url = eda_url
    args.eda_user = eda_user
    args.eda_password = eda_password
    args.kc_user = kc_user
    args.kc_password = kc_password
    args.kc_secret = kc_secret
    args.namespace_override = namespace_override
    args.verify = verify
    args.skip_edge_intfs = skip_edge_intfs
    args.enable_sync_check = enable_sync_check
    args.sync_timeout = sync_timeout
    if edge_encapsulation and edge_encapsulation != InterfaceEncapsulation.UNTAGGED:
        args.edge_encapsulation = edge_encapsulation.value
    else:
        args.edge_encapsulation = None
    if isl_encapsulation and isl_encapsulation != InterfaceEncapsulation.UNTAGGED:
        args.isl_encapsulation = isl_encapsulation.value
    else:
        args.isl_encapsulation = None

    def execute_integration(a):
        topology = read_c9s_topology(
            a.topology_data,
            a.c9s_namespace,
            a.c9s_topology,
            a.c9s_context,
            a.namespace_override,
        )
        eda_client = create_eda_client(
            eda_url=a.eda_url,
            eda_user=a.eda_user,
            eda_password=a.eda_password,
            kc_secret=a.kc_secret,
            kc_user=a.kc_user,
            kc_password=a.kc_password,
            verify=a.verify,
        )

        integrator = TopologyIntegrator(
            eda_client,
            enable_sync_checking=a.enable_sync_check,
            sync_timeout=a.sync_timeout,
        )
        integrator.run(
            topology_file=a.topology_data,
            topology=topology,
            skip_edge_intfs=a.skip_edge_intfs,
            namespace_override=a.namespace_override,
            edge_encapsulation=a.edge_encapsulation,
            isl_encapsulation=a.isl_encapsulation,
        )

    try:
        execute_integration(args)
    except Exception as e:
        rprint(f"[red]Error: {e!s}[/red]")
        raise typer.Exit(code=1) from e


@app.command(name="remove", help="Remove containerlab integration from EDA")
@with_cli_lifecycle
def remove_cmd(
    topology_data: Path | None = topology_data_option,
    c9s_namespace: str | None = c9s_namespace_option,
    c9s_topology: str | None = c9s_topology_option,
    c9s_context: str | None = c9s_context_option,
    eda_url: str = typer.Option(..., "--eda-url", "-e", help="EDA deployment hostname"),
    eda_user: str = typer.Option(
        "admin", "--eda-user", help="EDA username (realm='eda')"
    ),
    eda_password: str = typer.Option(
        "admin", "--eda-password", help="EDA user password (realm='eda')"
    ),
    # Keycloak options
    kc_user: str = typer.Option(
        "admin", "--kc-user", help="Keycloak master realm admin user (default: admin)"
    ),
    kc_password: str = typer.Option(
        "admin",
        "--kc-password",
        help="Keycloak master realm admin password (default: admin)",
    ),
    kc_secret: str | None = typer.Option(
        None,
        "--kc-secret",
        help="If given, use this as the EDA client secret and skip Keycloak admin flow",
    ),
    namespace_override: str | None = typer.Option(
        None,
        "--namespace",
        "-n",
        help="Namespace to use instead of deriving from the topology name",
    ),
    log_level: LogLevel = log_level_option,
    log_file: str | None = log_file_option,
    verify: bool = typer.Option(False, "--verify", help="Enable TLS cert verification"),
):
    """Remove EDA integration (delete the namespace)."""

    # Set up logging
    setup_logging(log_level.value, log_file)

    class Args:
        pass

    args = Args()
    args.topology_data = topology_data
    args.c9s_namespace = c9s_namespace
    args.c9s_topology = c9s_topology
    args.c9s_context = c9s_context
    args.eda_url = eda_url
    args.eda_user = eda_user
    args.eda_password = eda_password
    args.kc_user = kc_user
    args.kc_password = kc_password
    args.kc_secret = kc_secret
    args.namespace_override = namespace_override
    args.verify = verify

    def execute_removal(a):
        topology = read_c9s_topology(
            a.topology_data,
            a.c9s_namespace,
            a.c9s_topology,
            a.c9s_context,
            a.namespace_override,
            require_addresses=False,
        )
        eda_client = create_eda_client(
            eda_url=a.eda_url,
            eda_user=a.eda_user,
            eda_password=a.eda_password,
            kc_secret=a.kc_secret,
            kc_user=a.kc_user,
            kc_password=a.kc_password,
            verify=a.verify,
        )
        remover = TopologyRemover(eda_client)
        remover.run(
            topology_file=a.topology_data,
            namespace_override=a.namespace_override,
            topology=topology,
        )

    try:
        execute_removal(args)
    except Exception as e:
        rprint(f"[red]Error: {e!s}[/red]")
        raise typer.Exit(code=1) from e


@app.command(
    name="export-lab",
    help="Export an EDA-managed topology from a namespace to a .clab.yaml file",
)
@with_cli_lifecycle
def export_lab_cmd(
    namespace: str = typer.Option(
        ...,
        "--namespace",
        "-n",
        help="Kubernetes namespace containing toponodes/topolinks",
    ),
    output_file: str | None = typer.Option(
        None, "--output", "-o", help="Output .clab.yaml file path"
    ),
    log_level: LogLevel = log_level_option,
    log_file: str | None = log_file_option,
):
    """Fetch EDA toponodes & topolinks and save them as a .clab.yaml file."""

    setup_logging(log_level.value, log_file)
    logger = logging.getLogger(__name__)

    if not output_file:
        output_file = f"{namespace}.clab.yaml"

    exporter = TopologyExporter(namespace, output_file, logger)
    try:
        exporter.run()
    except Exception as e:
        logger.error(f"Failed to export lab from namespace '{namespace}': {e}")
        raise typer.Exit(code=1) from e


@app.command(
    name="generate-crs",
    help="Generate CR YAML manifests from a containerlab topology without applying them to EDA.",
)
@with_cli_lifecycle
def generate_crs_cmd(
    topology_data: Path | None = topology_data_option,
    c9s_namespace: str | None = c9s_namespace_option,
    c9s_topology: str | None = c9s_topology_option,
    c9s_context: str | None = c9s_context_option,
    output_file: str | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Output file path for a combined manifest; if --separate is used, this is the output directory",
    ),
    separate: bool = typer.Option(
        False,
        "--separate",
        help="Generate separate YAML files for each CR instead of one combined file",
    ),
    namespace_override: str | None = typer.Option(
        None,
        "--namespace",
        "-n",
        help="Namespace to use instead of deriving from the topology name",
    ),
    log_level: LogLevel = log_level_option,
    log_file: str | None = log_file_option,
    skip_edge_intfs: bool = typer.Option(
        False,
        "--skip-edge-intfs",
        help="Skip creation of edge links and their interfaces",
    ),
    edge_encapsulation: InterfaceEncapsulation | None = edge_encapsulation_option,
    isl_encapsulation: InterfaceEncapsulation | None = isl_encapsulation_option,
):
    """
    Generate the CR YAML manifests (artifacts, init, node security profile,
    node user group/user, node profiles, toponodes, topolink interfaces, and topolinks)
    from the given containerlab topology file.

    The manifests can be written as one combined YAML file (default) or as separate files
    (if --separate is specified).
    """

    setup_logging(log_level.value, log_file)

    try:
        generator = ManifestGenerator(
            str(topology_data) if topology_data else None,
            topology=read_c9s_topology(
                topology_data,
                c9s_namespace,
                c9s_topology,
                c9s_context,
                namespace_override,
            ),
            output=output_file,
            separate=separate,
            skip_edge_intfs=skip_edge_intfs,
            namespace=namespace_override,
            edge_encapsulation=(
                edge_encapsulation.value
                if edge_encapsulation
                and edge_encapsulation != InterfaceEncapsulation.UNTAGGED
                else None
            ),
            isl_encapsulation=(
                isl_encapsulation.value
                if isl_encapsulation
                and isl_encapsulation != InterfaceEncapsulation.UNTAGGED
                else None
            ),
        )
        generator.generate()
        generator.output_manifests()
    except Exception as e:
        rprint(f"[red]Error: {e!s}[/red]")
        raise typer.Exit(code=1) from e


@app.command(name="check-sync", help="Check synchronization status of nodes in EDA")
@with_cli_lifecycle
def check_sync_cmd(  # noqa: PLR0913, PLR0917
    topology_data: Path | None = topology_data_option,
    c9s_namespace: str | None = c9s_namespace_option,
    c9s_topology: str | None = c9s_topology_option,
    c9s_context: str | None = c9s_context_option,
    eda_url: str = typer.Option(
        ...,
        "--eda-url",
        "-e",
        help="EDA deployment URL (hostname or IP)",
        shell_complete=complete_eda_url,
    ),
    eda_user: str = typer.Option(
        "admin", "--eda-user", help="EDA username (realm='eda')"
    ),
    eda_password: str = typer.Option(
        "admin", "--eda-password", help="EDA user password (realm='eda')"
    ),
    kc_user: str = typer.Option(
        "admin", "--kc-user", help="Keycloak master realm admin user (default: admin)"
    ),
    kc_password: str = typer.Option(
        "admin",
        "--kc-password",
        help="Keycloak master realm admin password (default: admin)",
    ),
    kc_secret: str | None = typer.Option(
        None,
        "--kc-secret",
        help="If given, use this as the EDA client secret and skip Keycloak admin flow",
    ),
    log_level: LogLevel = log_level_option,
    log_file: str | None = log_file_option,
    verify: bool = typer.Option(False, "--verify", help="Enable TLS cert verification"),
    wait: bool = typer.Option(False, "--wait", help="Wait for all nodes to be ready"),
    timeout: int = typer.Option(90, "--timeout", help="Timeout for waiting (seconds)"),
    namespace_override: str | None = typer.Option(
        None,
        "--namespace",
        help="Override the namespace (instead of deriving from topology)",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Show detailed information about node status, API sources, and more",
    ),
):
    """Check the synchronization status of nodes in EDA."""

    # Set up logging
    setup_logging(log_level.value, log_file)
    logger = logging.getLogger(__name__)

    try:
        # Parse topology to get node names
        topology = read_c9s_topology(
            topology_data,
            c9s_namespace,
            c9s_topology,
            c9s_context,
            namespace_override,
            require_addresses=False,
        ) or parse_topology_file(str(topology_data), namespace=namespace_override)
        node_names = [node.get_node_name(topology) for node in topology.nodes]
        namespace = topology.namespace

        logger.info(f"Topology name: '{topology.name}'")
        logger.info(
            f"Using namespace: '{namespace}'"
            + (" (overridden)" if topology.namespace_overridden else " (from topology)")
        )
        logger.info(
            f"Node names: {node_names[:NODE_DISPLAY_LIMIT]}"
            f"{'...' if len(node_names) > NODE_DISPLAY_LIMIT else ''}"
        )

        # Create EDA client
        eda_client = create_eda_client(
            eda_url=eda_url,
            eda_user=eda_user,
            eda_password=eda_password,
            kc_secret=kc_secret,
            kc_user=kc_user,
            kc_password=kc_password,
            verify=verify,
        )

        # Create sync checker
        sync_checker = NodeSyncChecker(eda_client, namespace)

        # Check if any nodes are found and suggest alternatives if not
        if wait:
            logger.info(
                f"Waiting for {len(node_names)} nodes to be ready (timeout: {timeout}s)"
            )
            success = sync_checker.wait_for_nodes_ready(
                node_names, timeout=timeout, verbose=verbose, use_log_view=False
            )
            if not success:
                raise typer.Exit(code=1)
        else:
            # Use the new detailed status display method instead of the older approach
            sync_checker.display_detailed_status(node_names, verbose)

            # Get summary for exit code handling
            summary = sync_checker.get_sync_summary(node_names)

            # If all nodes are unknown, suggest namespace alternatives
            if summary["unknown_nodes"] == summary["total_nodes"]:
                available_namespaces = sync_checker.list_available_namespaces()
                if available_namespaces:
                    suggested_namespace = sync_checker.suggest_correct_namespace(
                        namespace
                    )
                    rprint(
                        "\n[yellow]Warning: All nodes are unknown. This might indicate the wrong namespace.[/yellow]"
                    )
                    rprint(f"Current namespace: [dim]{namespace}[/dim]")
                    rprint(
                        f"Available clab namespaces: [dim]{', '.join(available_namespaces)}[/dim]"
                    )
                    if suggested_namespace and suggested_namespace != namespace:
                        rprint(
                            f"Suggested namespace: [green]{suggested_namespace}[/green]"
                        )
                        rprint(
                            f"\nTry: [dim]clab-connector check-sync -t {topology_data} -e {eda_url} --namespace {suggested_namespace}[/dim]"
                        )
                else:
                    rprint(
                        "\n[yellow]Warning: All nodes are unknown and no clab namespaces found via EDA API.[/yellow]"
                    )
                    rprint(
                        "Check if the EDA connection is working and the namespace exists."
                    )

            # Set exit code based on status
            if summary["error_nodes"] > 0:
                raise typer.Exit(code=1)
            elif summary["ready_nodes"] < summary["total_nodes"]:
                raise typer.Exit(code=2)  # Some nodes not ready yet

    except Exception as e:
        rprint(f"[red]Error: {e!s}[/red]")
        raise typer.Exit(code=1) from e


@version_app.callback(invoke_without_command=True)
def version_cmd(
    ctx: typer.Context,
    short: bool = typer.Option(
        False,
        "--short",
        "-s",
        help="Print just the version number",
    ),
):
    """Show the installed clab-connector CLI version."""

    if ctx.invoked_subcommand:
        return

    cli_version = get_cli_version()
    if short:
        typer.echo(cli_version)
        return

    typer.echo("clab-connector")
    typer.echo(f"    version: {cli_version}")
    typer.echo(f"     source: {REPO_URL}")
    typer.echo(f"     latest: {LATEST_RELEASE_URL}")


@version_app.command(name="check", help="Check if a new clab-connector version exists")
def version_check_cmd():
    """Check GitHub releases/latest for a newer clab-connector release."""

    current_version = get_cli_version()
    latest_version = fetch_latest_release_tag(timeout=EXPLICIT_VERSION_CHECK_TIMEOUT)

    if not latest_version:
        typer.echo("Failed fetching latest clab-connector version information")
        return

    if is_newer_version(current_version, latest_version):
        typer.echo(
            f"A newer clab-connector version ({latest_version}) is available. "
            f"Upgrade with: {UPGRADE_COMMAND}"
        )
        return

    typer.echo(f"You are on the latest clab-connector version ({current_version})")


app.add_typer(version_app)


if __name__ == "__main__":
    app()
