import pytest
import yaml
from typer.testing import CliRunner

from clab_connector.cli import main
from clab_connector.models import c9s as c9s_module
from clab_connector.models.c9s import build_topology_data, parse_c9s_topology
from clab_connector.models.node import base as node_base
from clab_connector.models.topology import parse_topology_data
from clab_connector.utils.exceptions import ClabConnectorError

runner = CliRunner()


def c9s_node(
    name,
    kind="nokia_srlinux",
    mgmt="10.100.1.2/28",
    exposed="10.100.1.2",
    node_type=None,
    owner="fabric",
    labels=None,
):
    image = {
        "nokia_srlinux": "ghcr.io/nokia/srlinux:26.7.1",
        "nokia_srsim": "registry.srlinux.dev/pub/nokia_srsim:25.10.R1",
        "linux": "ghcr.io/srl-labs/network-multitool:latest",
    }[kind]
    spec = {"kind": kind, "image": image}
    if node_type:
        spec["type"] = node_type
    status = {}
    if mgmt:
        status["directManagement"] = {
            "interfaceName": "",
            "ipv4": mgmt,
            "ipv4Gateway": "10.100.1.1",
        }
    if exposed:
        status["exposedPorts"] = {"loadBalancerAddress": exposed}
    return {
        "metadata": {
            "name": name,
            "labels": {
                "c9s.run/topologyOwner": owner,
                "c9s.run/topologyNode": name,
                **(labels or {}),
            },
        },
        "spec": spec,
        "status": status,
    }


def c9s_link(node_a, intf_a, node_b, intf_b, owner="fabric"):
    return {
        "metadata": {
            "name": f"{node_a}-{intf_a}-{node_b}-{intf_b}",
            "labels": {"c9s.run/topologyOwner": owner},
        },
        "spec": {
            "endpointA": {"nodeName": node_a, "interfaceName": intf_a},
            "endpointB": {"nodeName": node_b, "interfaceName": intf_b},
        },
    }


def fabric_lab():
    nodes = [
        c9s_node("spine1", node_type="ixr-d3l", labels={"role": "superspine"}),
        c9s_node("leaf1", mgmt="10.100.1.3/28", exposed="10.100.1.3"),
        # A client is not onboarded, so its addresses do not have to match.
        c9s_node("client1", kind="linux", mgmt="10.100.1.4/28", exposed="10.0.0.9"),
    ]
    links = [
        c9s_link("leaf1", "e1-49", "spine1", "e1-1"),
        c9s_link("leaf1", "e1-1", "client1", "eth1"),
    ]
    return nodes, links


def patch_c9s_lab(monkeypatch, nodes, links):
    monkeypatch.setattr(
        c9s_module,
        "list_c9s_resources",
        lambda _namespace, plural, _context=None: nodes if plural == "nodes" else links,
    )


def test_c9s_lab_becomes_a_topology():
    nodes, links = fabric_lab()

    topology = parse_topology_data(build_topology_data("lab-ns", nodes, links))

    assert topology.name == "fabric"
    assert topology.namespace == "clab-fabric"
    assert topology.mgmt_ipv4_subnet == "10.100.1.0/28"
    assert topology.mgmt_ipv4_gw == "10.100.1.1"
    assert topology.clab_file_path == "c9s://lab-ns/fabric"
    assert [node.name for node in topology.nodes] == ["leaf1", "spine1"]
    assert len(topology.links) == len(links)

    toponodes = {
        item["metadata"]["name"]: item
        for item in (yaml.safe_load(doc) for doc in topology.get_toponodes())
    }
    assert toponodes["leaf1"]["spec"]["productionAddress"]["ipv4"] == "10.100.1.3/28"
    assert toponodes["leaf1"]["spec"]["version"] == "26.7.1"
    # Without a type on the c9s Node the node runs containerlab's default type.
    assert toponodes["leaf1"]["spec"]["platform"] == "7220 IXR-D2L"
    assert toponodes["spine1"]["spec"]["platform"] == "7220 IXR-D3L"
    # containerlab node labels are kept, c9s bookkeeping labels are not.
    assert toponodes["spine1"]["metadata"]["labels"]["eda.nokia.com/role"] == (
        "superspine"
    )
    assert not any(
        key.startswith("c9s.run/") for key in toponodes["spine1"]["metadata"]["labels"]
    )


@pytest.mark.parametrize(
    ("kind", "declared", "expected"),
    [
        ("nokia_srlinux", "ethernet-1/49", "e1-49"),
        ("nokia_srlinux", "ethernet-1/3/2", "e1-3-2"),
        ("nokia_srlinux", "e1-49", "e1-49"),
        ("nokia_srsim", "1/1/c1/1", "e1-1-c1-1"),
        ("nokia_srsim", "1/x2/3/c4/5", "e1-x2-3-c4-5"),
        ("nokia_srsim", "2/1/3", "e2-1-3"),
        ("nokia_srsim", "e1-1-c1-1", "e1-1-c1-1"),
        ("linux", "eth1", "eth1"),
    ],
)
def test_c9s_link_interfaces_use_containerlab_linux_names(kind, declared, expected):
    node = c9s_node("leaf1")
    node["spec"]["kind"] = kind
    links = [c9s_link("leaf1", declared, "leaf1", declared)]

    data = build_topology_data("lab-ns", [node], links, require_addresses=False)

    assert data["links"][0]["endpoints"]["a"]["interface"] == expected
    assert data["links"][0]["endpoints"]["z"]["interface"] == expected


def test_c9s_lab_must_be_exposed_at_its_management_addresses():
    nodes = [c9s_node("leaf1", mgmt="172.20.20.2/24", exposed="10.100.1.3")]

    with pytest.raises(ClabConnectorError, match="useNodeMgmtIpv4Address"):
        build_topology_data("lab-ns", nodes, [])

    # Removal and status checks only need the lab and node names.
    data = build_topology_data("lab-ns", nodes, [], require_addresses=False)
    assert list(data["nodes"]) == ["leaf1"]


def test_c9s_lab_without_management_addresses_is_not_ready():
    nodes = [c9s_node("leaf1", mgmt=None, exposed=None)]

    with pytest.raises(ClabConnectorError, match="not ready"):
        build_topology_data("lab-ns", nodes, [])


def test_namespace_with_several_c9s_topologies_needs_a_selection():
    nodes = [
        c9s_node("leaf1", owner="fabric"),
        c9s_node("leaf2", mgmt="10.100.1.3/28", exposed="10.100.1.3", owner="other"),
    ]
    links = [c9s_link("leaf2", "e1-1", "leaf2", "e1-2", owner="other")]

    with pytest.raises(ClabConnectorError, match="--c9s-topology"):
        build_topology_data("lab-ns", nodes, links)
    with pytest.raises(ClabConnectorError, match="missing"):
        build_topology_data("lab-ns", nodes, links, topology="missing")

    data = build_topology_data("lab-ns", nodes, links, topology="fabric")
    assert data["name"] == "fabric"
    assert list(data["nodes"]) == ["leaf1"]
    assert data["links"] == []


def test_namespace_without_c9s_nodes_is_rejected():
    with pytest.raises(ClabConnectorError, match="No c9s Nodes"):
        build_topology_data("lab-ns", [], [])


def test_c9s_nodes_are_checked_over_tcp_instead_of_ping(monkeypatch):
    patch_c9s_lab(monkeypatch, *fabric_lab())
    probes = []

    def fake_tcp_check(address, port):
        probes.append((address, port))
        # An onboarded SR Linux node answers on the management port only.
        return port == int("57410")

    def fail_ping(_address):
        raise AssertionError("a c9s node must not be pinged")

    monkeypatch.setattr(node_base, "tcp_check_from_toolbox", fake_tcp_check)
    monkeypatch.setattr(node_base, "ping_from_toolbox", fail_ping)

    topology = parse_c9s_topology("lab-ns", namespace="custom")
    topology.check_connectivity()

    assert topology.namespace == "custom"
    assert probes == [
        ("10.100.1.3", 50052),
        ("10.100.1.3", 57410),
        ("10.100.1.2", 50052),
        ("10.100.1.2", 57410),
    ]


def test_c9s_srsim_node_becomes_an_sros_toponode(monkeypatch):
    nodes = [
        c9s_node("sr1", kind="nokia_srsim"),
        c9s_node("leaf1", mgmt="10.100.1.3/28", exposed="10.100.1.3"),
    ]
    # c9s Links carry the interface names the lab declares.
    links = [c9s_link("leaf1", "ethernet-1/1", "sr1", "1/1/c1/1")]
    patch_c9s_lab(monkeypatch, nodes, links)
    probes = []
    monkeypatch.setattr(
        node_base,
        "tcp_check_from_toolbox",
        lambda address, port: probes.append((address, port)) or True,
    )

    topology = parse_c9s_topology("lab-ns")
    topology.check_connectivity()

    # SR Linux is onboarded over gNMI, SR OS is prepared over SSH.
    assert probes == [("10.100.1.3", 50052), ("10.100.1.2", 22)]

    toponodes = {
        item["metadata"]["name"]: item["spec"]
        for item in (yaml.safe_load(doc) for doc in topology.get_toponodes())
    }
    assert toponodes["sr1"]["operatingSystem"] == "sros"
    assert toponodes["sr1"]["version"] == "25.10.r1"
    # Without a type on the c9s Node the node runs containerlab's default type.
    assert toponodes["sr1"]["platform"] == "7750 SR-1"
    assert toponodes["sr1"]["productionAddress"]["ipv4"] == "10.100.1.2/28"

    interfaces = sorted(
        yaml.safe_load(doc)["metadata"]["name"]
        for doc in topology.get_topolink_interfaces()
    )
    assert interfaces == ["leaf1-ethernet-1-1", "sr1-ethernet-1-1-1"]


def test_unreachable_c9s_node_fails_the_connectivity_check(monkeypatch):
    patch_c9s_lab(monkeypatch, *fabric_lab())
    monkeypatch.setattr(node_base, "tcp_check_from_toolbox", lambda *_args: False)

    with pytest.raises(RuntimeError, match="50052, 57410"):
        parse_c9s_topology("lab-ns").check_connectivity()


def test_topology_file_nodes_are_still_pinged(monkeypatch):
    nodes, links = fabric_lab()
    pinged = []

    def fail_tcp_check(*_args):
        raise AssertionError("a containerlab node must be pinged")

    monkeypatch.setattr(node_base, "tcp_check_from_toolbox", fail_tcp_check)
    monkeypatch.setattr(
        node_base, "ping_from_toolbox", lambda address: pinged.append(address) or True
    )

    parse_topology_data(
        build_topology_data("lab-ns", nodes, links)
    ).check_connectivity()

    assert pinged == ["10.100.1.3", "10.100.1.2"]


def test_generate_crs_reads_a_c9s_lab(monkeypatch, tmp_path):
    patch_c9s_lab(monkeypatch, *fabric_lab())
    monkeypatch.setattr(main, "get_upgrade_notice", lambda **_kwargs: None)
    output = tmp_path / "crs.yaml"

    result = runner.invoke(
        main.app, ["generate-crs", "--c9s-namespace", "lab-ns", "-o", str(output)]
    )

    assert result.exit_code == 0, result.output
    toponodes = [
        doc
        for doc in yaml.safe_load_all(output.read_text(encoding="utf-8"))
        if doc and doc["kind"] == "TopoNode"
    ]
    assert sorted(doc["metadata"]["name"] for doc in toponodes) == ["leaf1", "spine1"]
    assert {doc["metadata"]["namespace"] for doc in toponodes} == {"clab-fabric"}


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ([], "--topology-data or --c9s-namespace"),
        (["-t", "TOPOLOGY_FILE", "--c9s-namespace", "lab-ns"], "--c9s-namespace"),
        (["-t", "TOPOLOGY_FILE", "--c9s-topology", "fabric"], "require"),
    ],
)
def test_commands_need_exactly_one_topology_source(
    monkeypatch, tmp_path, arguments, message
):
    monkeypatch.setattr(main, "get_upgrade_notice", lambda **_kwargs: None)
    topology_file = tmp_path / "topology-data.json"
    topology_file.write_text("{}", encoding="utf-8")
    arguments = [
        str(topology_file) if argument == "TOPOLOGY_FILE" else argument
        for argument in arguments
    ]

    result = runner.invoke(main.app, ["generate-crs", *arguments])

    assert result.exit_code == 1
    assert message in " ".join(result.output.split())
