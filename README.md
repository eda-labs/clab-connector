# Containerlab EDA Connector Tool

<p align="center">
  <img src="docs/connector.png" alt="Containerlab EDA Connector" >
</p>

Integrate your [Containerlab](https://containerlab.dev/) topology seamlessly with [EDA (Event-Driven Automation)](https://docs.eda.dev) to streamline network automation and management.




## Overview

There are two primary methods to create and experiment with network functions provided by EDA:

1. **Real Hardware:** Offers robust and reliable performance but can be challenging to acquire and maintain, especially for large-scale setups.
2. **Sandbox System:** Highly flexible and cost-effective but limited in adding secondary containers like authentication servers or establishing external connectivity.

[Containerlab](https://containerlab.dev/) bridges these gaps by providing an elegant solution for network emulation using container-based topologies. This tool enhances your Containerlab experience by automating the onboarding process into EDA, ensuring a smooth and efficient integration.

## 🚨 Important Requirements

> [!IMPORTANT]
> **EDA Installation Mode:** This tool **requires EDA to be installed with `Simulate=False`**. Ensure that your EDA deployment is configured accordingly.
>
> **Hardware License:** A valid **`hardware license` for EDA version 26.8.1** is mandatory for using this connector tool.
>
> **Supported EDA Releases:** This connector targets **EDA 26.4 through 26.8**. Connecting to an EDA release outside that range logs a warning and may fail, because the bootstrap, interfaces and aaa CRD schemas differ.
>
> **EDA 25.12 Support:** `clab-connector` **0.8.11** was the last version supporting EDA 25.12. Newer connector versions target EDA 26.4 and later.
>
> **Containerlab Topologies:** Your Containerlab nodes **should NOT have startup-configs defined**. Nodes with startup-configs are not EDA-ready and will not integrate properly.

## Prerequisites

Before running the Containerlab EDA Connector tool, ensure the following prerequisites are met:

- **EDA Setup:**
  - Installed without simulation (`Simulate=False`).
  - Contains a valid `hardware license` for version 26.8.1.
- **Network Connectivity:**
  - EDA nodes can ping the Containerlab's management IP.
- **Containerlab:**
  - Minimum required version - `v0.62.2`
  - Nodes should not have startup-configs defined
- **kubectl:**
  - You must have `kubectl` installed and configured to connect to the same Kubernetes cluster that is running EDA. The connector will use `kubectl apply` in the background to create the necessary `Artifact` resources.


> [!NOTE]
> **Proxy Settings:** This tool does utilize the system's proxy (`$HTTP_PROXY` and `$HTTPS_PROXY` ) variables.

## Installation

Follow these steps to set up the Containerlab EDA Connector tool:

> [!TIP]
> **Why uv?**
> [uv](https://docs.astral.sh/uv) is a single, ultra-fast tool that can replace `pip`, `pipx`, `virtualenv`, `pip-tools`, `poetry`, and more. It automatically manages Python versions, handles ephemeral or persistent virtual environments (`uv venv`), lockfiles, and often runs **10–100× faster** than pip installs.

1. **Install uv** (no Python needed):

    ```
    # On Linux and macOS
    curl -LsSf https://astral.sh/uv/install.sh | sh
    ```

2. **Install clab-connector**
    ```
    uv tool install git+https://github.com/eda-labs/clab-connector.git
    ```

    To install a specific version, pin the Git tag with `@`:
    ```
    uv tool install git+https://github.com/eda-labs/clab-connector.git@0.8.11
    ```

3. **Run the Connector**

    ```
    clab-connector --help
    ```

> [!TIP]
> Upgrade clab-connector to the latest version using `uv tool upgrade clab-connector`.

### Checking Version and Upgrading

To check the currently installed version of clab-connector:

```
clab-connector version
```

To print just the version number:

```
clab-connector version --short
```

To check whether a newer release is available:

```
clab-connector version check
```

To disable the automatic latest-release check:

```
export CLAB_CONNECTOR_VERSION_CHECK=disable
```

To upgrade clab-connector to the latest version:

```
uv tool upgrade clab-connector
```

### Alternative: Using pip

If you'd rather use pip or can't install uv:

1. **Create & Activate a Virtual Environment after cloning**:

    ```
    python -m venv venv
    source venv/bin/activate
    ```

2. **Install Your Project** (which reads `pyproject.toml` for dependencies):

    ```
    pip install .
    ```

3. **Run the Connector**:

    ```
    clab-connector --help
    ```



## Usage

The tool offers commands for integration, removal, sync checks, exporting,
manifest generation, and version diagnostics.

#### Integrate Containerlab with EDA

To integrate your Containerlab topology with EDA you need the path to the
`topology-data.json` file created by Containerlab when it deploys the lab. This
file resides in the Containerlab Lab Directory as described in the
[documentation](https://containerlab.dev/manual/conf-artifacts/). Once you have
the path, run the following command:

```
clab-connector integrate \
  --topology-data path/to/topology-data.json \
  --eda-url https://eda.example.com \
  --eda-user youruser \
  --eda-password yourpassword
```

| Option                  | Required | Default | Description
|-------------------------|----------|---------|--------------------------------------------------------|
| `--topology-data`, `-t` | Yes      | None    | Path to the Containerlab topology data JSON file       |
| `--eda-url`, `-e`       | Yes      | None    | EDA deployment hostname or IP address                  |
| `--eda-user`            | No       | admin   | EDA username                                           |
| `--eda-password`        | No       | admin   | EDA password                                           |
| `--kc-user`             | No       | admin   | Keycloak master realm admin user                       |
| `--kc-password`         | No       | admin   | Keycloak master realm admin password                   |
| `--kc-secret`           | No       | None    | Use given EDA client secret and skip Keycloak flow     |
| `--namespace`, `-n`     | No       | None    | Namespace to use instead of deriving from the topology |
| `--log-level`, `-l`     | No       | INFO    | Logging level (DEBUG/INFO/WARNING/ERROR/CRITICAL)      |
| `--log-file`, `-f`      | No       | None    | Optional log file path                                 |
| `--verify`              | No       | False   | Enable certificate verification for EDA                |
| `--skip-edge-intfs`     | No       | False   | Skip creation of edge links and their interfaces       |
| `--edge-encapsulation`  | No       | None    | Encapsulation for generated edge interfaces (`dot1q`)  |
| `--isl-encapsulation`   | No       | None    | Encapsulation for inter-switch interfaces (`dot1q`)    |


> [!NOTE]
> When SR Linux and SR OS nodes are onboarded, the connector creates the `admin` user with default passwords of `NokiaSrl1!` for SR Linux and `NokiaSros1!` for SROS.

#### Integrate a clabernetes (c9s) lab with EDA

A lab that runs in Kubernetes with [clabernetes](https://containerlab.dev/manual/clabernetes/)
has no `topology-data.json` file. Pass the namespace of the lab instead, and the connector
reads the lab's nodes and links from the cluster:

```
clab-connector integrate \
  --c9s-namespace my-lab \
  --eda-url https://eda.example.com
```

`remove`, `check-sync` and `generate-crs` accept the same options in place of
`--topology-data`.

| Option            | Required | Default         | Description                                                    |
|-------------------|----------|-----------------|----------------------------------------------------------------|
| `--c9s-namespace` | Yes      | None            | Namespace of the c9s lab                                       |
| `--c9s-topology`  | No       | None            | Name of the c9s Topology, when the namespace holds more than one |
| `--c9s-context`   | No       | Current context | kubeconfig context of the lab's cluster, when EDA runs elsewhere |

The lab has to meet these requirements:

- **Management addresses:** EDA configures the address it dials as the node's management
  address, so every node must be exposed at its own management address. Set
  `expose.useNodeMgmtIpv4Address: true` on the c9s Topology and use a management subnet
  (`mgmt.ipv4-subnet`) inside the LoadBalancer address pool. The connector stops with an
  error when a node's LoadBalancer address differs from its management address.
- **Ports:** EDA onboards SR Linux on TCP port 50052 and manages it on TCP port 57410. If
  your c9s version does not expose both by default, add them to the node's `ports`. SR OS
  nodes use SSH (22) and gNMI (57400), which c9s exposes by default.

The Service address of a c9s node does not answer ping. For a c9s lab the connector
checks instead that each node accepts a TCP connection from the EDA toolbox.

SR OS nodes behave differently from SR Linux nodes in two ways:

- **Readiness:** c9s checks an SR-SIM node over NETCONF, which EDA's configuration disables.
  An onboarded SR-SIM node is therefore reported `notready` by c9s while it works. Use a c9s
  version that keeps a not-ready node reachable at its exposed address. Otherwise EDA
  cannot open new connections to the node.
- **Restarts:** a restarted Pod boots the node with its default configuration, unless the
  lab uses c9s persistence. EDA onboards an SR Linux node again on its own. For an SR OS
  node, run `integrate` again.

> [!NOTE]
> c9s labs have been validated with SR Linux and SR-SIM (`nokia_srsim`) nodes.

#### Remove Containerlab Integration from EDA

Remove the previously integrated Containerlab topology from EDA:

```
clab-connector remove \
    --topology-data path/to/topology-data.json \
    --eda-url https://eda.example.com \
    --eda-user youruser \
    --eda-password yourpassword
```

> [!NOTE]
> If you integrated into a custom namespace, pass the same value with `--namespace` so the connector removes the correct lab.

| Option                  | Required | Default | Description
|-------------------------|----------|---------|--------------------------------------------------------|
| `--topology-data`, `-t` | Yes      | None    | Path to the Containerlab topology data JSON file       |
| `--eda-url`, `-e`       | Yes      | None    | EDA deployment hostname or IP address                  |
| `--eda-user`            | No       | admin   | EDA username                                           |
| `--eda-password`        | No       | admin   | EDA password                                           |
| `--kc-user`             | No       | admin   | Keycloak master realm admin user                       |
| `--kc-password`         | No       | admin   | Keycloak master realm admin password                   |
| `--kc-secret`           | No       | None    | Use given EDA client secret and skip Keycloak flow     |
| `--namespace`, `-n`     | No       | None    | Namespace to use instead of deriving from the topology |
| `--log-level`, `-l`     | No       | INFO    | Logging level (DEBUG/INFO/WARNING/ERROR/CRITICAL)      |
| `--log-file`, `-f`      | No       | None    | Optional log file path                                 |
| `--verify`              | No       | False   | Enable certificate verification for EDA                |



#### Check Synchronization Status

The `check-sync` command allows you to check the synchronization status of your nodes in EDA. It provides a detailed view of which nodes are ready, which are still syncing, and which ones have errors:

```
clab-connector check-sync \
  --topology-data path/to/topology-data.json \
  --eda-url https://eda.example.com \
  --verbose
```

| Option                  | Required | Default | Description                                                   |
|-------------------------|----------|---------|---------------------------------------------------------------|
| `--topology-data`, `-t` | Yes      | None    | Path to the Containerlab topology data JSON file              |
| `--eda-url`, `-e`       | Yes      | None    | EDA deployment hostname or IP address                         |
| `--eda-user`            | No       | admin   | EDA username                                                  |
| `--eda-password`        | No       | admin   | EDA password                                                  |
| `--kc-user`             | No       | admin   | Keycloak master realm admin user                              |
| `--kc-password`         | No       | admin   | Keycloak master realm admin password                          |
| `--kc-secret`           | No       | None    | Use given EDA client secret and skip Keycloak flow            |
| `--namespace`           | No       | None    | Override the namespace (instead of deriving from topology)    |
| `--verbose`, `-v`       | No       | False   | Show detailed information about node status and API sources   |
| `--wait`                | No       | False   | Wait for all nodes to be ready                                |
| `--timeout`             | No       | 90      | Timeout in seconds when waiting for nodes to be ready         |
| `--log-level`, `-l`     | No       | INFO    | Logging level (DEBUG/INFO/WARNING/ERROR/CRITICAL)             |
| `--log-file`, `-f`      | No       | None    | Optional log file path                                        |
| `--verify`              | No       | False   | Enable certificate verification for EDA                       |

#### Export a lab from EDA to Containerlab

```
clab-connector export-lab \
    --namespace eda
```

| Option              | Required | Default   | Description                                                            |
|---------------------|----------|-----------|------------------------------------------------------------------------|
| `--namespace`, `-n` | Yes      | None      | Namespace in which the lab is deployed in EDA                          |
| `--output`, `-o`    | No       | None      | Output .clab.yaml file path                                            |
| `--log-level`, `-l` | No       | INFO      | Logging level (DEBUG/INFO/WARNING/ERROR/CRITICAL)                      |
| `--log-file`        | No       | None      | Optional log file path                                                 |

#### Generate CR YAML Manifests
The `generate-crs` command allows you to generate all the CR YAML manifests that would be applied to EDA—grouped by category. By default all manifests are concatenated into a single file. If you use the --separate flag, the manifests are written into separate files per category (e.g. `artifacts.yaml`, `init.yaml`, `node-security-profile.yaml`, etc.).
You can also use `--skip-edge-intfs` to omit edge link resources and their interfaces.


##### Combined file example:
```
clab-connector generate-crs \
  --topology-data path/to/topology-data.json \
  --output all-crs.yaml
```
##### Separate files example:
```
clab-connector generate-crs \
  --topology-data path/to/topology-data.json \
  --separate \
  --output manifests
```

| Option                  | Required | Default | Description
|-------------------------|----------|---------|--------------------------------------------------------|
| `--topology-data`, `-t` | Yes      | None    | Path to the Containerlab topology data JSON file       |
| `--output`, `-o`        | No       | None    | Output file path or directory                          |
| `--separate`            | No       | False   | Generate separate YAML files for each CR               |
| `--log-level`, `-l`     | No       | INFO    | Logging level (DEBUG/INFO/WARNING/ERROR/CRITICAL)      |
| `--log-file`, `-f`      | No       | None    | Optional log file path                                 |
| `--skip-edge-intfs`     | No       | False   | Skip creation of edge links and their interfaces       |
| `--edge-encapsulation`  | No       | None    | Encapsulation for generated edge interfaces (`dot1q`)  |
| `--isl-encapsulation`   | No       | None    | Encapsulation for inter-switch interfaces (`dot1q`)    |
| `--namespace`, `-n`     | No       | None    | Namespace to use instead of deriving from the topology |



### Example Command

```
clab-connector -l INFO integrate -t topology-data.json -e https://eda.example.com
```

## Example Topologies

Explore the [example-topologies](./example-topologies/) directory for sample Containerlab topology files to get started quickly.

### Node labels passthrough

You can provide node-level labels in your containerlab topology file under each node's `labels:` section. The connector will pass through these labels to the EDA TopoNode resource exactly as specified:

```yaml
nodes:
  spine1:
    kind: nokia_srlinux
    labels:
      role: spine       # overrides the auto-detected role
      dc: paris         # passed through as-is
      env: production   # passed through as-is
```

These labels will be rendered as `metadata.labels` on the `TopoNode`:

```yaml
labels:
  role: "spine"
  dc: "paris"
  env: "production"
```

**Notes:**
- The `role` label, if provided, overrides the automatically computed role based on node name
- Label values are sanitized to comply with Kubernetes label value requirements (max 63 chars, alphanumeric with `-`, `_`, `.`)

### Arista cEOS

- cEOS 4.36.2F is supported. Older cEOS releases need an older connector release.
- The EOS initial configuration generated by EDA places the management address on `Management1`, while containerlab names the cEOS management interface `Management0` by default. Map `eth0` to `Management1` with an `EosIntfMapping.json` bind, as shown in [EDA-ceos.clab.yml](./example-topologies/EDA-ceos.clab.yml) and [ceos-intf-mapping.json](./example-topologies/ceos-intf-mapping.json). Once that file is mounted, cEOS only creates the interfaces listed in it, so list every data interface used in the topology as well.

## Requesting Support

If you encounter issues or have questions, please reach out through the following channels:

- **GitHub Issues:** [Create an issue](https://github.com/eda-labs/clab-connector/issues) on GitHub.
- **Discord:** Join our [Discord community](https://eda.dev/discord)

> [!TIP]
> Running the script with `-l INFO` or `-l DEBUG` flags can provide additional insights into any failures or issues.

## Contributing

Contributions are welcome! Please fork the repository and submit a pull request with your enhancements.

### Development Setup

1. **Clone the repository:**
   ```bash
   git clone https://github.com/eda-labs/clab-connector.git
   cd clab-connector
   ```

2. **Install development dependencies:**
   ```bash
   make install
   ```

### Code Quality Standards

**All code must pass linting and formatting checks before being committed.** We use [Ruff](https://github.com/astral-sh/ruff) for both linting and formatting.

#### Using Make (Recommended)

The project includes a Makefile with convenient commands:

```bash
# Run linting checks
make lint

# Format code
make format

# Auto-fix linting issues and format
make fix

# Run all checks (required before committing)
make check

# See all available commands
make help
```

#### Manual Commands

If you prefer running commands directly:

```bash
# Check for linting issues
uv run ruff check .

# Format code
uv run ruff format .

# Auto-fix and format
uv run ruff check --fix .
uv run ruff format .
```

### Before Submitting a PR

1. **Ensure all checks pass:**
   ```bash
   make check
   ```
2. **Format your code:**
   ```bash
   make format
   ```

Our CI pipeline will automatically verify that your code passes all ruff checks. PRs with failing checks cannot be merged.

## Acknowledgements

- [Containerlab](https://containerlab.dev/) for providing an excellent network emulation platform.
- [EDA (Event-Driven Automation)](https://docs.eda.dev/) for the robust automation capabilities.
