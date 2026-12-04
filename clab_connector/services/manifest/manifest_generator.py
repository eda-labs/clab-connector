# clab_connector/services/manifest/manifest_generator.py

import logging
import os

from clab_connector.models.topology import Topology, parse_topology_file
from clab_connector.utils import helpers
from clab_connector.utils.constants import EDA_SYSTEM_NAMESPACE, SUBSTEP_INDENT

logger = logging.getLogger(__name__)


class ManifestGenerator:
    """
    Generate YAML manifests (CR definitions) from a containerlab topology.
    The CRs include (if applicable):
      - Artifacts (grouped by artifact name)
      - Init
      - NodeSecurityProfile
      - NodeUserGroup
      - NodeUser
      - NodeProfiles
      - TopoNodes
      - Topolink Interfaces
      - Topolinks

    When the --separate option is used, the manifests are output as one file per category
    (e.g. artifacts.yaml, init.yaml, etc.). Otherwise all CRs are concatenated into one YAML file.
    """

    def __init__(
        self,
        topology_file: str | None,
        output: str | None = None,
        separate: bool = False,
        skip_edge_intfs: bool = False,
        namespace: str | None = None,
        edge_encapsulation: str | None = None,
        isl_encapsulation: str | None = None,
        topology: Topology | None = None,
    ):
        """
        Parameters
        ----------
        topology_file : str | None
            Path to the containerlab topology JSON file.
        output : str
            If separate is False: path to the combined output file.
            If separate is True: path to an output directory where each category file is written.
        separate : bool
            If True, generate separate YAML files per CR category.
            Otherwise, generate one combined YAML file.
        skip_edge_intfs : bool
            When True, omit edge link resources and their interfaces from the
            generated manifests.
        namespace : str | None
            Optional namespace override. Defaults to deriving the namespace from
            the topology name.
        topology : Topology | None
            An already parsed topology to use instead of topology_file.
        """
        self.topology_file = topology_file
        self.output = output
        self.separate = separate
        self.skip_edge_intfs = skip_edge_intfs
        self.namespace_override = namespace
        self.edge_encapsulation = edge_encapsulation
        self.isl_encapsulation = isl_encapsulation
        self.topology = topology
        # Dictionary mapping category name to a list of YAML document strings.
        self.cr_groups = {}

    def generate(self):
        """Parse the topology and generate the CR YAML documents grouped by category."""
        if self.topology is None:
            self.topology = parse_topology_file(
                self.topology_file, namespace=self.namespace_override
            )
        namespace = self.topology.namespace
        logger.info(
            "Generating manifests for namespace: %s%s",
            namespace,
            " (overridden)"
            if self.topology.namespace_overridden
            else " (from topology)",
        )

        # --- Artifacts: Group each unique artifact into one document per artifact.
        artifacts = []
        seen_artifacts = set()
        for node in self.topology.nodes:
            if not node.needs_artifact():
                continue
            artifact_name, filename, download_url = node.get_artifact_info()
            if not artifact_name or not filename or not download_url:
                logger.warning(
                    f"{SUBSTEP_INDENT}No artifact info for node {node.name}; skipping."
                )
                continue
            if artifact_name in seen_artifacts:
                continue
            seen_artifacts.add(artifact_name)
            artifact_yaml = node.get_artifact_yaml(
                artifact_name, filename, download_url
            )
            if artifact_yaml:
                artifacts.append(artifact_yaml)
        if artifacts:
            self.cr_groups["artifacts"] = artifacts

        self.cr_groups["init"] = self._generate_init_resources(namespace)

        # --- Node Security Profile
        nsp_yaml = helpers.render_template(
            "nodesecurityprofile.yaml.j2", {"namespace": EDA_SYSTEM_NAMESPACE}
        )
        self.cr_groups["node-security-profile"] = [nsp_yaml]

        # --- Node User Group
        nug_yaml = helpers.render_template(
            "node-user-group.yaml.j2", {"namespace": namespace}
        )
        self.cr_groups["node-user-group"] = [nug_yaml]

        # --- Node User
        # Create SRL node user
        srl_data = {
            "namespace": namespace,
            "node_user": "admin",
            "username": "admin",
            "password": "NokiaSrl1!",
            "ssh_pub_keys": self.topology.ssh_pub_keys or [],
            "node_selector": "containerlab=managedSrl",
        }
        srl_node_user = helpers.render_template("node-user.j2", srl_data)

        # Create SROS node user
        sros_data = {
            "namespace": namespace,
            "node_user": "admin-sros",
            "username": "admin",
            "password": "NokiaSros1!",
            "ssh_pub_keys": self.topology.ssh_pub_keys or [],
            "node_selector": "containerlab=managedSros",
        }
        sros_node_user = helpers.render_template("node-user.j2", sros_data)

        # Create cEOS node user
        ceos_data = {
            "namespace": namespace,
            "node_user": "admin-ceos",
            "username": "admin",
            "password": "admin",
            "ssh_pub_keys": self.topology.ssh_pub_keys or [],
            "node_selector": "containerlab=managedEos",
        }
        ceos_node_user = helpers.render_template("node-user.j2", ceos_data)

        # Add both node users to the manifest
        self.cr_groups["node-user"] = [srl_node_user, sros_node_user, ceos_node_user]

        # --- Node Profiles
        profiles = self.topology.get_node_profiles()
        if profiles:
            self.cr_groups["node-profiles"] = list(profiles)

        # --- TopoNodes
        toponodes = self.topology.get_toponodes()
        if toponodes:
            self.cr_groups["toponodes"] = list(toponodes)

        # --- Topolink Interfaces
        intfs = self.topology.get_topolink_interfaces(
            skip_edge_link_interfaces=self.skip_edge_intfs,
            edge_encapsulation=self.edge_encapsulation,
            isl_encapsulation=self.isl_encapsulation,
        )
        if intfs:
            self.cr_groups["topolink-interfaces"] = list(intfs)

        # --- Topolinks
        links = self.topology.get_topolinks(skip_edge_links=self.skip_edge_intfs)
        if links:
            self.cr_groups["topolinks"] = list(links)

        return self.cr_groups

    def _generate_init_resources(self, namespace):
        init_data = {
            "name": "init-base",
            "namespace": namespace,
            "nodeselectors": [
                "containerlab=managedSrl",
                "containerlab=managedSros",
            ],
        }
        init_ceos_data = {
            "name": "init-base-ceos",
            "namespace": namespace,
            "nodeselectors": ["containerlab=managedEos"],
        }
        if self.topology.mgmt_ipv4_gw:
            init_data["gateway"] = self.topology.mgmt_ipv4_gw
            init_ceos_data["gateway"] = self.topology.mgmt_ipv4_gw

        return [
            helpers.render_template("init.yaml.j2", init_data),
            helpers.render_template("init.yaml.j2", init_ceos_data),
        ]

    def output_manifests(self):
        """Output the generated CR YAML documents either as one combined file or as separate files per category."""
        if not self.cr_groups:
            logger.warning(f"{SUBSTEP_INDENT}No manifests were generated.")
            return

        if not self.separate:
            # One combined YAML file: concatenate all documents (across all groups) with separators.
            all_docs = []
            for category, docs in self.cr_groups.items():
                header = f"# --- {category.upper()} ---"
                all_docs.append(header)
                all_docs.extend(docs)
            combined = "\n---\n".join(all_docs)
            if self.output:
                with open(self.output, "w") as f:
                    f.write(combined)
                logger.info(
                    f"{SUBSTEP_INDENT}Combined manifest written to {self.output}"
                )
            else:
                logger.info("\n" + combined)
        else:
            # Separate files per category: self.output must be a directory.
            output_dir = self.output or "manifests"
            os.makedirs(output_dir, exist_ok=True)
            for category, docs in self.cr_groups.items():
                combined = "\n---\n".join(docs)
                file_path = os.path.join(output_dir, f"{category}.yaml")
                with open(file_path, "w") as f:
                    f.write(combined)
                logger.info(
                    f"{SUBSTEP_INDENT}Manifest for '{category}' written to {file_path}"
                )
