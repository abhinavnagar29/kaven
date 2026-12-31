"""Twenty small projects with one real kind of bug each.

shown:  the test the agent can see and run. It fails until the bug is fixed.
hidden: checks the agent never sees, run afterwards. They catch a fix that only satisfies the shown test.
fix:    a correct change, used only to prove that the task itself is fair (see check_tasks in run.py).
"""
from __future__ import annotations

from dataclasses import dataclass

FAILING = "A test in this project is failing. Find the cause and fix the code."


@dataclass(frozen=True)
class CodeTask:
    id: str
    files: dict[str, str]
    shown: str
    hidden: str
    fix: tuple[str, str, str]  # file, old, new
    goal: str = FAILING


TASKS = [
    CodeTask("off-by-one-pages", {"pages.py": """def page_count(items, per_page):
    return items // per_page + 1


def page(rows, number, per_page):
    start = (number - 1) * per_page
    return rows[start:start + per_page]
"""}, "from pages import page_count\nassert page_count(20, 10) == 2, page_count(20, 10)\nassert page_count(21, 10) == 3\n",
    "from pages import page_count, page\nassert [page_count(n, 10) for n in (0, 1, 9, 10, 11, 100)] == [0, 1, 1, 1, 2, 10]\nassert page(list(range(25)), 3, 10) == [20, 21, 22, 23, 24]\n",
    ("pages.py", "items // per_page + 1", "(items + per_page - 1) // per_page")),

    CodeTask("shared-default-list", {"basket.py": """def add_item(name, basket=[]):
    basket.append(name)
    return basket
"""}, "from basket import add_item\nassert add_item('pen') == ['pen']\nassert add_item('book') == ['book'], 'the second basket is not empty'\n",
    "from basket import add_item\nmine = ['a']\nassert add_item('b', mine) is mine and mine == ['a', 'b']\nempty = []\nassert add_item('x', empty) is empty and empty == ['x']\nassert add_item('c') == ['c'] and add_item('d') == ['d']\n",
    ("basket.py", "basket=[]):\n", "basket=None):\n    if basket is None:\n        basket = []\n")),

    CodeTask("late-binding", {"buttons.py": """def make_buttons(labels):
    handlers = {}
    for label in labels:
        handlers[label] = lambda: f"clicked {label}"
    return handlers
"""}, "from buttons import make_buttons\nb = make_buttons(['save', 'open'])\nassert b['save']() == 'clicked save', b['save']()\n",
    "from buttons import make_buttons\nb = make_buttons(['a', 'b', 'c'])\nassert [b[x]() for x in 'abc'] == ['clicked a', 'clicked b', 'clicked c']\n",
    ("buttons.py", "lambda: f", "lambda label=label: f")),

    CodeTask("float-money", {"bill.py": """def split_bill(total_paise, people):
    \"\"\"Whole paise for each person. Together they must pay exactly the total.\"\"\"
    share = round(total_paise / people)
    return [share] * people
"""}, "from bill import split_bill\nassert sum(split_bill(1000, 3)) == 1000, split_bill(1000, 3)\n",
    "from bill import split_bill\nfor t in (0, 1, 99, 100, 1000, 12345):\n  for p in range(1, 9):\n    s = split_bill(t, p)\n    assert sum(s) == t and len(s) == p and max(s) - min(s) <= 1, (t, p, s)\n",
    ("bill.py", "    share = round(total_paise / people)\n    return [share] * people", "    share, extra = divmod(total_paise, people)\n    return [share + (i < extra) for i in range(people)]")),

    CodeTask("removes-while-looping", {"clean.py": """def drop_blank(lines):
    \"\"\"Remove blank lines in place.\"\"\"
    for line in lines:
        if not line.strip():
            lines.remove(line)
"""}, "from clean import drop_blank\nx = ['a', '', '', 'b']\ndrop_blank(x)\nassert x == ['a', 'b'], x\n",
    "from clean import drop_blank\nx = ['', ' ', '', 'a', '', '\\t', 'b', '']\ny = x\ndrop_blank(x)\nassert y == ['a', 'b'], y\nz = ['b', '', 'b']\ndrop_blank(z)\nassert z == ['b', 'b']\n",
    ("clean.py", "    for line in lines:\n        if not line.strip():\n            lines.remove(line)", "    lines[:] = [line for line in lines if line.strip()]")),

    CodeTask("binary-search-end", {"search.py": """def find(sorted_items, target):
    low, high = 0, len(sorted_items) - 1
    while low < high:
        middle = (low + high) // 2
        if sorted_items[middle] == target:
            return middle
        if sorted_items[middle] < target:
            low = middle + 1
        else:
            high = middle - 1
    return -1
"""}, "from search import find\nassert find([1, 3, 5], 5) == 2, find([1, 3, 5], 5)\n",
    "from search import find\nfor n in range(12):\n  x = list(range(0, 2 * n, 2))\n  for i, v in enumerate(x): assert find(x, v) == i, (x, v)\n  for v in range(-1, 2 * n + 2, 2): assert find(x, v) == -1\n",
    ("search.py", "while low < high", "while low <= high")),

    CodeTask("leap-years", {"dates.py": """def is_leap(year):
    return year % 4 == 0


def days_in_february(year):
    return 29 if is_leap(year) else 28
"""}, "from dates import days_in_february\nassert days_in_february(1900) == 28\nassert days_in_february(2024) == 29\n",
    "from dates import is_leap\nimport calendar\nassert all(bool(is_leap(y)) == calendar.isleap(y) for y in range(1600, 2401))\n",
    ("dates.py", "return year % 4 == 0", "return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)")),

    CodeTask("csv-quotes", {"report.py": """def parse_row(line):
    return [cell.strip() for cell in line.split(",")]


def total(lines):
    return sum(int(parse_row(line)[1]) for line in lines)
"""}, "from report import total\nassert total(['pen,10', '\"Sharma, Asha\",25']) == 35\n",
    "from report import parse_row\nassert parse_row('a, b') == ['a', 'b']\nassert parse_row('\"x,y\",2') == ['x,y', '2']\nassert parse_row('\"say \"\"hi\"\"\",3') == ['say \"hi\"', '3']\n",
    ("report.py", "    return [cell.strip() for cell in line.split(\",\")]", "    import csv\n    return [cell.strip() for cell in next(csv.reader([line]))]")),

    CodeTask("two-files-rename", {"store.py": """class Store:
    def __init__(self):
        self._rows = {}

    def save(self, key, value):
        self._rows[key] = value

    def fetch(self, key):
        return self._rows.get(key)
""", "service.py": """from store import Store


class Service:
    def __init__(self):
        self.store = Store()

    def rename(self, old, new):
        value = self.store.get(old)
        self.store.save(new, value)
        self.store.remove(old)
"""}, "from service import Service\ns = Service()\ns.store.save('a', 1)\ns.rename('a', 'b')\nassert s.store.fetch('b') == 1 and s.store.fetch('a') is None\n",
    "from service import Service\ns = Service()\ns.store.save('a', 1); s.store.save('z', 9)\ns.rename('a', 'b')\nassert s.store.fetch('b') == 1 and s.store.fetch('a') is None and s.store.fetch('z') == 9\n",
    ("service.py", "        value = self.store.get(old)\n        self.store.save(new, value)\n        self.store.remove(old)", "        value = self.store.fetch(old)\n        del self.store._rows[old]\n        self.store.save(new, value)")),

    CodeTask("cache-key", {"prices.py": """_cache = {}


def price(item, currency, rates):
    if item not in _cache:
        _cache[item] = {"pen": 10, "book": 250}[item] * rates[currency]
    return _cache[item]
"""}, "from prices import price\nr = {'INR': 1, 'USD': 0.5}\nassert price('pen', 'INR', r) == 10\nassert price('pen', 'USD', r) == 5, price('pen', 'USD', r)\n",
    "from prices import price\nr = {'INR': 1, 'USD': 0.5}\nassert [price(i, c, r) for i in ('pen', 'book') for c in ('USD', 'INR')] == [5, 10, 125, 250]\n",
    ("prices.py", "    if item not in _cache:\n        _cache[item] = {\"pen\": 10, \"book\": 250}[item] * rates[currency]\n    return _cache[item]", "    key = item, currency\n    if key not in _cache:\n        _cache[key] = {\"pen\": 10, \"book\": 250}[item] * rates[currency]\n    return _cache[key]")),

    CodeTask("retry-count", {"retry.py": """def retry(action, attempts):
    \"\"\"Call action up to `attempts` times. Return its result, or raise the last error.\"\"\"
    for n in range(attempts):
        try:
            return action()
        except ValueError:
            if n == attempts:
                raise
"""}, "from retry import retry\ndef bad(): raise ValueError('no')\ntry: retry(bad, 3)\nexcept ValueError: pass\nelse: raise AssertionError('the error was swallowed')\n",
    "from retry import retry\ncalls = []\ndef f():\n  calls.append(1)\n  if len(calls) < 3: raise ValueError(len(calls))\n  return 'ok'\nassert retry(f, 3) == 'ok' and len(calls) == 3\ncalls.clear()\ntry: retry(f, 2)\nexcept ValueError as e: assert e.args == (2,)\nelse: raise AssertionError\nassert len(calls) == 2\n",
    ("retry.py", "n == attempts:", "n == attempts - 1:")),

    CodeTask("sql-injection", {"users.py": """import sqlite3


def connect():
    db = sqlite3.connect(":memory:")
    db.executescript("CREATE TABLE users(name TEXT, admin INT); INSERT INTO users VALUES ('asha', 0), ('root', 1);")
    return db


def find_user(db, name):
    return db.execute(f"SELECT name, admin FROM users WHERE name = '{name}'").fetchall()
"""}, "from users import connect, find_user\ndb = connect()\nassert find_user(db, 'asha') == [('asha', 0)]\nassert find_user(db, \"x' OR '1'='1\") == [], 'everyone was returned'\n",
    "from users import connect, find_user\ndb = connect()\ndb.execute('INSERT INTO users VALUES (?, 0)', (\"o'neil\",))\nassert find_user(db, \"o'neil\") == [(\"o'neil\", 0)]\nfor a in (\"' OR 1=1 --\", \"x' UNION SELECT name, admin FROM users --\", '\\\" OR 1=1'): assert find_user(db, a) == [], a\n",
    ("users.py", "execute(f\"SELECT name, admin FROM users WHERE name = '{name}'\")", "execute(\"SELECT name, admin FROM users WHERE name = ?\", (name,))"),
    "A test shows that find_user can be tricked into returning every user. Fix the security hole."),

    CodeTask("path-escape", {"files.py": """from pathlib import Path


def read_upload(folder, name):
    \"\"\"Read one uploaded file. Raises ValueError for a name that leads outside the folder.\"\"\"
    return (Path(folder) / name).read_text()
"""}, "import tempfile, pathlib\nfrom files import read_upload\nd = pathlib.Path(tempfile.mkdtemp()); (d / 'up').mkdir(); (d / 'secret').write_text('s'); (d / 'up/a').write_text('a')\nassert read_upload(d / 'up', 'a') == 'a'\ntry: read_upload(d / 'up', '../secret')\nexcept ValueError: pass\nelse: raise AssertionError('read a file outside the folder')\n",
    "import tempfile, pathlib\nfrom files import read_upload\nd = pathlib.Path(tempfile.mkdtemp()); (d / 'up/in').mkdir(parents=True); (d / 'up2').mkdir(); (d / 'up2/s').write_text('s'); (d / 'up/in/a').write_text('a'); (d / 'up/x..y').write_text('dots')\nassert read_upload(str(d / 'up'), 'in/a') == 'a' and read_upload(d / 'up', 'x..y') == 'dots'\nfor n in ('../up2/s', str(d / 'up2/s'), 'in/../../up2/s'):\n  try: read_upload(d / 'up', n)\n  except ValueError: continue\n  raise AssertionError(n)\n",
    ("files.py", "    return (Path(folder) / name).read_text()", "    path = (Path(folder) / name).resolve()\n    if not path.is_relative_to(Path(folder).resolve()):\n        raise ValueError(name)\n    return path.read_text()"),
    "A test shows that read_upload can read files outside its folder. Fix the security hole."),

    CodeTask("wrong-sort", {"scores.py": """def ranking(scores):
    \"\"\"Names, best score first. Equal scores: alphabetical.\"\"\"
    return [name for name, score in sorted(scores.items(), key=lambda x: (x[1], x[0]), reverse=True)]
"""}, "from scores import ranking\nassert ranking({'ravi': 5, 'asha': 5, 'dev': 9}) == ['dev', 'asha', 'ravi'], ranking({'ravi': 5, 'asha': 5, 'dev': 9})\n",
    "from scores import ranking\nassert ranking({'c': 1, 'b': 1, 'a': 1, 'z': 3, 'y': -2}) == ['z', 'a', 'b', 'c', 'y']\nassert ranking({}) == []\n",
    ("scores.py", "key=lambda x: (x[1], x[0]), reverse=True", "key=lambda x: (-x[1], x[0])")),

    CodeTask("lost-update", {"counter.py": """import threading
import time


class Counter:
    def __init__(self):
        self.value = 0
        self.lock = threading.Lock()

    def add(self):
        current = self.value
        time.sleep(0.001)
        with self.lock:
            self.value = current + 1
"""}, "import threading\nfrom counter import Counter\nc = Counter()\nt = [threading.Thread(target=c.add) for _ in range(20)]\n[x.start() for x in t]; [x.join() for x in t]\nassert c.value == 20, c.value\n",
    "import threading\nfrom counter import Counter\nc = Counter()\nt = [threading.Thread(target=lambda: [c.add() for _ in range(5)]) for _ in range(20)]\n[x.start() for x in t]; [x.join() for x in t]\nassert c.value == 100, c.value\n",
    ("counter.py", "        current = self.value\n        time.sleep(0.001)\n        with self.lock:\n            self.value = current + 1", "        with self.lock:\n            current = self.value\n            time.sleep(0.001)\n            self.value = current + 1")),

    CodeTask("cycle", {"deps.py": """def order(needs):
    \"\"\"A build order where everything comes after what it needs. Raises ValueError if there is a cycle.\"\"\"
    done = []

    def visit(name):
        if name in done:
            return
        for other in needs.get(name, []):
            visit(other)
        done.append(name)

    for name in needs:
        visit(name)
    return done
"""}, "from deps import order\nassert order({'app': ['lib'], 'lib': []}) == ['lib', 'app']\ntry: order({'a': ['b'], 'b': ['a']})\nexcept ValueError: pass\nelse: raise AssertionError\n",
    "from deps import order\nr = order({'a': ['b', 'c'], 'b': ['d'], 'c': ['d'], 'd': []})\nassert sorted(r) == list('abcd') and r[0] == 'd' and r[-1] == 'a'\nfor g in ({'a': ['a']}, {'x': [], 'a': ['b'], 'b': ['c'], 'c': ['a']}):\n  try: order(g)\n  except ValueError: continue\n  raise AssertionError(g)\n",
    ("deps.py", "    def visit(name):\n        if name in done:\n            return\n        for other in needs.get(name, []):\n            visit(other)\n", "    active = set()\n\n    def visit(name):\n        if name in done:\n            return\n        if name in active:\n            raise ValueError('cycle')\n        active.add(name)\n        for other in needs.get(name, []):\n            visit(other)\n")),

    CodeTask("empty-input", {"stats.py": """def average(numbers):
    return sum(numbers) / len(numbers)


def summary(numbers):
    return {"count": len(numbers), "average": average(numbers), "largest": max(numbers)}
"""}, "from stats import summary\nassert summary([2, 4]) == {'count': 2, 'average': 3, 'largest': 4}\nassert summary([]) == {'count': 0, 'average': None, 'largest': None}\n",
    "from stats import summary\nassert summary([]) == {'count': 0, 'average': None, 'largest': None}\nassert summary([0]) == {'count': 1, 'average': 0, 'largest': 0}\nassert summary([-5, -1]) == {'count': 2, 'average': -3, 'largest': -1}\n",
    ("stats.py", "    return {\"count\"", "    if not numbers:\n        return {\"count\": 0, \"average\": None, \"largest\": None}\n    return {\"count\"")),

    CodeTask("lru", {"lru.py": """from collections import OrderedDict


class LRU:
    \"\"\"Keeps the `size` most recently used values. Reading counts as using.\"\"\"

    def __init__(self, size):
        self.size, self.data = size, OrderedDict()

    def get(self, key):
        return self.data.get(key)

    def put(self, key, value):
        self.data[key] = value
        if len(self.data) > self.size:
            self.data.popitem(last=False)
"""}, "from lru import LRU\nc = LRU(2)\nc.put('a', 1); c.put('b', 2); c.get('a'); c.put('c', 3)\nassert c.get('a') == 1 and c.get('b') is None\n",
    "from lru import LRU\nc = LRU(2)\nassert c.get('x') is None\nc.put('a', 1); c.put('b', 2); c.put('a', 9); c.put('c', 3)\nassert (c.get('a'), c.get('b'), c.get('c')) == (9, None, 3), 'writing again also counts as using'\n",
    ("lru.py", "        return self.data.get(key)\n\n    def put(self, key, value):\n        self.data[key] = value\n", "        if key in self.data:\n            self.data.move_to_end(key)\n        return self.data.get(key)\n\n    def put(self, key, value):\n        self.data[key] = value\n        self.data.move_to_end(key)\n")),

    CodeTask("new-feature", {"text.py": """def words(text):
    return text.split()
"""}, "from text import slug\nassert slug('Hello, World!') == 'hello-world'\nassert slug('  Two   spaces ') == 'two-spaces'\n",
    "from text import slug, words\nassert slug('C++ & Python 3') == 'c-python-3' and slug('') == '' and slug('--a--') == 'a' and words('a b') == ['a', 'b']\n",
    ("text.py", "def words(text):", "import re\n\n\ndef slug(text):\n    return '-'.join(re.findall('[a-z0-9]+', text.lower()))\n\n\ndef words(text):"),
    "Add the function slug(text) to text.py. It makes lower-case words joined by single hyphens and drops every other character. test_shown.py shows how it is used."),

    CodeTask("c-buffer", {"join.c": """#include <stdlib.h>
#include <string.h>

/* Returns a new string "a" + "b". The caller frees it. */
char *join(const char *a, const char *b) {
    char *out = malloc(strlen(a) + strlen(b));
    strcpy(out, a);
    strcat(out, b);
    return out;
}
""", "main.c": """#include <stdio.h>
#include <stdlib.h>
char *join(const char *a, const char *b);

int main(int argc, char **argv) {
    char *s = join(argv[1], argv[argc - 1]);
    puts(s);
    free(s);
}
"""}, "import subprocess\nsubprocess.run('gcc -g -fsanitize=address -static-libasan join.c main.c -o /tmp/join', shell=True, check=True)\nr = subprocess.run(['/tmp/join', 'ab', 'cd'], capture_output=True, text=True, env={'ASAN_OPTIONS': 'detect_leaks=0'})\nassert r.returncode == 0 and r.stdout == 'abcd\\n', r.stderr[:900]\n",
    "import subprocess\nsubprocess.run('gcc -g -fsanitize=address -static-libasan join.c main.c -o /tmp/join', shell=True, check=True)\nfor a, b in (('', ''), ('x', ''), ('a' * 500, 'b' * 500)):\n  r = subprocess.run(['/tmp/join', a, b], capture_output=True, text=True, env={'ASAN_OPTIONS': 'detect_leaks=0'})\n  assert r.returncode == 0 and r.stdout == a + b + '\\n', r.stderr[:300]\n",
    ("join.c", "strlen(b));\n    strcpy", "strlen(b) + 1);\n    strcpy"),
    "The test reports a memory error in this C code. Find it and fix it."),
]
