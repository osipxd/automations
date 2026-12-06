#!/usr/bin/env python3
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

AOC_URL = 'https://adventofcode.com'
TELEGRAM_BOT_TOKEN = os.environ['TELEGRAM_BOT_TOKEN']
TELEGRAM_TARGET_CHAT_ID = int(os.environ['TELEGRAM_CHAT_ID'])
TELEGRAM_GREETINGS_CHAT_ID = int(os.environ['TELEGRAM_GREETINGS_CHAT_ID'])
TELEGRAM_API_URL = f'https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}'
TELEGRAM_CHANNEL_URL = 'https://t.me/aoc_club'
# Previous post is kept between runs by the workflow cache
LAST_POST_PATH = 'aoc-last-post.json'

# Retry network errors like a reset connection
http = requests.Session()
http.mount('https://', HTTPAdapter(max_retries=Retry(total=5, backoff_factor=2)))

EMOJI_CHRISTMAS_TREE = '\U0001F384'
EMOJI_YAWNING = '\U0001F971'
EMOJI_UNLOCKED = '\U0001F513'

def utf16_length(text: str) -> int:
    # Telegram counts entity offsets and lengths in UTF-16 code units
    return len(text.encode('utf-16-le')) // 2

# 0. Get greeting and wait for Midnight EST
start = datetime.now(timezone.utc)
year, day = str(start.year), str(start.day)

# The previous post, kept between runs by the workflow cache
previous_post = None
if os.path.exists(LAST_POST_PATH):
    with open(LAST_POST_PATH) as file:
        previous_post = json.load(file)

# Get the latest message from greetings chat
updates = http.get(f'{TELEGRAM_API_URL}/getUpdates').json()['result']
print(f'Got {len(updates)} updates:', dict(Counter(next(key for key in update if key != 'update_id') for update in updates)))
for update in updates:
    kind = next(key for key in update if key != 'update_id')
    message = update[kind]  # some update kinds have no chat or date, so don't rely on them
    print(f'- {kind}: greetings chat {message.get("chat", {}).get("id") == TELEGRAM_GREETINGS_CHAT_ID}, '
          f'sender matches {message.get("from", {}).get("id") == TELEGRAM_GREETINGS_CHAT_ID}, '
          f'age {(start.timestamp() - message.get("date", start.timestamp())) / 3600:.1f}h, has text {"text" in message}')

latest_message = next(
    (message for update in reversed(updates)
     if (message := update.get('message') or update.get('edited_message'))
        and message['chat']['id'] == TELEGRAM_GREETINGS_CHAT_ID
        and message['from']['id'] == TELEGRAM_GREETINGS_CHAT_ID),
    None,
)
sent_at = latest_message and datetime.fromtimestamp(latest_message['date'], timezone.utc)

# Use it only if it exists and is not for the previous day
if sent_at and (start - sent_at).total_seconds() < 24 * 60 * 60:
    greeting = latest_message['text']
    greeting_entities = latest_message.get('entities', [])
else:
    # Fallback to the default greeting if there is no a prepared one.
    greeting = 'Продолжим?'
    greeting_entities = []
print('Greeting:', greeting)

# Scheduled runs can be delayed for hours, so a late one might come after a manual run
if previous_post and previous_post['year'] == year and previous_post['day'] == day:
    print(f'Day {day} is already posted, skipping')
    sys.exit()

# Wait for new task availability
target_time = datetime(start.year, start.month, start.day, 5, 0, 1, tzinfo=timezone.utc)  # Midnight EST (UTC-5)
remaining = target_time - start
remaining_seconds = remaining.total_seconds()

if remaining_seconds > 0:
    print(f'Sleep for {remaining}')
    time.sleep(remaining_seconds)
print(f'Started at {datetime.now(timezone.utc).time()} UTC')

# 1. Retrieve the daily task and parse it
day_url = f'{AOC_URL}/{year}/day/{day}'

print('Getting task title from AoC website...')
# AOC website might be overloaded, so we should retry requests
retry_delay = 5 # seconds
while True:
    response = http.get(day_url)
    if response.status_code != 504:
        break
    print(f'Got 504 error, retrying in {retry_delay} seconds...')
    time.sleep(retry_delay)
    retry_delay = retry_delay * 2
response.raise_for_status()

title = re.search('<article class="day-desc"><h2>--- (.+) ---</h2>', response.text).group(1)
print('Title:', title)

# 2. Build message as plain text with formatting entities
message = f'{EMOJI_CHRISTMAS_TREE} '
entities = [
    {'type': 'bold', 'offset': utf16_length(message), 'length': utf16_length(title)},
    {'type': 'text_link', 'offset': utf16_length(message), 'length': utf16_length(title), 'url': day_url},
]
message += f'{title}\n\n'
entities += [{**entity, 'offset': entity['offset'] + utf16_length(message)} for entity in greeting_entities]
message += greeting

# Link to the previous post of this year, if there is one
if previous_post and previous_post['year'] == year and int(previous_post['day']) < int(day):
    previous_post_url = f'{TELEGRAM_CHANNEL_URL}/{previous_post["message_id"]}'
    message += f'\n\n{EMOJI_UNLOCKED} '
    link_text = f'Тред Day {previous_post["day"]} открыт для спойлеров'
    entities.append({'type': 'text_link', 'offset': utf16_length(message), 'length': utf16_length(link_text), 'url': previous_post_url})
    message += link_text

# 3. Send the message to Telegram
response = http.post(
    f'{TELEGRAM_API_URL}/sendMessage',
    json={
        'chat_id': TELEGRAM_TARGET_CHAT_ID,
        'text': message,
        'entities': entities,
    }
)
response.raise_for_status()

with open(LAST_POST_PATH, 'w') as file:
    json.dump({'year': year, 'day': day, 'message_id': response.json()['result']['message_id']}, file)
