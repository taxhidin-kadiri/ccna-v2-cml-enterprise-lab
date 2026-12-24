"""CML 2.11 topology files (schema from REF-EXPORT.yaml, D-130..D-133) for the golden and base states.

Structure, key order and value formats are copied from the owner's REF-EXPORT.yaml
(top-level, lab, node and interface keys) and from the official schema 0.3.1 sample
labs for the parts the export does not show (links, text annotations, configuration
file lists): see `sources` in inventory/lab.yml. Both states share nodes, interfaces,
links, layout and annotations; only the configuration files differ.
"""
from __future__ import annotations

import yaml

import devices

# Zone captions for the text annotations (one per site/zone, spec §6 layout intent).
ZONE_TITLES = {
    "internet": "INTERNET - providers ISP1/ISP2, INET core, public DNS/web (documentation ranges)",
    "soho": "SOHO - teleworker router SOHO1 (PAT, DHCP, IPsec VTI to EDGE2) and REMOTE1",
    "hq-edge": "HQ EDGE - EDGE1 (ISP1, PAT, static NAT, DHCP server) and EDGE2 (ISP2, Branch-2 WAN, IPsec hub)",
    "dmz": "HQ DMZ 10.10.100.0/24",
    "hq-core": "HQ CORE - CORE1/CORE2: SVIs, HSRP/VRRP, Rapid PVST+ roots, OSPF VLAN 900",
    "hq-access": "HQ ACCESS - ACC1, ACC2, ACC3: edge ports and L2 security",
    "dc": "HQ DATA CENTRE - DCSW1 (VLAN 50, L3 LACP to both cores) and servers",
    "hq-hosts": "HQ ENDPOINTS - users, phones, printer, IoT, guest, IPv6 host, ROGUE1, ADMIN1, NMS1",
    "wireless": "HQ WIRELESS (beta) - WLC1, AP1 (local mode), AP2 (standalone), WCL1, WCL2",
    "branch1": "BRANCH-1 - BR1-R1/BR1-R2 (OSPF, VRRP, DHCP), BR1-SW1 and hosts",
    "branch2": "BRANCH-2 - BR2-R1 (static routing only, DHCP client, PAT), BR2-SW1 and hosts",
    "wan": "WAN EMULATION - WAN-EMU1 between EDGE2 and BR1-R2",
    "oob": "OOB - CML NAT: real Internet through INET, package egress for the Ubuntu servers",
}


class IndentDumper(yaml.SafeDumper):
    """Indent block sequences under their key, as REF-EXPORT.yaml does."""

    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


def _str(dumper, data):
    if "\n" in data:
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


IndentDumper.add_representer(str, _str)


def interface_count(lab, node):
    if lab.is_cisco(node):
        return devices.device_slots(lab, node)
    plat = lab.plat(node)
    used = [i["slot"] + 1 for i in node.get("interfaces", [])]
    return max([int((plat.get("interface_label") or {}).get("ref_export_slots") or 0)] + used)


def node_interfaces(lab, node, digest):
    nd = lab.plat(node)["node_definition"]
    out, ids = [], {}
    for lb in (digest["node_definitions"].get(nd) or {}).get("loopbacks", []):
        out.append({"id": f"i{len(out)}", "label": lb, "mac_address": None, "type": "loopback"})
    for slot in range(interface_count(lab, node)):
        ids[slot] = f"i{len(out)}"
        out.append({"id": ids[slot], "label": lab.label(node, slot), "mac_address": None, "type": "physical",
                    "slot": slot})
    return out, ids


def annotations(lab):
    zones = {}
    for n in lab.nodes:
        zones.setdefault(n["zone"], []).append(n["layout"])
    out = []
    xs = [n["layout"]["x"] for n in lab.nodes]
    ys = [n["layout"]["y"] for n in lab.nodes]
    head = (f"{lab.meta['title']} - {lab.meta['company']}\n"
            f"{lab.data['credentials']['notice']}\n"
            "Boot: node staging by priority, waves 1-6 (spec §7). Guide: docs/IMPORT-AND-BOOT.md")
    out.append(_text(head, min(xs) - 40, min(ys) - 200, bold=True))
    for zone in sorted(zones, key=lambda z: list(ZONE_TITLES).index(z) if z in ZONE_TITLES else 99):
        pts = zones[zone]
        out.append(_text(ZONE_TITLES.get(zone, zone), min(p["x"] for p in pts) - 40, min(p["y"] for p in pts) - 60))
    return out


def _text(content, x, y, bold=False):
    return {"border_color": "#00000000", "border_style": "", "color": "#808080FF", "rotation": 0,
            "text_bold": bold, "text_content": content, "text_font": "monospace", "text_italic": False,
            "text_size": 12, "text_unit": "pt", "thickness": 1, "type": "text", "x1": float(x), "y1": float(y),
            "z_index": 0}


def topology(lab, digest, state, configs):
    """The CML topology dict. configs: {node name: [(file name, content)]}."""
    nodes, idx = [], {}
    for k, n in enumerate(lab.nodes):
        idx[n["name"]] = f"n{k}"
    iface_ids = {}
    creds = lab.data["credentials"]
    for n in lab.nodes:
        ifs, ids = node_interfaces(lab, n, digest)
        iface_ids[n["name"]] = ids
        cisco = lab.is_cisco(n)
        nodes.append({
            "boot_disk_size": None,
            "configuration": [{"name": f, "content": c} for f, c in configs.get(n["name"], [])],
            "cpu_limit": None,
            "cpus": n.get("vcpus"),
            "data_volume": None,
            "hide_links": False,
            "id": idx[n["name"]],
            "image_definition": lab.plat(n).get("image_definition"),
            "label": n["name"],
            "node_definition": lab.plat(n)["node_definition"],
            "parameters": {},
            "priority": lab.cml_priority(n),
            "pyats": {
                "username": creds["local_admin"]["username"] if cisco else None,
                "password": creds["local_admin"]["password"] if cisco else None,
                "enable_password": creds["enable_secret"] if cisco else None,
            },
            "ram": n.get("ram_mib"),
            "tags": [n["site"], n["zone"], f"wave-{n['boot']['wave']}"],
            "x": n["layout"]["x"],
            "y": n["layout"]["y"],
            "interfaces": ifs,
        })
    links = []
    for k, ln in enumerate(lab.links):
        (a, sa), (b, sb) = ln["a"], ln["b"]
        links.append({
            "id": f"l{k}",
            "n1": idx[a], "n2": idx[b],
            "i1": iface_ids[a][sa], "i2": iface_ids[b][sb],
            "conditioning": {},
            "label": f"{a}-{lab.label(lab.node[a], sa)}<->{b}-{lab.label(lab.node[b], sb)}",
        })
    env = lab.data["environment"]
    t = lab.totals()
    title = f"{lab.meta['title']} ({state})"
    desc = (f"{state.capitalize()} state of the CCNA 200-301 v2.0 portfolio lab of {lab.meta['company']}: "
            f"{t['nodes']} nodes ({t['counted']} licence-counted), {len(lab.links)} links. "
            + ("Every design feature is configured." if state == "golden" else
               "Cisco devices have hostname, local admin, console/VTY, SSH v2 and the management interface only."))
    notes = "\n".join([
        f"# {title}",
        "",
        f"Generated by generator/build.py from inventory/lab.yml v{lab.meta['inventory_version']}. Do not edit:",
        "change the inventory or the templates and rebuild (spec §8).",
        "",
        f"**{lab.data['credentials']['notice']}** Credentials: README and inventory/lab.yml `credentials`.",
        "",
        f"- Resources: {t['ram_mib']} MiB RAM, {t['vcpus']} vCPU; boot in six waves by node priority "
        "(60 = wave 1 ... 10 = wave 6, node staging).",
        "- Wireless (WLC1, AP1, AP2, WCL1, WCL2) is beta in CML 2.11: best effort (spec §5).",
        "- Import and boot guide: docs/IMPORT-AND-BOOT.md.",
    ])
    return {
        "annotations": annotations(lab),
        "smart_annotations": [],
        "nodes": nodes,
        "links": links,
        "lab": {
            "description": desc,
            "notes": notes,
            "title": title,
            "node_staging": dict(env["node_staging"]),
            "version": str(env["topology_schema_version"]),
        },
    }


def dump(topo):
    body = yaml.dump(topo, Dumper=IndentDumper, sort_keys=False, default_flow_style=False, allow_unicode=True,
                     width=160)
    return "---\n" + body
