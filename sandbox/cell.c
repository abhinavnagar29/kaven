// cell: run one untrusted program with no network, no view of your files, and hard limits.
//
//   cell --work DIR [--keep] [--ro PATH]... [limits] -- PROGRAM ARGS...
//
// The program sees a private in-memory copy of DIR at /work, so it can neither damage DIR nor fill the
// disk. With --keep, files it wrote are copied back once it has ended by itself.
//
// Each layer below would stop most attacks alone. They are stacked so that a hole in one is not a way out:
//   1. namespaces   the program gets its own process list, network (empty), mounts and user ids
//   2. a new root   only /usr, a few device files, a private /tmp and /work exist; the rest is unmounted
//   3. Landlock     the kernel refuses file access outside those same paths, whatever the mounts say
//   4. seccomp      only system calls a normal program needs are let through
//   5. cgroup       memory, processes and CPU are capped for the whole tree, not for each process
//   6. supervisor   wall clock and output are capped from outside, then the tree is killed
//
// Three processes: the supervisor (outside), "init" (pid 1 inside, reaps orphans) and the program itself.
// When init dies the kernel kills everything in its pid namespace, so nothing can be left running.
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <linux/audit.h>
#include <linux/capability.h>
#include <linux/filter.h>
#include <linux/landlock.h>
#include <linux/seccomp.h>
#include <limits.h>
#include <poll.h>
#include <sched.h>
#include <signal.h>
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define MAX_RO 16
#define SETUP_FAILED 125  // the program never started

static struct {
    const char *work, *report, *ro[MAX_RO];
    int n_ro, wall_ms, pids, keep;
    long memory_mb, output_kb, file_mb, cpu_percent;
    char **argv;
} opt = {.wall_ms = 10000, .pids = 64, .memory_mb = 256, .output_kb = 256, .file_mb = 64, .cpu_percent = 100};

static int error_fd = 2;  // inside the cell this is a pipe to the supervisor

static _Noreturn void die(const char *format, ...) {
    char text[512];
    va_list args;
    int saved = errno;
    va_start(args, format);
    int n = vsnprintf(text, sizeof text, format, args);
    va_end(args);
    if (n > (int)sizeof text - 1) n = sizeof text - 1;
    if (saved && n < (int)sizeof text - 1) n += snprintf(text + n, sizeof text - n, ": %s", strerror(saved));
    if (n > (int)sizeof text - 1) n = sizeof text - 1;
    if (write(error_fd, text, n) < 0) {}
    _exit(SETUP_FAILED);
}

static int put(const char *path, const char *text) {
    int fd = open(path, O_WRONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    ssize_t n = write(fd, text, strlen(text));
    int saved = errno;
    close(fd);
    errno = saved;
    return n == (ssize_t)strlen(text) ? 0 : -1;
}

static long read_number(const char *dir, const char *file, const char *key) {
    char path[PATH_MAX + 64], line[256];
    snprintf(path, sizeof path, "%s/%s", dir, file);
    FILE *f = fopen(path, "re");
    long value = -1;
    while (f && fgets(line, sizeof line, f)) {
        size_t k = key ? strlen(key) : 0;
        if (!key || (!strncmp(line, key, k) && line[k] == ' ')) { value = atol(line + k); break; }
    }
    if (f) fclose(f);
    return value;
}

static long now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

// ---------- 5. cgroup: limits shared by the whole process tree ----------

static char cgroup[PATH_MAX + 32];

// systemd gives each logged-in user a cgroup they own (user@UID.service). Climb to it from our own.
static int make_cgroup(void) {
    char line[PATH_MAX] = "", base[PATH_MAX + 16], path[PATH_MAX + 64], value[64];
    FILE *f = fopen("/proc/self/cgroup", "re");
    if (!f || !fgets(line, sizeof line, f)) { if (f) fclose(f); return -1; }
    fclose(f);
    line[strcspn(line, "\n")] = 0;
    char *service = strstr(line, "user@");
    if (strncmp(line, "0::", 3)) return -1;
    if (service) { char *end = strchr(service, '/'); if (end) *end = 0; }
    const char *override = getenv("CELL_CGROUP");  // for servers and CI, where no user session exists
    snprintf(base, sizeof base, "%s%s", override ? "" : "/sys/fs/cgroup", override ? override : line + 3);
    if (!service && !override) return -1;
    DIR *dir = opendir(base);  // a supervisor that was killed could not remove its own
    for (struct dirent *e; dir && (e = readdir(dir));) {
        int pid;
        if (sscanf(e->d_name, "cell-%d", &pid) == 1 && kill(pid, 0) && errno == ESRCH) unlinkat(dirfd(dir), e->d_name, AT_REMOVEDIR);
    }
    if (dir) closedir(dir);
    if (snprintf(cgroup, sizeof cgroup, "%s/cell-%d", base, getpid()) >= (int)sizeof cgroup) return -1;
    if (mkdir(cgroup, 0755)) return -1;
    struct { const char *file; long value; } limits[] = {
        {"memory.max", opt.memory_mb << 20}, {"memory.swap.max", 0}, {"pids.max", opt.pids}, {"memory.oom.group", 1}};
    for (size_t i = 0; i < sizeof limits / sizeof *limits; i++) {
        snprintf(path, sizeof path, "%s/%s", cgroup, limits[i].file);
        snprintf(value, sizeof value, "%ld", limits[i].value);
        if (put(path, value)) { rmdir(cgroup); cgroup[0] = 0; return -1; }
    }
    snprintf(path, sizeof path, "%s/cpu.max", cgroup);
    snprintf(value, sizeof value, "%ld 100000", opt.cpu_percent * 1000);
    if (put(path, value)) { rmdir(cgroup); cgroup[0] = 0; return -1; }
    return 0;
}

static void kill_cgroup(void) {
    char path[PATH_MAX + 64];
    if (!cgroup[0]) return;
    snprintf(path, sizeof path, "%s/cgroup.kill", cgroup);
    put(path, "1");
    for (int i = 0; i < 200 && rmdir(cgroup) && errno == EBUSY; i++) usleep(5000);
}

// ---------- 2. a new root that holds almost nothing ----------

static void bind(const char *from, const char *to, int readonly) {
    if (mount(from, to, NULL, MS_BIND | MS_REC, NULL)) die("bind %s", from);
    // A bind mount only becomes read-only through a second call. mount_setattr covers mounts beneath it too.
    struct mount_attr attr = {.attr_set = MOUNT_ATTR_NOSUID | MOUNT_ATTR_NODEV | (readonly ? MOUNT_ATTR_RDONLY : 0)};
    if (syscall(SYS_mount_setattr, AT_FDCWD, to, AT_RECURSIVE, &attr, sizeof attr)) die("protect %s", from);
}

static void make_dirs(char *path) {
    for (char *p = strchr(path + 1, '/'); p; p = strchr(p + 1, '/')) { *p = 0; mkdir(path, 0755); *p = '/'; }
    mkdir(path, 0755);
}

static int new_root(void) {
    char to[PATH_MAX], options[96];
    const char *root = "/tmp";
    if (mount(NULL, "/", NULL, MS_REC | MS_PRIVATE, NULL)) die("make mounts private");
    int work = open(opt.work, O_RDONLY | O_DIRECTORY | O_CLOEXEC);  // still reachable through this once unmounted
    int ro[MAX_RO];
    if (work < 0) die("open work folder %s", opt.work);
    for (int i = 0; i < opt.n_ro; i++) if ((ro[i] = open(opt.ro[i], O_PATH | O_CLOEXEC)) < 0) die("open %s", opt.ro[i]);
    if (mount("root", root, "tmpfs", MS_NOSUID | MS_NODEV, "size=1m,mode=755")) die("mount new root");
    if (chdir(root)) die("enter new root");

    mkdir("usr", 0755);
    bind("/usr", "usr", 1);
    const char *links[] = {"bin", "sbin", "lib", "lib64"};
    for (int i = 0; i < 4; i++) {
        snprintf(to, sizeof to, "usr/%s", links[i]);
        if (symlink(to, links[i])) die("link %s", links[i]);
    }
    mkdir("etc", 0755);
    const char *etc[] = {"/etc/ld.so.cache", "/etc/alternatives"};  // the loader and versioned commands need these
    for (int i = 0; i < 2; i++) {
        struct stat st;
        if (stat(etc[i], &st)) continue;
        if (S_ISDIR(st.st_mode)) mkdir(etc[i] + 1, 0755); else close(open(etc[i] + 1, O_CREAT | O_WRONLY | O_CLOEXEC, 0644));
        bind(etc[i], etc[i] + 1, 1);
    }
    mkdir("dev", 0755);
    const char *devices[] = {"null", "zero", "full", "random", "urandom"};
    for (int i = 0; i < 5; i++) {
        char from[32];
        snprintf(from, sizeof from, "/dev/%s", devices[i]);
        close(open(from + 1, O_CREAT | O_WRONLY | O_CLOEXEC, 0644));
        if (mount(from, from + 1, NULL, MS_BIND, NULL)) die("bind %s", from);
    }
    mkdir("tmp", 0755);
    snprintf(options, sizeof options, "size=%ldm,mode=700,nr_inodes=10000", opt.file_mb);
    if (mount("tmp", "tmp", "tmpfs", MS_NOSUID | MS_NODEV, options)) die("mount /tmp");
    for (int i = 0; i < opt.n_ro; i++) {
        char from[64];
        struct stat st;
        snprintf(to, sizeof to, ".%s", opt.ro[i]);
        fstat(ro[i], &st);
        if (S_ISDIR(st.st_mode)) make_dirs(to);
        else { char *cut = strrchr(to, '/'); *cut = 0; make_dirs(to); *cut = '/'; close(open(to, O_CREAT | O_WRONLY | O_CLOEXEC, 0644)); }
        snprintf(from, sizeof from, "/proc/self/fd/%d", ro[i]);
        bind(from, to, 1);
    }
    mkdir("work", 0755);
    if (mount("work", "work", "tmpfs", MS_NOSUID | MS_NODEV, options)) die("mount /work");
    mkdir("proc", 0555);
    if (mount("proc", "proc", "proc", MS_NOSUID | MS_NODEV | MS_NOEXEC, "hidepid=2")) die("mount /proc");

    // Swap roots, then drop the old one. After this no path leads back to the real file system.
    if (syscall(SYS_pivot_root, ".", ".")) die("pivot_root");
    if (umount2(".", MNT_DETACH)) die("unmount old root");
    struct mount_attr attr = {.attr_set = MOUNT_ATTR_RDONLY};
    if (syscall(SYS_mount_setattr, AT_FDCWD, "/", 0, &attr, sizeof attr)) die("protect new root");
    if (chdir("/work")) die("enter /work");
    return work;
}

// Copies files and folders. Links are recreated on the way in and ignored on the way out: a link the
// program made could point anywhere in your real file system.
static void copy_tree(int from, int to, int out, int depth) {
    DIR *dir = fdopendir(from);
    if (!dir) die("read folder");
    if (depth > 32) { errno = 0; die("folders nested too deeply"); }
    for (struct dirent *e; (e = readdir(dir));) {
        struct stat st, old;
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        if (fstatat(from, e->d_name, &st, AT_SYMLINK_NOFOLLOW)) die("look at %s", e->d_name);
        if (S_ISDIR(st.st_mode)) {
            if (mkdirat(to, e->d_name, 0755) && errno != EEXIST) die("make folder %s", e->d_name);
            int a = openat(from, e->d_name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            int b = openat(to, e->d_name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            if (a < 0 || b < 0) die("open folder %s", e->d_name);
            copy_tree(a, b, out, depth + 1);
            close(b);
        } else if (S_ISLNK(st.st_mode) && !out) {
            char target[PATH_MAX];
            ssize_t n = readlinkat(from, e->d_name, target, sizeof target - 1);
            if (n < 0) die("read link %s", e->d_name);
            target[n] = 0;
            if (symlinkat(target, to, e->d_name)) die("make link %s", e->d_name);
        } else if (S_ISREG(st.st_mode)) {
            if (out && !fstatat(to, e->d_name, &old, AT_SYMLINK_NOFOLLOW) && old.st_size == st.st_size &&
                old.st_mtim.tv_sec == st.st_mtim.tv_sec && old.st_mtim.tv_nsec == st.st_mtim.tv_nsec) continue;  // not touched
            int a = openat(from, e->d_name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
            int b = openat(to, e->d_name, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW | O_CLOEXEC, st.st_mode & 0755);
            if (a < 0 || b < 0) die("copy %s", e->d_name);
            char buffer[65536];
            ssize_t n;
            while ((n = read(a, buffer, sizeof buffer)) > 0) if (write(b, buffer, n) != n) die("copy %s", e->d_name);
            if (n < 0) die("copy %s", e->d_name);
            struct timespec times[2] = {st.st_atim, st.st_mtim};
            futimens(b, times);
            close(a); close(b);
        }
    }
    closedir(dir);
}

// ---------- 3. Landlock ----------

static void allow_path(int rules, const char *path, uint64_t access) {
    struct landlock_path_beneath_attr rule = {.allowed_access = access, .parent_fd = open(path, O_PATH | O_CLOEXEC)};
    struct stat st;
    if (rule.parent_fd < 0) { if (errno == ENOENT) return; die("landlock open %s", path); }
    fstat(rule.parent_fd, &st);
    if (!S_ISDIR(st.st_mode)) rule.allowed_access &= LANDLOCK_ACCESS_FS_EXECUTE | LANDLOCK_ACCESS_FS_READ_FILE | LANDLOCK_ACCESS_FS_WRITE_FILE;
    if (syscall(SYS_landlock_add_rule, rules, LANDLOCK_RULE_PATH_BENEATH, &rule, 0)) die("landlock rule %s", path);
    close(rule.parent_fd);
}

static void landlock(void) {
    const uint64_t read = LANDLOCK_ACCESS_FS_EXECUTE | LANDLOCK_ACCESS_FS_READ_FILE | LANDLOCK_ACCESS_FS_READ_DIR;
    const uint64_t write = LANDLOCK_ACCESS_FS_WRITE_FILE | LANDLOCK_ACCESS_FS_REMOVE_DIR | LANDLOCK_ACCESS_FS_REMOVE_FILE |
        LANDLOCK_ACCESS_FS_MAKE_DIR | LANDLOCK_ACCESS_FS_MAKE_REG | LANDLOCK_ACCESS_FS_MAKE_SYM |
        LANDLOCK_ACCESS_FS_REFER | LANDLOCK_ACCESS_FS_TRUNCATE;
    const uint64_t special = LANDLOCK_ACCESS_FS_MAKE_CHAR | LANDLOCK_ACCESS_FS_MAKE_BLOCK | LANDLOCK_ACCESS_FS_MAKE_SOCK | LANDLOCK_ACCESS_FS_MAKE_FIFO;
    long abi = syscall(SYS_landlock_create_ruleset, NULL, 0, LANDLOCK_CREATE_RULESET_VERSION);
    if (abi < 3) { errno = 0; die("this kernel's Landlock is too old (version %ld, need 3)", abi); }
    struct landlock_ruleset_attr attr = {.handled_access_fs = read | write | special};
    int rules = syscall(SYS_landlock_create_ruleset, &attr, sizeof attr, 0);
    if (rules < 0) die("landlock");
    allow_path(rules, "/usr", read);
    allow_path(rules, "/etc/ld.so.cache", read);
    allow_path(rules, "/etc/alternatives", read);
    const char *devices[] = {"/dev/null", "/dev/zero", "/dev/full", "/dev/random", "/dev/urandom"};
    for (int i = 0; i < 5; i++) allow_path(rules, devices[i], LANDLOCK_ACCESS_FS_READ_FILE | LANDLOCK_ACCESS_FS_WRITE_FILE);
    for (int i = 0; i < opt.n_ro; i++) allow_path(rules, opt.ro[i], read);
    allow_path(rules, "/work", read | write);
    allow_path(rules, "/tmp", read | write);
    allow_path(rules, "/proc", read);
    if (syscall(SYS_landlock_restrict_self, rules, 0)) die("landlock restrict");
    close(rules);
}

// ---------- 4. seccomp: an allow list, so a system call nobody thought about is refused ----------
// Refused calls return "not permitted", which programs handle, and which tells an agent what went wrong.

#define ALLOW(name) BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_##name, 0, 1), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)
#define ARG(n) (offsetof(struct seccomp_data, args) + 8 * (n))  // the low half on little-endian machines
#define NEW_NAMESPACES (CLONE_NEWUSER | CLONE_NEWNS | CLONE_NEWPID | CLONE_NEWNET | CLONE_NEWIPC | CLONE_NEWUTS | CLONE_NEWCGROUP)

static void seccomp(void) {
#ifndef __x86_64__
#error "cell's system call list is written for x86-64"
#endif
    struct sock_filter filter[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, arch)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_X86_64, 1, 0),  // 32-bit calls use other numbers
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
        // files
        ALLOW(read), ALLOW(write), ALLOW(readv), ALLOW(writev), ALLOW(pread64), ALLOW(pwrite64), ALLOW(preadv), ALLOW(pwritev),
        ALLOW(open), ALLOW(openat), ALLOW(close), ALLOW(close_range), ALLOW(lseek), ALLOW(stat), ALLOW(fstat), ALLOW(lstat),
        ALLOW(newfstatat), ALLOW(statx), ALLOW(statfs), ALLOW(fstatfs), ALLOW(access), ALLOW(faccessat), ALLOW(faccessat2),
        ALLOW(getdents64), ALLOW(getcwd), ALLOW(chdir), ALLOW(fchdir), ALLOW(readlink), ALLOW(readlinkat), ALLOW(rename),
        ALLOW(renameat), ALLOW(renameat2), ALLOW(mkdir), ALLOW(mkdirat), ALLOW(rmdir), ALLOW(unlink), ALLOW(unlinkat),
        ALLOW(symlink), ALLOW(symlinkat), ALLOW(link), ALLOW(linkat), ALLOW(chmod), ALLOW(fchmod), ALLOW(fchmodat),
        ALLOW(truncate), ALLOW(ftruncate), ALLOW(fallocate), ALLOW(fsync), ALLOW(fdatasync), ALLOW(utimensat), ALLOW(umask),
        ALLOW(fcntl), ALLOW(flock), ALLOW(dup), ALLOW(dup2), ALLOW(dup3), ALLOW(pipe), ALLOW(pipe2), ALLOW(fadvise64),
        ALLOW(copy_file_range), ALLOW(sendfile), ALLOW(memfd_create), ALLOW(getxattr), ALLOW(lgetxattr), ALLOW(fgetxattr), ALLOW(listxattr),
        // memory
        ALLOW(mmap), ALLOW(munmap), ALLOW(mprotect), ALLOW(mremap), ALLOW(madvise), ALLOW(brk), ALLOW(msync), ALLOW(mincore),
        // processes and threads
        ALLOW(fork), ALLOW(vfork), ALLOW(execve), ALLOW(execveat), ALLOW(exit), ALLOW(exit_group), ALLOW(wait4), ALLOW(waitid),
        ALLOW(getpid), ALLOW(getppid), ALLOW(gettid), ALLOW(getpgid), ALLOW(getpgrp), ALLOW(setpgid), ALLOW(getsid), ALLOW(setsid),
        ALLOW(getuid), ALLOW(geteuid), ALLOW(getgid), ALLOW(getegid), ALLOW(getresuid), ALLOW(getresgid), ALLOW(getgroups),
        ALLOW(kill), ALLOW(tgkill), ALLOW(set_tid_address), ALLOW(set_robust_list), ALLOW(get_robust_list), ALLOW(rseq), ALLOW(futex),
        ALLOW(arch_prctl), ALLOW(sched_yield), ALLOW(sched_getaffinity), ALLOW(sched_getparam),
        ALLOW(sched_getscheduler), ALLOW(sched_get_priority_max), ALLOW(sched_get_priority_min), ALLOW(getpriority),
        ALLOW(getrlimit), ALLOW(setrlimit), ALLOW(prlimit64), ALLOW(getrusage), ALLOW(times), ALLOW(sysinfo), ALLOW(uname), ALLOW(getrandom),
        // signals, time and waiting
        ALLOW(rt_sigaction), ALLOW(rt_sigprocmask), ALLOW(rt_sigreturn), ALLOW(rt_sigpending), ALLOW(rt_sigtimedwait), ALLOW(rt_sigsuspend),
        ALLOW(sigaltstack), ALLOW(alarm), ALLOW(pause), ALLOW(setitimer), ALLOW(getitimer), ALLOW(nanosleep), ALLOW(clock_nanosleep),
        ALLOW(clock_gettime), ALLOW(clock_getres), ALLOW(gettimeofday), ALLOW(time), ALLOW(restart_syscall), ALLOW(poll), ALLOW(ppoll),
        ALLOW(select), ALLOW(pselect6), ALLOW(epoll_create), ALLOW(epoll_create1), ALLOW(epoll_ctl), ALLOW(epoll_wait), ALLOW(epoll_pwait),
        ALLOW(eventfd), ALLOW(eventfd2), ALLOW(timerfd_create), ALLOW(timerfd_settime), ALLOW(timerfd_gettime), ALLOW(signalfd4),
        // clone3 keeps its flags in memory, where a filter cannot see them. "Not implemented" makes libc use clone.
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_clone3, 0, 1), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | ENOSYS),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_clone, 0, 4),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, ARG(0)),
        BPF_JUMP(BPF_JMP | BPF_JSET | BPF_K, NEW_NAMESPACES, 0, 1), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
        // terminal queries only. TIOCSTI, for one, can type into the terminal cell was started from.
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_ioctl, 0, 7),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, ARG(1)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 0x5401 /* TCGETS */, 4, 0), BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 0x5413 /* TIOCGWINSZ */, 3, 0),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 0x5451 /* FIOCLEX */, 2, 0), BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, 0x541B /* FIONREAD */, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
        // naming a thread is harmless; the rest of prctl is not needed
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_prctl, 0, 3), BPF_STMT(BPF_LD | BPF_W | BPF_ABS, ARG(0)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, PR_SET_NAME, 0, 1), BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
    };
    struct sock_fprog program = {.len = sizeof filter / sizeof *filter, .filter = filter};
    if (prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &program)) die("seccomp");
}

// ---------- inside the cell ----------

static void drop_privileges(void) {
    for (int cap = 0; cap <= CAP_LAST_CAP; cap++) prctl(PR_CAPBSET_DROP, cap);
    struct __user_cap_header_struct header = {.version = _LINUX_CAPABILITY_VERSION_3};
    struct __user_cap_data_struct none[2] = {{0}};
    if (syscall(SYS_capset, &header, none)) die("drop capabilities");
}

static void limit(int resource, rlim_t value) {
    struct rlimit r = {value, value};
    if (setrlimit(resource, &r)) die("setrlimit");
}

static _Noreturn void start_program(int have_cgroup) {
    limit(RLIMIT_CORE, 0);
    limit(RLIMIT_NOFILE, 256);
    limit(RLIMIT_FSIZE, (rlim_t)opt.file_mb << 20);
    limit(RLIMIT_CPU, opt.wall_ms / 1000 * (opt.cpu_percent / 100 + 1) + 1);
    if (!have_cgroup) limit(RLIMIT_AS, (rlim_t)opt.memory_mb << 20);
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) die("no_new_privs");
    landlock();
    drop_privileges();
    char *env[] = {"PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8", "HOME=/work", "TMPDIR=/tmp", NULL};
    seccomp();
    execvpe(opt.argv[0], opt.argv, env);
    die("start %s", opt.argv[0]);
}

static pid_t program_pid;
static void on_term(int s) { (void)s; if (program_pid > 0) kill(program_pid, SIGKILL); }

static _Noreturn void init(int go, int have_cgroup) {
    char ready;
    prctl(PR_SET_PDEATHSIG, SIGKILL);  // if the supervisor dies, so does everything here
    if (read(go, &ready, 1) != 1) _exit(SETUP_FAILED);  // wait until ids are mapped and limits apply
    close(go);
    setsid();  // no controlling terminal
    if (sethostname("cell", 4)) {
        errno = 0;  // Ubuntu lets anyone create a user namespace, then gives it no rights
        die("this system does not allow unprivileged sandboxes. Run once: sudo sandbox/install-apparmor.sh");
    }
    int host = new_root(), work = open("/work", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    copy_tree(dup(host), work, 0, 0);
    program_pid = fork();
    if (program_pid < 0) die("fork");
    if (!program_pid) start_program(have_cgroup);
    signal(SIGTERM, on_term);
    close(0); close(1); close(2);
    int status, result = SETUP_FAILED;
    for (pid_t p; (p = wait(&status)) > 0 || errno == EINTR;)
        if (p == program_pid) { result = WIFSIGNALED(status) ? 128 + WTERMSIG(status) : WEXITSTATUS(status); break; }
    if (opt.keep) {
        kill(-1, SIGKILL);  // nothing may change the files while they are copied
        while (wait(NULL) > 0 || errno == EINTR) {}
        lseek(work, 0, SEEK_SET);
        copy_tree(work, host, 1, 0);
    }
    _exit(result);
}

// ---------- 6. the supervisor ----------

struct stream { int from, to; size_t total; };

static int move(struct stream *s, size_t *used) {  // returns 0 at end of file
    char buffer[16384];
    ssize_t n = read(s->from, buffer, sizeof buffer);
    if (n <= 0) return n < 0 && (errno == EINTR || errno == EAGAIN);
    size_t cap = (size_t)opt.output_kb << 10, room = *used < cap ? cap - *used : 0, keep = (size_t)n < room ? (size_t)n : room;
    for (size_t done = 0; done < keep;) {
        ssize_t w = write(s->to, buffer + done, keep - done);
        if (w <= 0) break;
        done += w;
    }
    s->total += n;
    *used += n;
    return 1;
}

static void close_inherited(void) { syscall(SYS_close_range, 3U, ~0U, 0U); }

static void make_pipe(int p[2]) { if (pipe2(p, O_CLOEXEC)) die("pipe"); }

static int supervise(void) {
    int go[2], err[2], outp[2], errp[2];
    long start = now_ms();
    close_inherited();
    signal(SIGPIPE, SIG_IGN);
    make_pipe(go); make_pipe(err); make_pipe(outp); make_pipe(errp);
    int have_cgroup = !make_cgroup();
    if (!have_cgroup) fprintf(stderr, "cell: no cgroup available, memory is limited per process only\n");

    int flags = CLONE_NEWUSER | CLONE_NEWNS | CLONE_NEWPID | CLONE_NEWNET | CLONE_NEWIPC | CLONE_NEWUTS | CLONE_NEWCGROUP;
    pid_t child = syscall(SYS_clone, flags | SIGCHLD, 0, 0, 0, 0);
    if (child < 0) { kill_cgroup(); die("create namespaces"); }
    if (!child) {
        close(go[1]); close(err[0]);
        error_fd = err[1];
        int null = open("/dev/null", O_RDONLY | O_CLOEXEC);
        dup2(null, 0); dup2(outp[1], 1); dup2(errp[1], 2);
        init(go[0], have_cgroup);
    }
    close(go[0]); close(err[1]); close(outp[1]); close(errp[1]);

    char path[64], map[64], problem[512] = "";
    // Outside, the program is still you. Inside it is an ordinary user (1000), and never root.
    snprintf(path, sizeof path, "/proc/%d/setgroups", child);
    int bad = put(path, "deny");
    snprintf(path, sizeof path, "/proc/%d/uid_map", child);
    snprintf(map, sizeof map, "1000 %d 1", getuid());
    bad |= put(path, map);
    snprintf(path, sizeof path, "/proc/%d/gid_map", child);
    snprintf(map, sizeof map, "1000 %d 1", getgid());
    bad |= put(path, map);
    if (bad) snprintf(problem, sizeof problem, "could not map user ids: %s", strerror(errno));
    if (have_cgroup && !problem[0]) {
        char procs[sizeof cgroup + 32];
        snprintf(procs, sizeof procs, "%s/cgroup.procs", cgroup);
        snprintf(map, sizeof map, "%d", child);
        if (put(procs, map)) snprintf(problem, sizeof problem, "could not move into the cgroup: %s", strerror(errno));
    }
    if (problem[0]) kill(child, SIGKILL);
    else if (write(go[1], "x", 1) != 1) snprintf(problem, sizeof problem, "the cell did not start");
    close(go[1]);

    struct stream streams[2] = {{outp[0], 1, 0}, {errp[0], 2, 0}};
    struct pollfd fds[4] = {{outp[0], POLLIN, 0}, {errp[0], POLLIN, 0}, {err[0], POLLIN, 0}, {syscall(SYS_pidfd_open, child, 0), POLLIN, 0}};
    size_t used = 0;
    int status = 0, ended = 0, timed_out = 0;
    long deadline = start + opt.wall_ms;
    while (!ended) {
        long left = deadline - now_ms();
        if (left <= 0) { timed_out = 1; break; }
        poll(fds, 4, left < 50 ? left : 50);
        for (int i = 0; i < 2; i++) if (fds[i].fd >= 0 && fds[i].revents && !move(&streams[i], &used)) fds[i].fd = -1;
        if (fds[2].fd >= 0 && fds[2].revents) {
            ssize_t n = read(err[0], problem, sizeof problem - 1);
            if (n > 0) problem[n] = 0;
            fds[2].fd = -1;
        }
        if (used > ((size_t)opt.output_kb << 10) * 4) break;  // not just chatty: flooding
        ended = waitpid(child, &status, WNOHANG) == child;
    }
    long oom = 0, peak = -1, refused = 0, cpu = -1;
    if (cgroup[0]) {
        oom = read_number(cgroup, "memory.events", "oom_kill");
        refused = read_number(cgroup, "pids.events", "max");
        peak = read_number(cgroup, "memory.peak", NULL);
        cpu = read_number(cgroup, "cpu.stat", "usage_usec") / 1000;
    }
    if (!ended) kill(child, SIGKILL);
    kill_cgroup();
    if (!ended) waitpid(child, &status, 0);
    for (int i = 0; i < 2; i++) if (fds[i].fd >= 0) { fcntl(streams[i].from, F_SETFL, O_NONBLOCK); while (used < ((size_t)opt.output_kb << 10) && move(&streams[i], &used) && errno != EAGAIN) {} }

    int code = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
    const char *why = problem[0] ? "setup-failed" : timed_out ? "timeout" : oom > 0 ? "memory" : !ended ? "output" : code == 128 + SIGSYS ? "blocked" : code > 128 ? "signal" : "exited";
    if (problem[0]) { fprintf(stderr, "cell: %s\n", problem); code = SETUP_FAILED; }
    else if (timed_out) code = 124;
    if (opt.report) {
        FILE *f = fopen(opt.report, "we");
        if (f) {
            fprintf(f, "{\"reason\": \"%s\", \"code\": %d, \"wall_ms\": %ld, \"cpu_ms\": %ld, \"peak_kb\": %ld, \"forks_refused\": %ld, \"output_bytes\": %zu, \"truncated\": %s, \"cgroup\": %s}\n",
                    why, code, now_ms() - start, cpu, peak < 0 ? -1 : peak >> 10, refused, used, used > ((size_t)opt.output_kb << 10) ? "true" : "false",
                    have_cgroup ? "true" : "false");
            fclose(f);
        }
    }
    return code;
}

static long number(const char *name, const char *text, long low, long high) {
    char *end;
    errno = 0;
    long v = text ? strtol(text, &end, 10) : 0;
    if (!text || errno || end == text || *end || v < low || v > high) { errno = 0; die("%s must be a number from %ld to %ld\n", name, low, high); }
    return v;
}

int main(int argc, char **argv) {
    int i = 1;
    errno = 0;
    for (; i < argc && strcmp(argv[i], "--"); i++) {
        const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!strcmp(a, "--keep")) { opt.keep = 1; continue; }
        if (!strcmp(a, "--work")) opt.work = v ? realpath(v, NULL) : NULL;
        else if (!strcmp(a, "--ro")) {
            if (opt.n_ro == MAX_RO) die("too many --ro paths\n");
            if (!v || !(opt.ro[opt.n_ro++] = realpath(v, NULL))) die("--ro %s", v ? v : "");
        }
        else if (!strcmp(a, "--report")) opt.report = v;
        else if (!strcmp(a, "--wall-ms")) opt.wall_ms = number(a, v, 10, 3600000);
        else if (!strcmp(a, "--memory-mb")) opt.memory_mb = number(a, v, 8, 1 << 20);
        else if (!strcmp(a, "--pids")) opt.pids = number(a, v, 2, 10000);
        else if (!strcmp(a, "--output-kb")) opt.output_kb = number(a, v, 1, 1 << 20);
        else if (!strcmp(a, "--file-mb")) opt.file_mb = number(a, v, 1, 1 << 20);
        else if (!strcmp(a, "--cpu-percent")) opt.cpu_percent = number(a, v, 5, 10000);
        else die("unknown option %s\n", a);
        i++;
    }
    opt.argv = argv + i + 1;
    if (!opt.work || i + 1 >= argc) {
        fputs("usage: cell --work DIR [--keep] [--ro PATH]... [--wall-ms N] [--memory-mb N] [--pids N] [--cpu-percent N]\n"
              "            [--file-mb N] [--output-kb N] [--report FILE] -- PROGRAM ARGS...\n", stderr);
        return SETUP_FAILED;
    }
    if (geteuid() == 0) { fputs("cell: refusing to run as root\n", stderr); return SETUP_FAILED; }
    return supervise();
}
