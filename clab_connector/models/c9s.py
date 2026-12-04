# clab_connector/models/c9s.py

"""Read a clabernetes (c9s) lab from its cluster as a containerlab topology."""

import ipaddress
import logging
import re

from clab_connector.clients.kubernetes.client import list_c9s_resources
from clab_connector.models.node.factory import KIND_MAPPING
from clab_connector.models.topology import Topology, parse_topology_data
from clab_connector.utils.exceptions import ClabConnectorError

logger = logging.getLogger(__name__)

C9S_LABEL_PREFIX = "c9s.run/"
TOPOLOGY_OWNER_LABEL = "c9s.run/topologyOwner"

# A c9s Node records a node type only when the lab sets one. These are the types
# containerlab uses otherwise.
DEFAULT_NODE_TYPES = {
    "nokia_srlinux": "ixr-d2l",
    "nokia_sros": "sr-1",
    "nokia_srsim": "sr-1",
}


# A c9s Link names interfaces the way the lab declares them. containerlab maps the
# vendor-style names of these kinds onto Linux interface names, the form a
# topology-data.json file carries.
SRL_INTERFACE = re.compile(r"ethernet-(\d+)/(\d+)(?:/(\d+))?")
SRSIM_INTERFACE = re.compile(r"(\d+)/(?:x(\d+)/)?(\d+)(?:/c(\d+))?/(\d+)")


def _linux_interface_name(kind: str, name: str) -> str:
    """Return the Linux interface name containerlab gives a declared interface."""
    if kind == "nokia_srlinux" and SRL_INTERFACE.fullmatch(name):
        return "e" + name.removeprefix("ethernet-").replace("/", "-")
    if kind == "nokia_srsim" and SRSIM_INTERFACE.fullmatch(name):
        return "e" + name.replace("/", "-")
    return name


def _owner(resource: dict) -> str:
    return str(resource["metadata"].get("labels", {}).get(TOPOLOGY_OWNER_LABEL, ""))


def _select_lab(
    namespace: str, nodes: list[dict], links: list[dict], topology: str | None
) -> tuple[str, list[dict], list[dict]]:
    """Return the lab name and the Nodes and Links that belong to it."""
    owners = sorted({_owner(node) for node in nodes} - {""})
    if topology:
        if topology not in owners:
            raise ClabConnectorError(
                f"No c9s Nodes of Topology '{topology}' found in namespace '{namespace}'"
            )
    elif len(owners) > 1:
        raise ClabConnectorError(
            f"Namespace '{namespace}' holds more than one c9s Topology "
            f"({', '.join(owners)}). Select one with --c9s-topology."
        )
    elif owners:
        topology = owners[0]

    if not topology:
        # Nodes authored without a Topology: the namespace is the lab.
        if not nodes:
            raise ClabConnectorError(f"No c9s Nodes found in namespace '{namespace}'")
        return namespace, nodes, links

    return (
        topology,
        [node for node in nodes if _owner(node) == topology],
        [link for link in links if _owner(link) == topology],
    )


def _check_addresses(lab: str, nodes: list[dict]) -> None:
    """Fail when EDA could not onboard a node at the address it is exposed at."""
    not_ready = []
    mismatched = []
    for node in nodes:
        if node["spec"].get("kind") not in KIND_MAPPING:
            continue
        name = node["metadata"]["name"]
        status = node.get("status", {})
        cidr = (status.get("directManagement") or {}).get("ipv4")
        if not cidr:
            not_ready.append(name)
            continue
        address = str(ipaddress.ip_interface(cidr).ip)
        exposed = (status.get("exposedPorts") or {}).get("loadBalancerAddress")
        if exposed != address:
            mismatched.append(
                f"{name}: management address {address}, "
                f"LoadBalancer address {exposed or 'none'}"
            )

    if not_ready:
        raise ClabConnectorError(
            f"c9s lab '{lab}' is not ready: no management address for "
            f"{', '.join(not_ready)}"
        )
    if mismatched:
        raise ClabConnectorError(
            f"c9s lab '{lab}' is not exposed at its management addresses "
            f"({'; '.join(mismatched)}). EDA configures the address it dials as the "
            "node's management address, so the two must be equal. Set "
            "'expose.useNodeMgmtIpv4Address: true' on the c9s Topology and use a "
            "management subnet inside the LoadBalancer address pool."
        )


def build_topology_data(
    namespace: str,
    nodes: list[dict],
    links: list[dict],
    topology: str | None = None,
    require_addresses: bool = True,
) -> dict:
    """
    Build containerlab topology data from the Nodes and Links of a c9s lab.

    Parameters
    ----------
    namespace : str
        Namespace of the c9s lab.
    nodes : list[dict]
        The nodes.c9s.run resources of the namespace.
    links : list[dict]
        The links.c9s.run resources of the namespace.
    topology : str | None
        Name of the c9s Topology, needed when the namespace holds more than one.
    require_addresses : bool
        When True, fail unless every EDA-supported node is exposed at its
        management address, which onboarding needs.

    Returns
    -------
    dict
        Data shaped like a containerlab topology-data.json file.

    Raises
    ------
    ClabConnectorError
        If the lab cannot be identified or cannot be onboarded.
    """
    lab, nodes, links = _select_lab(namespace, nodes, links, topology)
    if require_addresses:
        _check_addresses(lab, nodes)

    mgmt: dict = {}
    node_data = {}
    for node in sorted(nodes, key=lambda item: item["metadata"]["name"]):
        name = node["metadata"]["name"]
        spec = node["spec"]
        kind = spec.get("kind", "")
        management = node.get("status", {}).get("directManagement") or {}

        address = prefix_length = None
        if management.get("ipv4"):
            interface = ipaddress.ip_interface(management["ipv4"])
            address = str(interface.ip)
            prefix_length = interface.network.prefixlen
            if not mgmt:
                # Every node of a lab has the same management subnet and gateway.
                mgmt = {
                    "ipv4-subnet": str(interface.network),
                    "ipv4-gw": management.get("ipv4Gateway") or None,
                }

        # c9s copies the containerlab node labels onto the Node's own labels.
        labels = {
            key: value
            for key, value in node["metadata"].get("labels", {}).items()
            if not key.startswith(C9S_LABEL_PREFIX)
        }
        labels["clab-node-type"] = spec.get("type") or DEFAULT_NODE_TYPES.get(kind, "")
        labels["clab-topo-file"] = f"c9s://{namespace}/{lab}"

        node_data[name] = {
            "kind": kind,
            "image": spec.get("image"),
            "mgmt-intf": management.get("interfaceName") or None,
            "mgmt-ipv4-address": address,
            "mgmt-ipv4-prefix-length": prefix_length,
            "labels": labels,
        }

    def endpoint(spec: dict) -> dict:
        kind = node_data.get(spec["nodeName"], {}).get("kind", "")
        return {
            "node": spec["nodeName"],
            "interface": _linux_interface_name(kind, spec["interfaceName"]),
        }

    link_data = [
        {
            "endpoints": {
                "a": endpoint(link["spec"]["endpointA"]),
                "z": endpoint(link["spec"]["endpointB"]),
            }
        }
        for link in sorted(links, key=lambda item: item["metadata"]["name"])
    ]

    return {
        "name": lab,
        "type": "clab",
        "clab": {"config": {"mgmt": mgmt}},
        "ssh-pub-keys": [],
        "nodes": node_data,
        "links": link_data,
    }


def parse_c9s_topology(
    c9s_namespace: str,
    c9s_topology: str | None = None,
    context: str | None = None,
    namespace: str | None = None,
    require_addresses: bool = True,
) -> Topology:
    """
    Read a c9s lab from its cluster and return a Topology object.

    Parameters
    ----------
    c9s_namespace : str
        Namespace of the c9s lab.
    c9s_topology : str | None
        Name of the c9s Topology, needed when the namespace holds more than one.
    context : str | None
        kubeconfig context of the cluster running the lab. Defaults to the
        cluster the connector is already configured for.
    namespace : str | None
        Optional EDA namespace override to use instead of deriving it from the
        lab name.
    require_addresses : bool
        When True, fail unless every EDA-supported node is exposed at its
        management address, which onboarding needs.

    Returns
    -------
    Topology
        A populated Topology object whose nodes are checked over TCP, because
        the Service address of a c9s node does not answer ping.
    """
    logger.info(f"Reading c9s lab from namespace '{c9s_namespace}'")
    data = build_topology_data(
        c9s_namespace,
        list_c9s_resources(c9s_namespace, "nodes", context),
        list_c9s_resources(c9s_namespace, "links", context),
        topology=c9s_topology,
        require_addresses=require_addresses,
    )
    topology = parse_topology_data(data, namespace=namespace)
    topology.icmp_reachable = False
    return topology
