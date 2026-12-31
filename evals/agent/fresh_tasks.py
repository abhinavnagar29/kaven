"""Eight more projects, written after the agent was last changed and never used to change it.

The other tasks showed us what to fix, so a better score on them could be mere fitting. These say whether the
fixes carry over. If one of these ever guides a change, move it to code_tasks.py and write a new one.
"""
from evals.agent.code_tasks import FAILING, CodeTask

TASKS = [
    CodeTask("fresh-merge-ranges", {"ranges.py": """def merge(ranges):
    \"\"\"Join ranges that overlap or touch: [(1, 3), (3, 5)] becomes [(1, 5)].\"\"\"
    out = []
    for start, end in sorted(ranges):
        if out and start < out[-1][1]:
            out[-1] = (out[-1][0], end)
        else:
            out.append((start, end))
    return out
"""}, "from ranges import merge\nassert merge([(1, 3), (3, 5)]) == [(1, 5)], merge([(1, 3), (3, 5)])\nassert merge([(1, 9), (2, 4)]) == [(1, 9)], merge([(1, 9), (2, 4)])\n",
    "from ranges import merge\nassert merge([]) == [] and merge([(5, 6), (1, 2)]) == [(1, 2), (5, 6)]\nassert merge([(1, 10), (2, 3), (4, 12), (12, 13), (20, 21)]) == [(1, 13), (20, 21)]\n",
    ("ranges.py", "        if out and start < out[-1][1]:\n            out[-1] = (out[-1][0], end)", "        if out and start <= out[-1][1]:\n            out[-1] = (out[-1][0], max(end, out[-1][1]))")),
    CodeTask("fresh-roman", {"roman.py": """VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def to_int(text):
    return sum(VALUES[c] for c in text)
"""}, "from roman import to_int\nassert to_int('XVI') == 16\nassert to_int('XIV') == 14, to_int('XIV')\n",
    "from roman import to_int\nfor t, n in dict(I=1, IV=4, IX=9, XL=40, XC=90, CD=400, CM=900, MCMXCIV=1994, MMXXVII=2027).items(): assert to_int(t) == n, t\n",
    ("roman.py", "    return sum(VALUES[c] for c in text)", "    n = [VALUES[c] for c in text] + [0]\n    return sum(-a if a < b else a for a, b in zip(n, n[1:]))")),
    CodeTask("fresh-flatten", {"nested.py": """def flatten(items):
    \"\"\"[1, [2, [3]]] becomes [1, 2, 3]. Strings stay whole.\"\"\"
    out = []
    for item in items:
        if isinstance(item, list):
            out.extend(item)
        else:
            out.append(item)
    return out
"""}, "from nested import flatten\nassert flatten([1, [2, [3]]]) == [1, 2, 3], flatten([1, [2, [3]]])\n",
    "from nested import flatten\nassert flatten([[[['ab']]], [], [1, [[], [2]]]]) == ['ab', 1, 2] and flatten([]) == []\n",
    ("nested.py", "out.extend(item)", "out.extend(flatten(item))")),
    CodeTask("fresh-timezone", {"clock.py": """from datetime import datetime, timedelta, timezone

INDIA = timezone(timedelta(hours=5, minutes=30))


def india_time(utc_text):
    \"\"\"'2026-12-31T20:00:00Z' (UTC) as India time, like '2027-01-01 01:30'.\"\"\"
    moment = datetime.fromisoformat(utc_text.replace("Z", ""))
    return moment.replace(tzinfo=INDIA).strftime("%Y-%m-%d %H:%M")
"""}, "from clock import india_time\nassert india_time('2026-12-31T20:00:00Z') == '2027-01-01 01:30', india_time('2026-12-31T20:00:00Z')\n",
    "from clock import india_time\nassert india_time('2026-01-01T00:00:00Z') == '2026-01-01 05:30' and india_time('2028-02-28T18:45:00Z') == '2028-02-29 00:15'\n",
    ("clock.py", "moment.replace(tzinfo=INDIA)", "moment.replace(tzinfo=timezone.utc).astimezone(INDIA)")),
    CodeTask("fresh-queue", {"jobs.py": """import heapq


class Jobs:
    \"\"\"Smallest priority number first. Equal priorities: first in, first out.\"\"\"

    def __init__(self):
        self.heap = []

    def add(self, priority, job):
        heapq.heappush(self.heap, (priority, job))

    def next(self):
        return heapq.heappop(self.heap)[1]
"""}, "from jobs import Jobs\nj = Jobs()\nj.add(1, 'zip'); j.add(1, 'ask')\nassert [j.next(), j.next()] == ['zip', 'ask'], 'equal priorities came out in the wrong order'\n",
    "from jobs import Jobs\nj = Jobs()\nj.add(2, {'a': 1}); j.add(2, {'b': 1}); j.add(0, {'c': 1}); j.add(2, {'a': 0})\nassert [j.next() for _ in range(4)] == [{'c': 1}, {'a': 1}, {'b': 1}, {'a': 0}]\n",
    ("jobs.py", "        self.heap = []\n\n    def add(self, priority, job):\n        heapq.heappush(self.heap, (priority, job))\n\n    def next(self):\n        return heapq.heappop(self.heap)[1]", "        self.heap = []\n        self.count = 0\n\n    def add(self, priority, job):\n        self.count += 1\n        heapq.heappush(self.heap, (priority, self.count, job))\n\n    def next(self):\n        return heapq.heappop(self.heap)[2]")),
    CodeTask("fresh-config", {"config.py": """DEFAULTS = {"theme": "dark", "window": {"width": 800, "height": 600}}


def load(user):
    \"\"\"DEFAULTS with the user's settings on top. DEFAULTS must never change.\"\"\"
    settings = DEFAULTS
    settings.update(user)
    return settings
"""}, "from config import load, DEFAULTS\nassert load({'theme': 'light'})['theme'] == 'light'\nassert load({})['theme'] == 'dark', 'an earlier call changed the defaults'\nassert load({'window': {'width': 1000}})['window'] == {'width': 1000, 'height': 600}, load({'window': {'width': 1000}})\n",
    "from config import load, DEFAULTS\na = load({})\na['window']['width'] = 1\nassert load({})['window'] == {'width': 800, 'height': 600}, 'changing a result changed the defaults'\nassert load({'new': 1})['new'] == 1 and 'new' not in DEFAULTS and load({'window': {'x': 5}})['window'] == {'width': 800, 'height': 600, 'x': 5}\n",
    ("config.py", "    settings = DEFAULTS\n    settings.update(user)\n    return settings", "    out = {k: dict(v) if isinstance(v, dict) else v for k, v in DEFAULTS.items()}\n    for k, v in user.items():\n        out[k] = {**out[k], **v} if isinstance(v, dict) and isinstance(out.get(k), dict) else v\n    return out")),
    CodeTask("fresh-email-mask", {"mask.py": """def mask(email):
    \"\"\"Hide the name except its first letter: asha@x.com becomes a***@x.com.\"\"\"
    name, domain = email.split("@")
    return name[0] + "*" * (len(name) - 1) + "@" + domain
"""}, "from mask import mask\nassert mask('asha@x.com') == 'a***@x.com'\nassert mask('raghavendra@x.com') == 'r***@x.com', 'the length of the name can be seen'\n",
    "from mask import mask\nassert mask('a@b.in') == 'a***@b.in' and mask('someone.long@uni.ac.in') == 's***@uni.ac.in'\n",
    ("mask.py", "\"*\" * (len(name) - 1)", "\"***\"")),
    CodeTask("fresh-c-reverse", {"reverse.c": """#include <string.h>

/* Reverses s in place. */
void reverse(char *s) {
    int n = strlen(s);
    for (int i = 0; i < n; i++) {
        char c = s[i];
        s[i] = s[n - i];
        s[n - i] = c;
    }
}
""", "main.c": """#include <stdio.h>
void reverse(char *s);

int main(int argc, char **argv) {
    for (int i = 1; i < argc; i++) { reverse(argv[i]); puts(argv[i]); }
}
"""}, "import subprocess\nsubprocess.run('gcc reverse.c main.c -o /tmp/r', shell=True, check=True)\nout = subprocess.check_output(['/tmp/r', 'abc'], text=True)\nassert out == 'cba\\n', repr(out)\n",
    "import subprocess\nsubprocess.run('gcc reverse.c main.c -o /tmp/r', shell=True, check=True)\nfor t in ('', 'a', 'ab', 'abcd', 'hello world'): assert subprocess.check_output(['/tmp/r', t], text=True) == t[::-1] + '\\n', t\n",
    ("reverse.c", "    for (int i = 0; i < n; i++) {\n        char c = s[i];\n        s[i] = s[n - i];\n        s[n - i] = c;", "    for (int i = 0; i < n / 2; i++) {\n        char c = s[i];\n        s[i] = s[n - 1 - i];\n        s[n - 1 - i] = c;")),
]
assert all(t.goal == FAILING for t in TASKS)
