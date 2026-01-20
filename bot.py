import os
import threading
import logging
import requests
import json
import time
import base64
import telebot
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
import psychology_tiers

# =========================
# ENV VARIABLES
# =========================
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_USER_ID = os.getenv("ADMIN_USER_ID")
PHP_API_URL = os.getenv("PHP_API_URL", "http://127.0.0.1:8000/movies.php")
# Hardcoded to match user's new link directly to avoid secret conflicts
GOOGLE_SHEETS_ID = "1BDGOwk2SRKsuVvHRT4eNkeTwAuOjhppQneD19wnfXf8"
GOOGLE_SERVICE_ACCOUNT_JSON_BASE64 = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON_BASE64")

if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN env variable not set")

# Configure Google Sheets
sheets_service = None
if GOOGLE_SHEETS_ID and GOOGLE_SERVICE_ACCOUNT_JSON_BASE64:
    try:
        # Add padding if necessary for base64 decoding
        b64_str = GOOGLE_SERVICE_ACCOUNT_JSON_BASE64.strip()
        padding = len(b64_str) % 4
        if padding:
            b64_str += "=" * (4 - padding)
            
        creds_json = base64.b64decode(b64_str).decode('utf-8')
        creds_info = json.loads(creds_json)
        scopes = ['https://www.googleapis.com/auth/spreadsheets']
        creds = Credentials.from_service_account_info(creds_info, scopes=scopes)
        sheets_service = build('sheets', 'v4', credentials=creds)
        logging.info("Google Sheets API configured successfully.")
    except Exception as e:
        logging.error(f"Failed to configure Google Sheets: {e}")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

# Configure logging
logging.basicConfig(level=logging.INFO)

# Usage tracking (simple in-memory)
user_usage = {}
RATE_LIMIT_COOLDOWN = 60 # 1 minute

# =========================
# HELPER FUNCTIONS
# =========================
def shorten_url(long_url):
    api_key = os.getenv("SHORTENER_API_KEY")
    if not api_key:
        logging.warning("SHORTENER_API_KEY not set. Returning original link.")
        return long_url
    
    try:
        # Shorte.st API implementation
        api_url = "https://api.shorte.st/v1/data/url"
        headers = {"public-api-token": api_key}
        # Shorte.st documentation suggests using PUT for shortening
        # Using json=payload for application/json content type
        payload = {"urlToShorten": long_url}
        
        response = requests.put(api_url, json=payload, headers=headers, timeout=10)
        
        logging.info(f"Shortener Request to {api_url} | Status: {response.status_code}")
        
        if response.status_code == 200:
            result = response.json()
            if result.get("status") == "ok":
                short_url = result.get("shortenedUrl")
                if short_url:
                    logging.info(f"Successfully shortened link: {short_url}")
                    return short_url
            logging.error(f"Shortener API returned non-ok status: {result}")
        else:
            logging.error(f"Shortener API failed with status {response.status_code}: {response.text}")
    except Exception as e:
        logging.error(f"URL Shortening Error: {e}")
    
    return long_url

def log_to_sheets(movie_name):
    if not sheets_service or not GOOGLE_SHEETS_ID:
        logging.error(f"Google Sheets service or ID missing. Sheets Service: {bool(sheets_service)}, ID: {bool(GOOGLE_SHEETS_ID)}")
        return
    
    try:
        timestamp = time.strftime('%Y-%m-%d %H:%M:%S')
        values = [[movie_name.lower(), timestamp, "Requested"]]
        body = {'values': values}
        
        # Log basic info for debugging
        logging.info(f"DEBUG: Sheets Service type: {type(sheets_service)}")
        logging.info(f"DEBUG: Attempting to append to Sheets ID: {GOOGLE_SHEETS_ID}")

        # Use metadata to find the first sheet name dynamically
        try:
            sheet_metadata = sheets_service.spreadsheets().get(spreadsheetId=GOOGLE_SHEETS_ID).execute()
            sheets = sheet_metadata.get('sheets', [])
            if sheets:
                title = sheets[0].get("properties", {}).get("title", "Sheet1")
                target_range = f"'{title}'!A:C"
                logging.info(f"DEBUG: Found sheet title: {title}")
            else:
                target_range = "Sheet1!A:C"
                logging.warning("DEBUG: No sheets found in metadata, using Sheet1 default")
        except Exception as e:
            logging.warning(f"Metadata fetch failed: {e}. Defaulting to 'Sheet1!A:C'")
            target_range = "Sheet1!A:C"

        logging.info(f"DEBUG: Final Target Range: {target_range}")
        result = sheets_service.spreadsheets().values().append(
            spreadsheetId=GOOGLE_SHEETS_ID,
            range=target_range,
            valueInputOption='USER_ENTERED',
            insertDataOption='INSERT_ROWS',
            body=body
        ).execute()
        logging.info(f"Successfully logged to Sheets: {movie_name}. Result: {result}")
    except Exception as e:
        logging.error(f"Error logging to Google Sheets: {e}")

def is_rate_limited(user_id):
    now = time.time()
    if user_id in user_usage:
        last_time = user_usage[user_id]
        if now - last_time < RATE_LIMIT_COOLDOWN:
            return True
    user_usage[user_id] = now
    return False

# =========================
# TELEGRAM BOT LOGIC
# =========================
@bot.message_handler(commands=["start"])
def start(message):
    name = message.from_user.first_name or "User"
    
    # Movie of the Day logic
    motd_text = ""
    try:
        movies_path = os.path.join(os.path.dirname(__file__), "movies.json")
        if os.path.exists(movies_path):
            with open(movies_path, "r") as f:
                movies = json.load(f)
            if movies:
                import random
                # Use seed based on today's date so it changes once per day
                random.seed(time.strftime('%Y%m%d'))
                motd = random.choice(movies)
                motd_name = motd.get("name", "Unknown Movie")
                motd_text = f"\n\n🌟 <b>Movie of the Day:</b> {motd_name}\n"
    except Exception as e:
        logging.error(f"MOTD Error: {e}")

    bot.reply_to(message, f"Hello {name}! 🎬 Welcome to the <b>Instan movie Bot</b>.{motd_text}\n\n{bot_guide_text}")

bot_guide_text = (
    f"I can give you legal movie info and recommendations.\n\n"
    f"<b>How to use:</b>\n"
    f"1. Just type the Movie or Anime name to get details.\n"
    f"2. Use /rate <b>Movie Name | 1-5</b> to rate a movie.\n"
    f"3. I only provide <b>LEGAL</b> information. No piracy links here!\n\n"
    f"<b>Rules:</b>\n"
    f"- Respect the community.\n"
    f"- No spamming (1 request per minute).\n"
    f"- Only admin-approved links are allowed."
)

@bot.message_handler(commands=["psych"])
def psych_system(message):
    text = message.text[7:].strip() # Remove /psych
    if not text:
        msg = (
            "🧠 <b>Psychological Selection System</b>\n\n"
            "Choose your current mental state (1-5):\n"
            "1. ✨ Light / Happy\n"
            "2. 🌱 Emotional / Reflective\n"
            "3. 🎭 Tense / Curious\n"
            "4. 🌑 Disturbed / Intense\n"
            "5. 🌀 Deep / Existential\n\n"
            "Usage: /psych [1-5]"
        )
        bot.reply_to(message, msg, parse_mode="HTML")
        return

    try:
        tier_id = int(text)
        if not (1 <= tier_id <= 5):
            bot.reply_to(message, "Please choose a level between 1 and 5.")
            return
            
        movie, tier_name = psychology_tiers.get_recommendation_from_tier(tier_id)
        if movie:
            response = (
                f"🧠 <b>Tier {tier_id}: {tier_name}</b>\n\n"
                f"🎬 <b>Recommended:</b> {movie['name']}\n"
                f"🏷️ <b>Tags:</b> {', '.join(movie['tags'])}\n"
                f"🔗 <a href='{movie['link']}'>Watch Here</a>\n\n"
                f"<i>This selection is based on deterministic psychological rule-mapping.</i>"
            )
            bot.reply_to(message, response, parse_mode="HTML")
        else:
            bot.reply_to(message, "No movie found for this tier.")
    except ValueError:
        bot.reply_to(message, "Invalid input. Use /psych [1-5]")

@bot.message_handler(commands=["rate"])
def rate_movie(message):
    text = message.text[5:].strip() # Remove /rate
    if "|" not in text:
        bot.reply_to(message, "Usage: /rate Movie Name | 1-5 (e.g., /rate Dune | 5)")
        return

    try:
        movie_name, rating_str = [part.strip() for part in text.split("|", 1)]
        rating = float(rating_str)
        if not (1 <= rating <= 5):
            bot.reply_to(message, "Rating must be between 1 and 5.")
            return

        response = requests.post(PHP_API_URL, data={'action': 'rate', 'movie': movie_name, 'rating': rating}, timeout=15)
        if response.status_code == 200:
            data = response.json()
            bot.reply_to(message, f"✅ {data.get('message', 'Rating submitted!')}\nNew Rating: ⭐ {data.get('rating', '0')}/5 ({data.get('votes', '0')} votes)")
        else:
            bot.reply_to(message, f"Server Error: {response.status_code}")
    except ValueError:
        bot.reply_to(message, "Invalid rating format. Use numbers 1 to 5.")
    except Exception as e:
        logging.error(f"Error rating movie: {e}")
        bot.reply_to(message, "❌ Internal error.")

@bot.message_handler(commands=["add"])
def add_movie(message):
    user_id = str(message.from_user.id)
    
    if user_id != ADMIN_USER_ID:
        bot.reply_to(message, "❌ Better luck next time 😔")
        return

    text = message.text[5:].strip() # Remove /add
    if "|" not in text:
        bot.reply_to(message, "Usage: /add Movie Name | https://link")
        return

    name, link = [part.strip() for part in text.split("|", 1)]

    try:
        response = requests.post(PHP_API_URL, data={'action': 'add', 'movie': name, 'link': link}, timeout=15)
        if response.status_code == 200:
            data = response.json()
            bot.reply_to(message, f"✅ {data.get('message', 'Done')}")
        else:
            bot.reply_to(message, f"Server Error: {response.status_code}")
    except Exception as e:
        logging.error(f"Error adding movie: {e}")
        bot.reply_to(message, "❌ Internal error.")

def clean_query(text):
    # Remove common filler words
    fillers = ["information about", "movie", "film", "show", "anime", "please", "search", "find", "get"]
    clean_text = text.lower()
    for filler in fillers:
        clean_text = clean_text.replace(filler, "")
    
    # Advanced normalization for Dune 2/Part 2 style
    clean_text = clean_text.replace("part", "").replace("two", "2").replace("one", "1").replace("  ", " ")
    return clean_text.strip()

def normalize(text):
    return text.lower().replace(" ", "").replace("_", "").replace("-", "").strip()

def delete_message_after_delay(chat_id, message_id, delay):
    time.sleep(delay)
    try:
        bot.delete_message(chat_id, message_id)
        logging.info(f"Deleted message {message_id} in chat {chat_id} after {delay}s delay.")
    except Exception as e:
        logging.error(f"Failed to delete message: {e}")

@bot.message_handler(func=lambda m: True)
def handle_message(message):
    user_text = message.text.strip()

    # 🚫 Ignore commands
    if user_text.startswith("/"):
        return

    if not user_text: return
    
    query = clean_query(user_text)
    if not query: query = user_text # Fallback if cleaning removed everything
    
    # 1. Check local movies.json first (PRIORITIZED, NO COOLDOWN)
    try:
        movies_path = os.path.join(os.path.dirname(__file__), "movies.json")
        if os.path.exists(movies_path):
            with open(movies_path, "r") as f:
                movies = json.load(f)
            
            movie = None
            q = normalize(query)
            for m in movies:
                # Normalize stored names similarly
                stored_name = clean_query(m.get("name", ""))
                name_norm = normalize(stored_name)
                if q in name_norm or name_norm in q:
                    movie = m
                    break
            
            if movie:
                movie_name = movie.get('name', query)
                original_link = movie.get('link')
                movie_rating = movie.get('rating', 0)
                movie_votes = movie.get('votes', 0)
                logging.info(f"Path Used: LOCAL for query '{query}' (Found: {movie_name})")
                
                # Upgrade: Shorten the link
                short_link = shorten_url(original_link)
                
                # Reply with short link, rating, and copyright warning
                warning = "\n\n⚠️ <b>IS File ko dusri jagah forward ⏩ kar lein, yeh file 2 minutes mein delete ho jayegi due to copyright © issue</b>"
                rating_text = f"\n⭐ Rating: {movie_rating}/5 ({movie_votes} votes)" if movie_votes > 0 else "\n⭐ No ratings yet. Use /rate to be the first!"
                
                final_message = f"{short_link}{rating_text}{warning}"
                sent_msg = bot.reply_to(message, final_message)
                
                # Auto-delete after 120s (2 minutes)
                threading.Thread(target=delete_message_after_delay, args=(message.chat.id, sent_msg.message_id, 120)).start()
                return  # ⛔ LOOP BREAKER
    except Exception as e:
        logging.error(f"Local search error: {e}")

    # 2. If no local match, APPLY RATE LIMIT
    user_id = message.from_user.id
    if is_rate_limited(user_id):
        sent_msg = bot.reply_to(message, "⏳ Please wait a minute before searching again.")
        threading.Thread(target=delete_message_after_delay, args=(message.chat.id, sent_msg.message_id, 30)).start()
        return

    # 3. Fallback to Psychological Conversion
    bot.send_chat_action(message.chat.id, 'typing')
    logging.info(f"Path Used: PSYCH_FALLBACK for query '{query}'")
    
    # Log to Google Sheets
    log_to_sheets(query)
    
    try:
        fallback_msg = psychology_tiers.get_fallback_message(query)
        sent_msg = bot.reply_to(message, fallback_msg)
        # Auto-delete after 120s
        threading.Thread(target=delete_message_after_delay, args=(message.chat.id, sent_msg.message_id, 120)).start()
    except Exception as e:
        logging.error(f"Psych Fallback Execution Error: {e}")
        sent_msg = bot.reply_to(message, "Sorry, I couldn't fetch the info right now.")
        threading.Thread(target=delete_message_after_delay, args=(message.chat.id, sent_msg.message_id, 30)).start()

# =========================
# MAIN RUNNER
# =========================
if __name__ == "__main__":
    print("🤖 SMART Bot started (Psych System Integrated)")
    try:
        # Final cleanup before polling to avoid 409 conflict
        bot.remove_webhook()
        time.sleep(5) 
        print("🤖 SMART Bot Polling Started...")
        bot.infinity_polling(skip_pending=True, timeout=90, long_polling_timeout=40)
    except Exception as e:
        logging.error(f"Polling error: {e}")
        time.sleep(5)
