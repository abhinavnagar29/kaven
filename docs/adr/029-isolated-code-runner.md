# ADR 029: Code the agent writes runs in its own sandbox, or not at all

Status: accepted, 2026-12-31.

## Decision

- `sandbox/cell.c` runs one program with six layers: namespaces, a new root file system, Landlock, a seccomp allow list, a cgroup and an outside supervisor. See `sandbox/README.md`.
- The program works on an in-memory copy of its folder. Results are copied back only with `--keep`, and links it made are ignored.
- On Linux there is no weaker mode. If isolation is not available, the code does not run.
- Isolated code needs no click. That is the point: the agent can try things freely because nothing it tries can matter.

## Why

ADR 023 ran code in a temporary folder with the owner's full permissions and relied on him reading it first. People stop reading after the tenth click.
Docker was considered: it needs a daemon with root rights, about half a second to start, and hides the parts worth understanding. `cell` starts in 5 ms.

## Limits

- One kernel is shared with the host. A kernel bug reachable through the allowed system calls would be a way out; a virtual machine would not have that.
- x86-64 and Linux only. On Windows the agent asks before each program and says that it is not isolated.
- Ubuntu 23.10 and later need one `sudo sandbox/install-apparmor.sh`. The desktop shortcut, the button on the page, and a job that needs to run code all offer the same thing through Ubuntu's password window. Refusing means the code does not run.
