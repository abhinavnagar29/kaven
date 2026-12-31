# cell: run one untrusted program

```
make
cell --work DIR [--keep] [--ro PATH]... [--memory-mb 256] [--wall-ms 10000] [--pids 64] -- PROGRAM ARGS...
```

The program gets a private copy of DIR in memory, no network, no view of your files or processes, and hard limits. It starts
in about 5 ms (median of 100 runs on a Ryzen 5 4600H).

## The layers

| Layer | What it takes away |
| --- | --- |
| Namespaces | Other processes, the network, your user id, the host name |
| New root (`pivot_root`) | Every file except `/usr` (read-only), five device files, `/tmp` and `/work` |
| Landlock | The same paths again, enforced in another part of the kernel |
| seccomp | About 200 system calls: sockets, mounts, `ptrace`, `io_uring`, `bpf`, new namespaces, 32-bit calls |
| cgroup | More memory, processes or CPU than allowed, counted for the whole process tree |
| Supervisor | Running for ever, printing for ever, leaving something behind |

Each would stop most attacks alone. They are stacked so that a hole in one is not a way out.

## Details that were easy to get wrong

- **`clone3` hides its flags in memory**, where a seccomp filter cannot look. The filter answers "not implemented", and libc falls back to `clone`, which can be checked.
- **`int 0x80` uses other system call numbers.** The filter kills any call that is not 64-bit.
- **The disk can be filled with files that no longer have a name.** So the program never gets a real folder, only memory that counts towards its limit.
- **Copying results back is an attack surface.** Links are skipped and files are opened without following links, or `out -> ~/.bashrc` would overwrite your shell settings.
- **If the supervisor is killed**, `PR_SET_PDEATHSIG` ends pid 1 inside, and with it the whole process namespace.

## Attacks

`tests/test_cell_attacks.py` has 76 tests. Where it is harmless, the same attack first runs outside and must succeed there, so a typo cannot pass for a defence.

```
ops/travo attack
```

## Ubuntu 23.10 and later

Ubuntu gives unprivileged user namespaces no rights unless an AppArmor profile names the program. Once:

```
sudo sandbox/install-apparmor.sh
```

It copies `cell` to `/usr/local/bin`, where only root can replace it, and installs a profile that allows it user namespaces.

## What it does not protect from

A bug in the kernel itself, reachable through the calls that are allowed. For code from a determined attacker use a virtual machine.
