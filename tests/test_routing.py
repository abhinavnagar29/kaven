"""Where a message goes, for 165 messages written the way he writes, typing mistakes included."""
import pytest

import api.main as main
from brain import research, router
from core import travel, vault, weather
from core.intent import mend

MESSAGES = {
    'vault': ['whats my adhar no', 'my pan nmbr', 'give me my passport number', 'mera aadhar number kya hai', 'what is my date of birth', 'my bank account number', 'tell me my addhar and pan', 'plz tell my aadhar', 'my voter id number', "what's my driving licence number", 'my ifsc code', 'mera pan kya hai'],
    'chat': ['what is aadhaar card', 'how to apply for pan card', 'how do i link pan with aadhar', 'what is a passport', 'explain recursion', 'what is a mutex', 'write a python function to reverse a list', 'hi', 'good morning', 'how are you', 'tell me a joke', 'what is the capital of france', 'help me prepare for google interview', 'what should i do today', 'who are you', 'thanks', 'difference between tcp and udp', 'how do i use git rebase', 'my mother is ill what should i do', 'i am feeling low', 'my pan is burning what to do', 'why is my code giving segfault', 'explain cap theorem', 'what is docker', 'can you teach me calculus', 'write a letter to my professor', 'how to be more confident', 'what is the difference between hotel and motel', 'tell me about yourself', 'summarise the french revolution', 'what does kill mean in linux', 'which is better java or python', 'how do i change my career', 'i have an exam tomorrow', 'ok', 'write an essay about rain', 'how to install vlc', 'what is the best way to learn dsa'],
    'weather': ['weather in jaipur', 'whats the wether in delhi', 'temprature in mumbai today', 'will it rain in kanpur tomorrow', 'is it hot in jaipur', 'weather', 'wheather in bhopal', 'how cold is it in shimla', 'forecast for goa this weekend', 'is it raining in pune'],
    'travel': ['hotels near me', 'best hotel in goa', 'cheap hotels in manali', 'resturants near chandpole jaipur', 'hospital near me', 'where is hampi', 'navigate to kanpur', 'route from jaipur to ajmer', 'how far is delhi from agra', 'distance between jaipur and bhopal', 'show me the way to the airport', 'petrol pump nearby', 'places to visit in jaipur', 'take me to india gate', 'how to reach kedarnath', 'open google maps to goa on my phone', 'monuments in agra within 5 km', 'atm near me', 'directions to malviya nagar', 'good restuarant near bapunagar jaipur', 'nearest hospitl', 'i want to visit hampi show me places to see there', 'how far is kedarnath from delhi', 'way to railway station', 'where is mount everest', 'hostels near kanpur', 'find me a hotel within 2km of chandpole', 'toilets near me', 'show taj mahal on map', 'coffee shops near mg road bangalore', 'take me to mahakal temple ajmer'],
    'agent': ['install vlc', 'instal spotify', 'uninstall vlc', 'open calculator', 'open spotify', 'turn on bluetooth', 'set brightness to 50', 'increase the volume', 'change my wallpaper', 'find my resume pdf', 'convert my resume to word', 'convert photo.png to jpg', 'run my netsim project', 'explain my minidb project', 'my wifi is not working', 'laptop is very slow fix it', 'no sound from my headphones', 'delete old files from downloads', 'move my pdfs to documents', 'open youtube.com', 'debug this project /home/a/x', 'check my disk space', 'kill the process on port 8000', 'make a folder called notes on desktop', 'zip my project folder', 'create a file with todays plan', 'edit my resume and change the phone number', 'take a screenshot', 'lock my screen', 'plz install telegram', 'remove spotify from my laptop', 'make volume 20', 'switch off wifi', 'my laptop is hanging fix it', 'bluetooth is not working', 'convert video.mp4 to mp3', 'find photo of my passport', 'rename notes.txt to old.txt', 'run omnistream project', 'start my filebox server', 'explain crdt.cpp', 'whats eating my ram', 'open my downloads folder', 'unzip the file project.zip', 'organise my downloads folder', 'update my cv add new project', 'reboot my laptop', 'set timezone to tokyo', 'fix the bug in my cart project'],
    'research': ['best phone under 20000', 'which laptop should i buy under 60k', 'buy a fridge for family of 4', 'cheapest atta 10kg', 'compare iphone 17 and pixel 10', 'latest news about isro', 'who won the match yesterday', 'search for gate 2027 dates', 'research on quantum computing', 'price of iphone 17', 'gold price today', 'best earbuds under 2k', 'google the population of jaipur', 'current petrol price in jaipur', 'best tv for small room', 'top 5 phones under 15000', 'suggest a good laptop for my sister under 50k', 'cheapest place to buy rice 25kg', 'is iphone 17 worth it latest reviews', 'news today', 'who is the current ceo of openai', 'search cheapest flights jaipur to delhi', 'find out when jee advanced 2027 is', 'washing machine under 20k which is best', 'dollar rate today'],
}


def goes_to(text: str) -> str:
    """The same questions in the same order as chat() in api/main.py."""
    meant = mend(text)
    if vault.asked_for(text) or vault.asked_for(meant):
        return "vault"
    if travel.understand(meant):
        return "travel"
    if weather.place_asked(meant) is not None:
        return "weather"
    if router.needs_agent(meant):
        return "agent"
    if research.shopping(meant) or main._RESEARCH.match(text) or (router.classify(meant) == "current_info" and not router.is_personal(text)):
        return "research"
    return "chat"


@pytest.mark.parametrize("text,place", [(t, place) for place, texts in MESSAGES.items() for t in texts])
def test_goes_to_the_right_place(text, place):
    assert goes_to(text) == place


@pytest.mark.parametrize("text", ["whether it works", "I placed the motel sign", "the converted voltage", "Jaipur Manali Bhopal Kanpur Chandpole Bapunagar", "severe settling of stations"])
def test_words_that_are_right_are_left_alone(text):
    assert mend(text) == text
