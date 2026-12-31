"""How to do each kind of job properly (ADR 042): the first way, how to check it worked, and the second way.

A small model knows the steps of a job if it is told them, and skips them if it is not. So the right page is
looked up from the job's own words and put in front of it. When a step fails, the ladder below decides what
comes next. That is code, so it happens every time, not when the model remembers to.
"""
from __future__ import annotations

from functools import lru_cache

from core.search import Index

# what he may say | first way | how to check | second way
BOOK = """
install an app, set up software, get a program, install a package or library | install_app with its name | open_app starts it, or run_command: command -v NAME | how_to "install a program"; web_search "install NAME on ubuntu 24.04"; a pip or npm package belongs inside its project: project_command
run a project, start the app or server, set up a repo, readme | find_file "NAME project folder", inspect_project, run_project with empty content | the result says it is running and at which address; browse_open that address | read the error, fix one cause with project_command, then run_project again; give your own commands from the README
fix an error, debug a program, code crash, segfault, compile error, test fails, exception, bug, fix it, stack trace, does not work, failing | how_to with the exact error words; look before you change: read_any the file or log it names | do again exactly what failed before; it is fixed only if that now works | web_search the exact error line in quotes; ask_expert with the error, what you tried and what happened
fix this computer, wifi, sound, slow laptop, bluetooth, screen | how_to with the problem; run its checks in order and read each result | the thing itself works again, not only the command | device_check system and internet; web_search the problem with the system's name; ask_expert
change a setting, volume, brightness, dark mode, wallpaper, timezone, turn on, turn off | change_setting | its result says how it is now | how_to, then one run_command
find a file, open a file, where is my document, pdf, photo, resume | find_file with words from its name and its type | the name and date fit what he meant; if several fit, name them | find_file with fewer or other words; find_file for its folder, then read_any the folder
convert a file, change format, to pdf, to word, extract text, mp3 | find_file, then convert_file | the result names the new file and its size is not 0 | convert in two steps (for example docx to pdf, pdf to png); how_to "convert"
edit a document, update my resume, change text in a file | find_file, read_any, edit_file with the exact old text | read_any again and see the new text | copy a smaller, exact piece of the old text; convert to docx or txt and edit that
organise files, clean a folder, move, rename, sort downloads | read_any the folder first; then move_file one by one | read_any the folder again | make one list of what goes where and tell him before moving many files
calculate, statistics, total from a csv or excel, analyse data, chart | run_code; the workspace files are in its folder | work it out a second way in the same code and compare | read_any the data first and look at its real columns; copy_file it into the workspace folder
research a topic, find information, compare, news, latest, facts | research with the whole question | two independent sources agree | browse_open the best page and browse_read it; ask_expert for what is not about news
buy something, best phone or laptop, price, shopping | research with the thing, the budget and what matters to him | the price stands on a page, with its link | search each shop by name; tell him the price must be checked on the day
book a hotel, flight, train, ticket, cab, room, order food, reserve a table | research or places to choose; then browse_open the booking site in his own Chrome and fill the details | the booking page shows his choice, dates and the price before paying | a second site; tell him what to tap. Never pay: stop at the payment step and let him finish
plan a trip, travel, hotel, restaurant, itinerary, visit | plan_trip with everything he said; then research for fees, closed days and fares | distances and opening are plausible for one day | a larger distance; web_search for prices, tickets and closed days
where is a place, directions, distance, navigate, map | places or directions | the name and city are the ones he meant | add the city or state to the name; give the Google Maps link
explain code, understand a project, how does this work | find_file its folder, explain_code | the file:line it names exist | ask explain_code a narrower question about one file
make a file, write a report, letter, email draft, notes, summary | gather the facts first (search_memory, read_any), then write_file | read_file it and compare with what he asked | shorter and simpler; say which facts are missing
security check, is my laptop safe, virus, suspicious program, open ports | device_check firewall; how_to "which program uses a port"; how_to "running programs" | name what is normal and what is not | web_search the name of an unknown program; ask_expert
""".strip()

LADDER = {
    1: "First read what it says: the last line usually names the cause. Fix that one cause, or use a different action for the same goal.",
    2: "Twice now. Do not repeat it with small changes. Take the second way.",
    3: "Three failures: get help. Use web_search with the exact error, or ask_expert with the error and everything you tried. If neither is possible, finish and tell him plainly what fails, why, and the one thing he can do.",
}


@lru_cache
def _table() -> tuple[list[tuple[str, ...]], Index]:
    rows = [tuple(x.strip() for x in line.split(" | ")) for line in BOOK.splitlines()]
    assert all(len(r) == 4 for r in rows)
    return rows, Index(r[0] for r in rows)


def find(goal: str) -> tuple[str, ...] | None:
    rows, index = _table()
    found = index.search(goal, 1)
    return rows[found[0][0]] if found and found[0][1] >= 2.2 else None


def page(goal: str) -> str:
    row = find(goal)
    if not row:
        return ""
    return f"\n\nHow this kind of job is done:\n1. First way: {row[1]}.\n2. Check: {row[2]}.\n3. If it fails: {row[3]}."


def after_failure(goal: str, failures: int) -> str:
    text = LADDER[min(failures, 3)]
    if failures == 2 and (row := find(goal)):
        text += f" It is: {row[3]}."
    return text
