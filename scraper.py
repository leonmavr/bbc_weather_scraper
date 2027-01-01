#!/usr/bin/env python3

from hourly import fmt_day_hourly
from closest_city import find_closest_city 

from bs4 import BeautifulSoup
import wcwidth

from collections import namedtuple
import sys
import time
from difflib import get_close_matches
import re
import os
from datetime import datetime, timedelta
import requests
from typing import List
import tempfile

# select which weather card is highlighted
icard=0
# whether to print the daily or hourly report
print_hourly = False
city_id = ''
running = True
city_name = ''

def get_weather_emoji(description: str) -> str:
    description = description.lower()
    if re.search(r'\bsun\w*\b', description) and re.search(r'\bcloud\w*\b', description):
        return "🌤"
    elif re.search(r'\bcloud\w*\b', description) and re.search(r'\brain\w*\b', description):
        return "⛆"
    elif re.search(r'\bthunder\b|\blightning\b', description) and re.search(r'\brain\b|\bstorm\b', description):
        return "⛈"
    elif re.search(r'\bthunder\b|\blightning\b', description):
        return "🌩"
    elif re.search(r'\bsnow\b', description):
        return "❄"
    elif re.search(r'\bmist\b|\bfog\b', description):
        return "🌫"
    elif re.search(r'\bcloud\w*\b', description):
        return '☁'
    elif re.search(r'\brain\b', description) or re.search(r'\bdrizzle\b', description):
        return '⛆'
    elif re.search(r'\bsleet\b', description):
        return '❅'
    elif re.search(r'\bsun\w*\b|\bclear\b', description):
        return '☀'
    return "?"

def id2city(city_id: str) -> str:
    with open('city_ids.dat') as f:
        lines = f.readlines()
        for l in lines:
            if l.split(':')[1].strip() == str(city_id):
                city_name = l.split(':')[0].strip()
                return city_name
    return 'N/A'
    

def format_weather_cards(weather_data, card_width=30, cards_per_row=4):
    """
    Print weather data as cards with box-drawing characters.
    ChatGPT wrote some of this function so fingers crossed everything works!
    """
    def pad_string(s, target_width):
        """Pad the string to the target display width."""
        current_width = sum(wcwidth.wcwidth(c) for c in s)
        padding_needed = target_width - current_width
        return s + " " * max(0, padding_needed)

    def truncate_and_pad(s, target_width):
        """Truncate the string and pad to the target display width."""
        def string_display_width(s):
            """Calculate the display width of a string, accounting for emojis and Unicode."""
            return sum(wcwidth.wcwidth(c) for c in s)
        current_width = 0
        result = []
        for c in s:
            char_width = wcwidth.wcwidth(c)
            if current_width + char_width > target_width:
                break
            result.append(c)
            current_width += char_width
        truncated = "".join(result)
        return pad_string(truncated, target_width)

    def create_card(weather, icard_current):
        """Generate a single card as a string."""
        description = weather.descr
        temp_range = f"{weather.temp_low} to {weather.temp_high} °C".center(card_width - 2)
        if icard_current != icard: # not highlighted
            card = (
                f"┌{'─' * (card_width - 2)}┐\n"  # Top border
                f"│{weather.date.center(card_width - 2)}│\n"  # Date
                f"│{description[:card_width-4].center(card_width - 2)}│\n"  # Description
                f"│{description[card_width-4:].center(card_width - 2)}│\n"  # Description
                f"│{temp_range}│\n"  # Temp range
                f"└{'─' * (card_width - 2)}┘"  # Bottom border
            )
        else:
            card = (
                f"▛{'▀' * (card_width - 2)}▜\n"  # Top border
                f"▌{weather.date.center(card_width - 2)}▐\n"  # Date
                f"▌{description[:card_width-4].center(card_width - 2)}▐\n"  # Description
                f"▌{description[card_width-4:].center(card_width - 2)}▐\n"  # Description
                f"▌{temp_range}▐\n"  # Temp range
                f"▙{'▄' * (card_width - 2)}▟"  # Bottom border
            )
        return card

    rows = []
    for i in range(0, len(weather_data), cards_per_row):
        row = weather_data[i:i + cards_per_row]
        rows.append(row)

    lines = [f" {city_name}", f"└{'─' * len(city_name)}┘"]
    for irow, row in enumerate(rows):
        card_lines = [create_card(weather, irow*cards_per_row + icol).splitlines() for icol ,weather in enumerate(row)]
        for line_idx in range(len(card_lines[0])):
            lines.append(" ".join(card[line_idx] for card in card_lines))
        lines.append("")
    lines.append(format_keys())
    return "\n".join(lines)

def format_keys():
    top_left = "┌"
    top_right = "┐"
    bottom_left = "└"
    bottom_right = "┘"
    horizontal = "─"
    vertical = "│"
    # avoids directly using escape sequences for Windows compatibility
    key_layout = (
        f"{top_left}{horizontal * 3}{top_right}{top_left}{horizontal * 3}{top_right}\n"
        f"{vertical} q {vertical}{vertical} w {vertical}\n"
        f"{bottom_left}{horizontal * 3}{bottom_right}{bottom_left}{horizontal * 3}{bottom_right}\n"
        f"{top_left}{horizontal * 3}{top_right}{top_left}{horizontal * 3}{top_right}{top_left}{horizontal * 3}{top_right}{top_left}{horizontal * 9}{top_right}\n"
        f"{vertical} a {vertical}{vertical} s {vertical}{vertical} d {vertical}{vertical} f/x: go {vertical}\n"
        f"{bottom_left}{horizontal * 3}{bottom_right}{bottom_left}{horizontal * 3}{bottom_right}{bottom_left}{horizontal * 3}{bottom_right}{bottom_left}{horizontal * 9}{bottom_right}"
    )
    return key_layout

def is_file_outdated(file_path, max_age_hours=2) -> bool:
    if os.path.exists(file_path):
        file_age = time.time() - os.path.getmtime(file_path)
        return file_age > max_age_hours * 3600
    return True

def scrape(url, use_emojis=True, verbose=False) -> List:
    ### Make a GET request and capture response, or use a cached file
    # Encapsulate the data in each day
    Weather = namedtuple('Weather', ['descr', 'date', 'temp_low', 'temp_high'])
    # Fetch or read HTML content
    location_id = url.split("/")[-1]  # Extract last part of the URL
    html_file = f"{location_id}.html"
    output_file = f"{os.path.join(tempfile.gettempdir(), html_file)}"
    if is_file_outdated(output_file):
        response = requests.get(url)
        if response.status_code == 200:
            with open(output_file, "w", encoding="utf-8") as file:
                file.write(response.text)
            if verbose:
                print(f"HTML content saved to {output_file}")
    elif verbose:
        print(f"Using cached file: {output_file}")
    with open(output_file, "r", encoding="utf-8") as file:
        html_content = file.read()

    ### Parse the relevant tags for the next 2 weeks
    soup = BeautifulSoup(html_content, 'html.parser')
    daily_data = []
    ndays = 14 # that's how much BBC typically forecasts for
    # TODO: at night it should be (1, ndays) or we have a missing high temp
    for day in range(0, ndays):
        day_id = f"daylink-{day}"
        extract_numbers = lambda x: [int(xx) for xx in re.findall(r'\d+', x)]
        try:
            date = datetime.now() + timedelta(days=day)
            descr, temp_low, temp_high = 'N/A', 'N/A', 'N/A'
            # Everything is under the <a> with `day_id`
            a_tag = soup.find('a', id=day_id)
            if not a_tag:
                continue
            # There will be one short weather description
            weather_descriptions = a_tag.find('div', class_="wr-day__details__weather-type-description")
            if weather_descriptions:
                descr = weather_descriptions.text.strip()
            # Extract the temperatures - there will always be two spans (low and high)
            temperature_spans = a_tag.find_all('span', class_="wr-value--temperature--c")
            if temperature_spans:
                temp_high = extract_numbers(temperature_spans[0].text.strip())[0]
                temp_low = extract_numbers(temperature_spans[1].text.strip())[0]
                if temp_high < temp_low:
                    temp_low, temp_high = temp_high, temp_low
        except Exception as e:
            if verbose:
                print(f"Error processing '{day_id}': {e}")
            descr, temp_low, temp_high = 'N/A', 'N/A', 'N/A'
            descr = a_tag.find('div', class_='wr-day__details__weather-type-description').text.strip()
            # When it's late in the evening the <a> with id=dailink-0 is skipped
            temps = a_tag.find_all('span', class_='wr-value--temperature--c')
            if not temps:
                continue
            elif len(temps) == 1:
                temp_low = extract_numbers(temps[0].text.strip())[0]
            elif len(temps) == 2:
                temp_low = extract_numbers(temps[0].text.strip())[0]
                temp_high = extract_numbers(temps[1].text.strip())[1]
        if use_emojis:
            descr = f"{get_weather_emoji(descr)} {descr}"
        daily_data.append(Weather(descr, f"{date.strftime('%a, %d %b %Y')}", temp_low, temp_high))
    return daily_data


def get_city_id(city_name, file_path='city_ids.dat') -> int:
    """
    Find the best match for a city name and return its ID from the city_id.dat file.
    
    Parameters:
    - city_name (str): The city name to search for.
    - file_path (str): The path to the file containing city names and IDs.
    
    Returns:
    - int: (city_id) if a match is found, else raise an error.
    """
    with open(file_path, 'r') as file:
        lines = file.readlines()
    
    city_data = {}
    for line in lines:
        # entries have format "City Name: ID: lat, lon" or "City Name: ID"
        parts = line.strip().split(':', 2)
        if len(parts) >= 2:
            city = parts[0].strip()
            city_id = int(parts[1].strip())  # This will handle ID even if coordinates follow
            city_data[city] = city_id
    
    city_names = list(city_data.keys())
    best_match = get_close_matches(city_name, city_names, n=1, cutoff=0.3)
    
    if best_match:
        matched_city = best_match[0]
        return city_data[matched_city]
    
    raise KeyError(f"ERROR: No such city '{city_name}' in file {file_path}.\n"
        "Please look up the city name on bbc.com/weather and update your .dat file.")

def read_key():
    if os.name == 'nt':
        import msvcrt
        return msvcrt.getwch().lower()

    import termios
    import tty

    fd = sys.stdin.fileno()
    previous_settings = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        return sys.stdin.read(1).lower()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, previous_settings)


def handle_key(key):
    global icard
    global print_hourly
    global running
    if key == 'a':  # previous day
        icard = (icard - 1) % 13
    elif key == 'd':  # next day
        icard = (icard + 1) % 13
    elif key == 's':
        # TODO: cards per row instead of 4
        icard = (icard + 4) % 13 # next week
    elif key == 'w':
        # TODO: cards per row instead of 4
        icard = (icard - 4) % 13 # previous week
    elif key == 'f' or key == 'x':
        print_hourly = not print_hourly
    elif key == 'q':
        running = False
    else:
        return False
    return True


def render_weather(data, clear_screen=False):
    if print_hourly:
        selected_date = (datetime.now() + timedelta(days=icard)).strftime("%d/%m/%Y")
        date_heading = f" {selected_date}\n└{'─' * len(selected_date)}┘"
        content = f"{date_heading}\n{fmt_day_hourly(city_id, days_from_now=icard)}"
    else:
        content = format_weather_cards(data)
    cursor = "\x1b[2J\x1b[H" if clear_screen else "\x1b[H"
    sys.stdout.write(f"{cursor}{content}\x1b[J")
    sys.stdout.flush()

if __name__ == '__main__':
    if len(sys.argv) == 1:
        cities = []
        with open('city_ids.dat') as f:
            for line in f.readlines():
                cities.append(line.split(':')[0])
        city_name = find_closest_city(cities)[0]
    else:
        if sys.argv[1] == '-h' or sys.argv[1] == '--help':
            raise ValueError("Usage: python <this_script.py> <your_city_name>")
        city_name = "".join(sys.argv[1:])
    city_id = get_city_id(city_name)
    city_name = id2city(city_id)
    data = scrape(f"https://www.bbc.com/weather/{city_id}")
    render_weather(data, clear_screen=True)
    while running:
        key = read_key()
        previous_view = print_hourly
        if handle_key(key) and running:
            render_weather(data, clear_screen=(previous_view != print_hourly))
