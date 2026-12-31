# ADR 016: The agent can look at this PC's network and health, not change it

Status: accepted, 2026-12-24.

## Decision

- `core/device.py` holds a fixed list of read-only commands (Wi-Fi, nearby and saved networks, IP, ping,
  recent LAN neighbours, firewall state, RAM/disk/battery). The model picks a name; it cannot add arguments.
- No Wi-Fi passwords are read. A device check counts as private data, so web search closes afterwards (ADR 015).

## Not decided

Changing settings (connecting networks, toggling Wi-Fi or firewall). It would need the owner to approve each
change on screen before it runs.

## Limits

`lan_neighbors` shows only devices this PC has recently talked to, not everything on the network.
