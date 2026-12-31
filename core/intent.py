"""Mend typing mistakes in the words that decide what a message is about (ADR 044).

"resturants near chandpole", "instal spotify", "whats the wether": the meaning is clear, but rules look for
exact words. Only words close to one of the words below are changed, and only for deciding where a message
goes and what kind of thing it asks for. The model and the searches still get his own words.
"""
from __future__ import annotations

import re
from functools import lru_cache

from core.search import distance, pieces

KNOWN = """weather temperature forecast raining humidity hotel hotels restaurant restaurants hospital hospitals monument monuments temple museum
nearby navigate navigation directions direction distance location satellite pharmacy petrol airport station tourist attractions places
install uninstall download convert brightness volume bluetooth wallpaper settings notifications headphones speaker microphone laptop computer
project server process application calculator terminal screenshot resume document documents folder picture photo video explain running
research compare cheapest smartphone smartphones laptops television refrigerator washing machine earbuds headphone charger grocery groceries
aadhaar passport licence number account birth navigate working connect internet keyboard printer battery wireless""".split()
# ordinary words that are one letter away from a known one, and are meant as they are
FINE = set("""whether leather feather place placed plays played installed installing motel hostel hostels hosted hotfix vote voltage volumes folders
converter converted converts settling setting stating stations server served servers severe service services person personal compared company complete
documented resumes resumed explained explains projects projected location locations vocation researcher researched numbers numbered computers working
walking talking contact connected correct distances instance directed director monumental temperate museums videos pictures process processes processor
progress accounts amount discount count counting terminate terminals running raining training draining gaining printed printers batter flattery""".split())


@lru_cache(maxsize=4096)
def _closest(word: str) -> str:
    if len(word) < 6 or word in KNOWN or word in FINE or not word.isalpha():
        return word
    limit, mine = 1 if len(word) < 8 else 2, pieces(word)
    best = min(((distance(word, k, limit), -len(mine & pieces(k)), k) for k in KNOWN if k[0] == word[0]), default=(9, 0, word))
    return best[2] if best[0] <= limit else word


def mend(text: str) -> str:
    return re.sub(r"[A-Za-z]{6,}", lambda m: m[0] if (fixed := _closest(m[0].lower())) == m[0].lower() else fixed, text)
