
import discord
from discord import app_commands
from discord.app_commands import MissingPermissions, default_permissions
from discord.ext import commands
import datetime # Potrzebne dla datetime.datetime.now()
from datetime import time as dt_time
from datetime import timedelta
import pytz
import os
from dotenv import load_dotenv
import sys
import traceback
import locale
import re
import asyncio
import aiohttp
from bs4 import BeautifulSoup
import platform

### ZMIANA: Usunięto import starego systemu emoji, dodano nowe biblioteki AI ###
# from emojis import EMOJI_MAPPING, DEFAULT_EMOJI # <-- Usunięte
import pickle
import torch
from sentence_transformers import SentenceTransformer, util

try:
    import psutil # Do użycia CPU/RAM
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False
    print("[INFO] Biblioteka 'psutil' nie jest zainstalowana. Informacje o CPU/RAM nie będą dostępne.")
# -----------------------------------------------

# --- Locale Setup ---
try: locale.setlocale(locale.LC_TIME, 'pl_PL.UTF-8'); print("[LOKALIZACJA] Ustawiono: pl_PL.UTF-8")
except locale.Error:
    try: locale.setlocale(locale.LC_TIME, 'Polish'); print("[LOKALIZACJA] Ustawiono: Polish")
    except locale.Error: print("[LOKALIZACJA] !!! OSTRZEŻENIE: Nie można ustawić polskiej lokalizacji systemowej.")

# --- Constants ---
PL_MONTHS_GENITIVE = {1: "Stycznia", 2: "Lutego", 3: "Marca", 4: "Kwietnia", 5: "Maja", 6: "Czerwca", 7: "Lipca", 8: "Sierpnia", 9: "Września", 10: "Października", 11: "Listopada", 12: "Grudnia"}
PL_WEEKDAYS = {0: "Poniedziałek", 1: "Wtorek", 2: "Środa", 3: "Czwartek", 4: "Piątek", 5: "Sobota", 6: "Niedziela"}
CALENDAR_ICON_URL = "https://cdn.discordapp.com/icons/880122656333119578/a_5ae16a40bad01e2bab8ddd67baf2e6be.gif?size=1024"
TARGET_TIMEZONE_STR = 'Europe/Warsaw'
TARGET_DT_TIME = dt_time(hour=8, minute=0) # Godzina wysyłania
MAX_EMBED_FIELDS = 25
MAX_EMBED_LENGTH = 5900 # Max. całkowita długość embeda (bezpieczny margines < 6000)
MAX_FIELD_NAME_LENGTH = 256
MAX_FIELD_VALUE_LENGTH = 1024
SCRAPE_URL_BASE = "https://www.kalbi.pl/kalendarz-swiat-nietypowych"
REQUEST_TIMEOUT = 20
USER_AGENT = 'Mozilla/5.0 DiscordBot/1.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'
SEPARATOR_LINE = '─' * 40 # Linia oddzielająca święta
ZERO_WIDTH_SPACE = "\u200b" # Znak o zerowej szerokości (pomocny przy formatowaniu)
# --- Czas startu bota ---
BOT_START_TIME = datetime.datetime.now(datetime.timezone.utc)
# -----------------------

### NOWA SEKCJA: Ładowanie modelu AI i bazy wektorowej emoji przy starcie bota ###
print("[AI] Ładowanie modelu i bazy wektorowej emoji...")
EMOJI_AI_MODEL = None
VECTOR_DATABASE = None
try:
    # Wczytaj model AI - robimy to tylko raz, aby uniknąć opóźnień później
    EMOJI_AI_MODEL = SentenceTransformer('all-MiniLM-L6-v2')
    # Wczytaj naszą wygenerowaną wcześniej bazę wektorów
    with open('emoji_vectors.pkl', 'rb') as f:
        VECTOR_DATABASE = pickle.load(f)
    # Konwertujemy wektory na tensory PyTorch dla ultraszybkich obliczeń
    VECTOR_DATABASE['vectors'] = torch.tensor(VECTOR_DATABASE['vectors'])
    print("[AI] Model i baza wektorowa załadowane pomyślnie.")
except FileNotFoundError:
    print("[AI BŁĄD] Plik 'emoji_vectors.pkl' nie został znaleziony! Uruchom najpierw skrypt build_emoji_vectors.py.")
except Exception as e:
    print(f"[AI BŁĄD] Nie udało się załadować modelu lub bazy wektorowej: {e}")
# --------------------------------------------------------------------------------

# --- Load Environment Variables ---
print("--- Diagnostyka .env ---"); load_dotenv(verbose=True)
TOKEN = os.getenv('DISCORD_TOKEN'); HOLIDAY_CHANNEL_ID_STR = os.getenv('HOLIDAY_CHANNEL_ID'); HOLIDAY_CHANNEL_ID = None
if not TOKEN: print("[ENV] !!! KRYTYCZNY BŁĄD: Brak TOKENA BOTA (DISCORD_TOKEN) !!!"); sys.exit(1)
if HOLIDAY_CHANNEL_ID_STR:
    try: HOLIDAY_CHANNEL_ID = int(HOLIDAY_CHANNEL_ID_STR); print(f"[ENV] ID kanału świąt: {HOLIDAY_CHANNEL_ID}")
    except ValueError: print(f"[ENV] !!! BŁĄD: HOLIDAY_CHANNEL_ID ('{HOLIDAY_CHANNEL_ID_STR}') nie jest liczbą!"); HOLIDAY_CHANNEL_ID = None
else: print("[ENV] --- OSTRZEŻENIE: Brak HOLIDAY_CHANNEL_ID. Automatyczne wysyłanie wyłączone.")
print("--- Koniec Diagnostyki .env ---")

# --- Bot Configuration ---
intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
bot = commands.Bot(command_prefix="§", intents=intents)
try:
    TARGET_TIMEZONE = pytz.timezone(TARGET_TIMEZONE_STR)
except pytz.exceptions.UnknownTimeZoneError:
    print(f"!!! KRYTYCZNY BŁĄD: Nieznana strefa czasowa '{TARGET_TIMEZONE_STR}'. Używam UTC.")
    TARGET_TIMEZONE_STR = 'UTC'
    TARGET_TIMEZONE = pytz.utc

# --- Funkcja setup_hook do ładowania cogów ---
async def setup_hook():
    print("[SETUP_HOOK] Rozpoczynam ładowanie rozszerzeń (cogów)...")
    extensions_to_load = ["music_cog"]

    for extension in extensions_to_load:
        try:
            await bot.load_extension(extension)
            print(f"[SETUP_HOOK] Pomyślnie załadowano rozszerzenie: {extension}")
        except commands.ExtensionNotFound:
            print(f"[SETUP_HOOK] !!! BŁĄD: Nie znaleziono rozszerzenia '{extension}.py'.")
            print(f"[SETUP_HOOK] !!! Upewnij się, że plik '{extension}.py' znajduje się w tym samym katalogu co main.py.")
        except commands.NoEntryPointError:
            print(f"[SETUP_HOOK] !!! BŁĄD: Rozszerzenie '{extension}.py' nie posiada funkcji setup().")
        except commands.ExtensionFailed as e:
            print(f"[SETUP_HOOK] !!! BŁĄD: Inicjalizacja rozszerzenia '{extension}' nie powiodła się.")
            print(f"--- Szczegóły błędu dla {e.name} ---")
            # Sprawdź, czy original to OpusNotLoaded i wyświetl specjalny komunikat
            if isinstance(e.original, discord.opus.OpusNotLoaded): # <<< POPRAWIONA ŚCIEŻKA
                print("!!! KRYTYCZNY BŁĄD ZALEŻNOŚCI: Biblioteka Opus nie jest załadowana lub nie można jej znaleźć.")
                print("!!! Funkcje głosowe (muzyka) nie będą działać.")
                print("!!! Na Windows, upewnij się, że plik libopus-0.x64.dll (lub opus.dll) znajduje się")
                print("!!! w katalogu głównym bota (tam gdzie main.py) lub w systemowym PATH.")
                print("!!! Na Linux/macOS, zainstaluj libopus (np. 'sudo apt install libopus0' lub 'brew install opus').")
                print("!!! Sprawdź logi z music_cog.py dla dodatkowych informacji o próbach ładowania Opus.")
            elif isinstance(e.original, FileNotFoundError) and "opus" in str(e.original).lower():
                # Dodatkowa obsługa, jeśli ExtensionFailed opakowuje FileNotFoundError dla Opus
                print("!!! KRYTYCZNY BŁĄD ZALEŻNOŚCI: Nie można znaleźć modułu 'opus' (FileNotFoundError).")
                print("!!! Upewnij się, że plik DLL/biblioteka Opus jest dostępna i ma poprawną architekturę (32/64 bit).")
                print("!!! Umieść libopus-0.x64.dll (lub opus.dll) w katalogu bota lub w systemowym PATH (Windows).")
            else:
                traceback.print_exception(type(e.original), e.original, e.original.__traceback__)
            print("--- Koniec szczegółów błędu ---")
        except Exception as e:
            print(f"[SETUP_HOOK] !!! BŁĄD: Wystąpił nieoczekiwany błąd podczas ładowania rozszerzenia '{extension}'.")
            traceback.print_exc()
    print("[SETUP_HOOK] Zakończono ładowanie rozszerzeń.")

bot.setup_hook = setup_hook

# --- Holiday Scraping Function ---
async def pobierz_nietypowe_swieta_z_opisami_async(target_date: datetime.date = None) -> list[dict]:
    swieta_lista_danych = []
    headers = {'User-Agent': USER_AGENT}
    date_str_iso = ""
    html_text = None
    url_to_scrape = ""

    if target_date:
        date_str_iso = target_date.strftime("%Y-%m-%d")
        url_to_scrape = f"{SCRAPE_URL_BASE}/{date_str_iso}"
        print(f"[SCRAPER] Pobieranie dla daty: {date_str_iso} z URL: {url_to_scrape}")
    else:
        today_local = datetime.datetime.now(TARGET_TIMEZONE).date()
        target_date = today_local
        date_str_iso = target_date.strftime("%Y-%m-%d")
        url_to_scrape = f"{SCRAPE_URL_BASE}/{date_str_iso}"
        print(f"[SCRAPER] Pobieranie dla dzisiaj ({date_str_iso}) z URL: {url_to_scrape}")

    try:
        async with aiohttp.ClientSession(headers=headers) as session:
            async with session.get(url_to_scrape, timeout=REQUEST_TIMEOUT, allow_redirects=True) as response:
                print(f"[SCRAPER] Status (URL specyficzny): {response.status} dla {url_to_scrape}")
                if response.status == 200:
                    content = await response.read()
                    apparent_encoding = response.charset or 'utf-8'
                    html_text = content.decode(apparent_encoding, errors='replace')
                elif response.status == 404 and target_date == datetime.datetime.now(TARGET_TIMEZONE).date():
                    print(f"[SCRAPER] INFO: 404 dla dzisiejszego URL ({url_to_scrape}). Próbuję URL bazowy: {SCRAPE_URL_BASE}")
                    url_to_scrape = SCRAPE_URL_BASE
                    async with session.get(url_to_scrape, timeout=REQUEST_TIMEOUT, allow_redirects=True) as response_base:
                        print(f"[SCRAPER] Status (URL bazowy): {response_base.status} dla {url_to_scrape}")
                        if response_base.status == 200:
                            content = await response_base.read()
                            apparent_encoding = response_base.charset or 'utf-8'
                            html_text = content.decode(apparent_encoding, errors='replace')
                        else:
                            response.raise_for_status()
                else:
                    response.raise_for_status()

        if not html_text:
            print(f"[SCRAPER] BŁĄD: Nie udało się pobrać zawartości HTML dla {date_str_iso}.")
            return [{'error': f"Nie udało się pobrać zawartości strony dla {date_str_iso}."}]

        soup = BeautifulSoup(html_text, 'html.parser')
        article_element = None
        possible_articles = soup.find_all('article', class_='unusual-day')
        # print(f"[SCRAPER] Znaleziono {len(possible_articles)} potencjalnych artykułów <article class='unusual-day'>.")

        for article in possible_articles:
            time_tag = article.find('time')
            if time_tag:
                time_attr_value = time_tag.get('datetime') or time_tag.get('datatime')
                if time_attr_value == date_str_iso:
                    article_element = article
                    # found_attr_name = 'datetime' if time_tag.has_attr('datetime') else 'datatime' if time_tag.has_attr('datatime') else '???'
                    # print(f"[SCRAPER] Znaleziono pasujący artykuł z <time {found_attr_name}='{date_str_iso}'>.")
                    break

        if not article_element and url_to_scrape == SCRAPE_URL_BASE:
            # print("[SCRAPER] INFO: Nie znaleziono artykułu z tagiem <time> na stronie głównej. Szukam wg klasy 'current-day'.")
            today_check_iso = datetime.datetime.now(TARGET_TIMEZONE).date().strftime("%Y-%m-%d")
            if date_str_iso == today_check_iso:
                current_day_li = soup.find('li', class_='current-day')
                if current_day_li:
                    article_in_li = current_day_li.find('article', class_='unusual-day')
                    if article_in_li:
                        time_tag_in_current = article_in_li.find('time')
                        if time_tag_in_current:
                            time_attr_val_curr = time_tag_in_current.get('datetime') or time_tag_in_current.get('datatime')
                            if time_attr_val_curr == date_str_iso:
                                article_element = article_in_li
                                # found_attr_name = 'datetime' if time_tag_in_current.has_attr('datetime') else 'datatime' if time_tag_in_current.has_attr('datatime') else '???'
                                # print(f"[SCRAPER] Znaleziono artykuł w 'li.current-day' z pasującą datą <time {found_attr_name}='{date_str_iso}'>.")
        
        if article_element:
            holiday_container = article_element.find('div', class_='descritoptions-of-holiday')
            if not holiday_container:
                holiday_container = article_element.find('div', class_='descriptions-of-holiday')
                # if holiday_container: print("[SCRAPER] INFO: Znaleziono kontener 'div.descriptions-of-holiday'.")

            description_blocks = []
            if holiday_container:
                description_blocks = holiday_container.find_all('div', class_='description-of-holiday', recursive=False)
            else:
                # print("[SCRAPER] OSTRZEŻENIE: Brak kontenera opisów. Szukam 'div.description-of-holiday' bezpośrednio w artykule.")
                description_blocks = article_element.find_all('div', class_='description-of-holiday', recursive=False)

            if not description_blocks:
                 # print(f"[SCRAPER] INFO: Znaleziono artykuł dla {date_str_iso}, ale brak w nim bloków 'description-of-holiday'.")
                 return []

            # print(f"[SCRAPER] Przetwarzanie {len(description_blocks)} bloków opisów dla {date_str_iso}.")
            for block in description_blocks:
                holiday_name = "Nieznane święto"
                description_text = "Brak opisu."
                header = block.find('header')
                h3 = header.find('h3') if header else None
                if h3:
                    link = h3.find('a')
                    holiday_name = (link.text.strip() if link and link.text else (h3.text.strip() if h3.text else None)) or "Nieznane święto"

                content_div = block.find('div', class_='content')
                p_tag = content_div.find('p') if content_div else None
                if p_tag:
                    desc = p_tag.get_text(separator=" ", strip=True)
                    desc = re.sub(r'\s*(?:…|\.\.\.)?\s*(?:»|»)\s*$', '', desc).strip()
                    description_text = desc if desc else "Brak opisu."
                elif not content_div:
                     header_text = header.get_text(separator=" ", strip=True) if header else ""
                     block_text = block.get_text(separator=" ", strip=True)
                     potential_desc = block_text.replace(header_text, "").strip() if header_text else block_text
                     if potential_desc:
                         description_text = re.sub(r'\s*(?:…|\.\.\.)?\s*(?:»|»)\s*$', '', potential_desc).strip() or "Brak opisu."

                if holiday_name and holiday_name != "Nieznane święto":
                    swieta_lista_danych.append({'name': holiday_name, 'description': description_text})
            
            if not swieta_lista_danych:
                 # print(f"[SCRAPER] INFO: Przetworzono bloki, ale lista danych pozostała pusta dla {date_str_iso}.")
                 return []
            # print(f"[SCRAPER] Pomyślnie pobrano {len(swieta_lista_danych)} świąt dla {date_str_iso}.")
            return swieta_lista_danych
        else:
             # print(f"[SCRAPER] INFO: Nie znaleziono pasującego artykułu dla {date_str_iso} na URL: {url_to_scrape}")
             return []

    except aiohttp.ClientResponseError as e:
        print(f"[SCRAPER] BŁĄD HTTP {e.status} dla {url_to_scrape}: {e.message}");
        return [{'error': f"Błąd serwera ({e.status}) podczas pobierania danych dla {date_str_iso} z {url_to_scrape}."}]
    except asyncio.TimeoutError:
        print(f"[SCRAPER] BŁĄD: Timeout ({REQUEST_TIMEOUT}s) dla {url_to_scrape}.");
        return [{'error': f"Strona źródłowa ({url_to_scrape}) dla {date_str_iso} nie odpowiedziała na czas."}]
    except aiohttp.ClientError as e:
        print(f"[SCRAPER] BŁĄD POŁĄCZENIA/KLIENTA dla {url_to_scrape}: {e}");
        return [{'error': f"Błąd połączenia lub klienta HTTP ({type(e).__name__}) dla {date_str_iso} przy próbie dostępu do {url_to_scrape}."}]
    except Exception as e:
        print(f"[SCRAPER] NIESPODZIEWANY BŁĄD podczas przetwarzania {url_to_scrape}:"); traceback.print_exc();
        return [{'error': f"Wystąpił wewnętrzny błąd bota ({type(e).__name__}) podczas przetwarzania danych dla {date_str_iso} ze strony {url_to_scrape}."}]


### ZMIANA: Stara, oparta na regułach funkcja emoji została zastąpiona przez nową, inteligentną. ###
def get_holiday_emoji_ai_vector(holiday_name: str) -> str:
    """Dobiera emoji do nazwy święta za pomocą wyszukiwania wektorowego."""
    DEFAULT_EMOJI = '⭐'
    
    # Sprawdzenie, czy model i baza zostały poprawnie załadowane przy starcie bota
    if EMOJI_AI_MODEL is None or VECTOR_DATABASE is None:
        return DEFAULT_EMOJI

    try:
        # 1. Zakoduj nazwę święta na wektor (jej "współrzędne" w przestrzeni znaczeń)
        holiday_embedding = EMOJI_AI_MODEL.encode(holiday_name, convert_to_tensor=True)
        
        # 2. Oblicz podobieństwo kosinusowe między wektorem święta a WSZYSTKIMI
        #    wektorami emoji w naszej bazie. To kluczowy krok AI.
        cosine_scores = util.cos_sim(holiday_embedding, VECTOR_DATABASE['vectors'])[0]
        
        # 3. Znajdź indeks emoji, które otrzymało najwyższy wynik podobieństwa
        best_match_index = torch.argmax(cosine_scores).item()
        
        # 4. Zwróć emoji z naszej listy o znalezionym indeksie
        return VECTOR_DATABASE['emojis'][best_match_index]
    except Exception as e:
        print(f"[AI BŁĄD] Wystąpił błąd podczas dobierania emoji dla '{holiday_name}': {e}")
        return DEFAULT_EMOJI
# --------------------------------------------------------------------------------------


# --- Embed Creation Function ---
def create_holiday_embed(lista_danych_swiat: list[dict], target_date: datetime.date) -> discord.Embed:
    embed_color = discord.Color.blue()
    embed_title = "ε(´｡•᎑•`)っ 💕 Nietypowe święta 📅"
    max_field_value_len = MAX_FIELD_VALUE_LENGTH
    max_field_name_len = MAX_FIELD_NAME_LENGTH

    embed = discord.Embed(title=embed_title, color=embed_color)
    embed.set_thumbnail(url=CALENDAR_ICON_URL)

    try:
        month_num = target_date.month
        month_name = PL_MONTHS_GENITIVE.get(month_num, f"Miesiąc {month_num}")
        weekday_num = target_date.weekday()
        weekday_name = PL_WEEKDAYS.get(weekday_num, "Nieznany Dzień")
        day_num = target_date.day
        year_num = target_date.year
        date_field_value = f"**{day_num} {month_name} {year_num}**\n*({weekday_name})*"
        embed.add_field(name="🗓️ Data", value=date_field_value, inline=False)
    except Exception as e:
        print(f"[EMBED] Błąd formatowania daty: {e}")
        embed.add_field(name="🗓️ Data", value=target_date.strftime('%Y-%m-%d'), inline=False)

    if not lista_danych_swiat:
         embed.description = f"Wygląda na to, że na dzień {target_date.strftime('%d.%m.%Y')} nie ma żadnych nietypowych świąt na liście. 🤔"
         embed.color = discord.Color.light_grey()
    elif isinstance(lista_danych_swiat, list) and len(lista_danych_swiat) > 0 and 'error' in lista_danych_swiat[0]:
        error_message = lista_danych_swiat[0]['error']
        embed.description = f"⚠️ **Błąd podczas pobierania danych:**\n> {error_message}"
        embed.color = discord.Color.red()
    else:
        current_embed_length = (len(embed.title or "") + len(embed.fields[0].name or "") + len(embed.fields[0].value or ""))
        num_holidays = len(lista_danych_swiat)
        fields_added_count = 1 
        separator_str = f"{ZERO_WIDTH_SPACE}\n{SEPARATOR_LINE}"
        separator_len = len(separator_str)
        ellipsis_str = "..."
        ellipsis_len = len(ellipsis_str)

        for i, swieto_data in enumerate(lista_danych_swiat):
            if fields_added_count >= MAX_EMBED_FIELDS:
                # print(f"[EMBED] Osiągnięto limit pól ({MAX_EMBED_FIELDS}). Pomijanie reszty świąt.")
                trunc_fn = "..."
                trunc_fv = "*Więcej świąt przekracza limit wyświetlania.*"
                if current_embed_length + len(trunc_fn) + len(trunc_fv) <= MAX_EMBED_LENGTH:
                     try: embed.add_field(name=trunc_fn, value=trunc_fv, inline=False)
                     except Exception as e: print(f"[EMBED] Błąd dodawania pola o obcięciu (pola): {e}")
                break

            holiday_name = swieto_data.get('name', 'Brak nazwy').strip()
            original_description = swieto_data.get('description', 'Brak opisu.').strip()
            
            ### ZMIANA: Wywołanie nowej funkcji AI zamiast starej ###
            holiday_emoji = get_holiday_emoji_ai_vector(holiday_name)
            
            field_name = f"{holiday_emoji} **{holiday_name}** {holiday_emoji}"
            if len(field_name) > max_field_name_len:
                field_name = field_name[:max_field_name_len - ellipsis_len] + ellipsis_str

            is_last_holiday_to_display = (i == num_holidays - 1 or fields_added_count == MAX_EMBED_FIELDS - 1)
            text_for_description = original_description
            apply_italics = (text_for_description and text_for_description != "Brak opisu.")
            italics_overhead = 2 if apply_italics else 0
            separator_overhead_for_this_field = separator_len if not is_last_holiday_to_display else 0
            max_pure_text_len = max_field_value_len - italics_overhead - separator_overhead_for_this_field
            
            final_processed_text = ""
            if len(text_for_description) > max_pure_text_len:
                cut_at = max(0, max_pure_text_len - ellipsis_len)
                final_processed_text = text_for_description[:cut_at].strip() + ellipsis_str
            else:
                final_processed_text = text_for_description
            
            field_value_content = f"*{final_processed_text}*" if apply_italics else final_processed_text
            current_field_value_final = field_value_content
            if not is_last_holiday_to_display:
                if len(field_value_content) + separator_len <= max_field_value_len:
                    current_field_value_final += separator_str
                # else: print(f"[EMBED_WARN] Separator nie zmieścił się dla '{holiday_name}'.")

            current_total_field_length = len(field_name) + len(current_field_value_final)
            if current_embed_length + current_total_field_length > MAX_EMBED_LENGTH:
                # print(f"[EMBED] Osiągnięto limit długości embeda ({MAX_EMBED_LENGTH}) przed dodaniem '{holiday_name}'.")
                if fields_added_count < MAX_EMBED_FIELDS:
                    trunc_fn_len = "..."
                    trunc_fv_len = "*Więcej świąt przekracza limit długości wiadomości.*"
                    if current_embed_length + len(trunc_fn_len) + len(trunc_fv_len) <= MAX_EMBED_LENGTH:
                         try: embed.add_field(name=trunc_fn_len, value=trunc_fv_len, inline=False)
                         except Exception as e: print(f"[EMBED] Błąd dodawania pola o obcięciu (długość): {e}")
                break

            try:
                embed.add_field(name=field_name, value=current_field_value_final, inline=False)
                current_embed_length += current_total_field_length
                fields_added_count += 1
            except Exception as e:
                print(f"[EMBED] Błąd dodawania pola dla '{holiday_name}': {e}")
                if fields_added_count < MAX_EMBED_FIELDS:
                    error_field_name = f"Błąd: {holiday_name[:max_field_name_len-10]}"
                    error_field_value = "*Nie można było dodać tego pola.*"
                    error_field_len = len(error_field_name) + len(error_field_value)
                    if current_embed_length + error_field_len <= MAX_EMBED_LENGTH:
                        try:
                            embed.add_field(name=error_field_name, value=error_field_value, inline=False)
                            current_embed_length += error_field_len
                            fields_added_count += 1
                        except Exception as e_inner: print(f"[EMBED] Błąd dodawania pola błędu: {e_inner}")
                    else: break

    embed.set_footer(text="Źródło: kalbi.pl✨ | Emoji dobiera AI")
    embed.timestamp = datetime.datetime.now(datetime.timezone.utc)
    # final_length = len(embed.title or "") + len(embed.description or "")
    # if embed.footer and embed.footer.text: final_length += len(embed.footer.text)
    # if embed.author and embed.author.name: final_length += len(embed.author.name)
    # for field in embed.fields: final_length += len(field.name or "") + len(field.value or "")
    # print(f"[EMBED] Final Calculated Embed Length: {final_length} | Fields: {len(embed.fields)}/{MAX_EMBED_FIELDS}")
    return embed

# --- Background Task Loop ---
async def daily_task_background_loop():
    await bot.wait_until_ready()
    print("[TASK_LOOP] Pętla w tle rozpoczęta.")
    loop_counter = 0
    while not bot.is_closed():
        loop_counter += 1
        now_local = datetime.datetime.now(TARGET_TIMEZONE)
        today_local_date = now_local.date()
        target_dt = TARGET_TIMEZONE.localize(datetime.datetime.combine(today_local_date, TARGET_DT_TIME))

        if now_local >= target_dt:
            target_dt += timedelta(days=1)

        sleep_seconds = (target_dt - now_local).total_seconds()
        sleep_seconds = max(sleep_seconds, 1)

        if loop_counter % 24 == 1 or loop_counter == 1:
            print(f"[TASK_LOOP] Iteracja {loop_counter}. Następny cel: {target_dt.strftime('%Y-%m-%d %H:%M:%S %Z')}. Sen: {sleep_seconds:.0f}s")

        await asyncio.sleep(sleep_seconds)

        current_time_after_sleep = datetime.datetime.now(TARGET_TIMEZONE)
        allowed_window_end = target_dt + timedelta(minutes=5)

        if current_time_after_sleep < target_dt:
            time_to_target = (target_dt - current_time_after_sleep).total_seconds() + 0.5
            await asyncio.sleep(max(0.1, time_to_target))
            continue
        if current_time_after_sleep > allowed_window_end:
            print(f"[TASK_LOOP] Obudzono za późno ({current_time_after_sleep.strftime('%H:%M:%S')} > {allowed_window_end.strftime('%H:%M:%S')}), pomijam wykonanie.")
            await asyncio.sleep(60)
            continue

        print(f"[{datetime.datetime.now(TARGET_TIMEZONE).strftime('%Y-%m-%d %H:%M:%S %Z')}] [TASK] Wykonanie zadania...")
        if not HOLIDAY_CHANNEL_ID:
            print("[TASK] Brak ID kanału, pomijam.")
            await asyncio.sleep(60)
            continue

        channel = bot.get_channel(HOLIDAY_CHANNEL_ID)
        if not channel or not isinstance(channel, discord.TextChannel):
            print(f"[TASK] !!! BŁĄD: Nie znaleziono kanału tekstowego {HOLIDAY_CHANNEL_ID}!")
            await asyncio.sleep(300)
            continue

        try:
            date_for_embed = target_dt.date()
            print(f"[TASK] Pobieranie świąt dla {date_for_embed.strftime('%Y-%m-%d')}...")
            start_time_scrape = datetime.datetime.now()
            lista_danych_swiat = await pobierz_nietypowe_swieta_z_opisami_async(target_date=date_for_embed)
            end_time_scrape = datetime.datetime.now()
            scrape_duration = (end_time_scrape - start_time_scrape).total_seconds()
            print(f"[TASK] Scrapowanie zakończone w {scrape_duration:.2f}s")

            if isinstance(lista_danych_swiat, list) and len(lista_danych_swiat) > 0 and 'error' in lista_danych_swiat[0]:
                 error_msg = lista_danych_swiat[0]['error']
                 timestamp = datetime.datetime.now(TARGET_TIMEZONE).strftime('%H:%M:%S')
                 print(f"[{timestamp}] [TASK] Błąd pobierania: {error_msg}")
                 try:
                     await channel.send(f"Przepraszam, nie udało mi się pobrać świąt na {date_for_embed.strftime('%d.%m.%Y')}.\n> Błąd: `{error_msg}`")
                 except Exception as send_err:
                      print(f"[TASK] !!! BŁĄD wysyłania wiadomości o błędzie na #{channel.name}: {send_err}")
            else:
                embed = create_holiday_embed(lista_danych_swiat, date_for_embed)
                timestamp = datetime.datetime.now(TARGET_TIMEZONE).strftime('%H:%M:%S')
                print(f"[{timestamp}] [TASK] Wysyłanie embeda na #{channel.name}...")
                await channel.send(embed=embed)
                print(f"[{timestamp}] [TASK] Pomyślnie wysłano embed.")
        except discord.Forbidden:
            print(f"[TASK] !!! KRYTYCZNY BŁĄD: Brak uprawnień (Forbidden) do wysyłania na kanale #{channel.name}!")
            await asyncio.sleep(300)
        except discord.HTTPException as e:
            print(f"[TASK] !!! BŁĄD HTTP Discord podczas wysyłania: {e.status} - {e.text}")
        except Exception as e:
            print(f"[TASK] !!! KRYTYCZNY NIEOCZEKIWANY BŁĄD w pętli:"); traceback.print_exc()
        await asyncio.sleep(60)

# --- Event: Bot Ready ---
@bot.event
async def on_ready():
    print("-" * 40)
    print(f" Zalogowano jako: {bot.user.name} (ID: {bot.user.id})")
    print(f" Wersja discord.py: v{discord.__version__}")
    print(f" Podłączono do {len(bot.guilds)} serwerów.")
    print(f" Strefa czasowa bota: {TARGET_TIMEZONE_STR}")
    print(f" Włączone intencje: {bot.intents}")
    print(f" Python: {platform.python_version()} na {platform.system()} {platform.release()}")
    print(f" psutil: {'Dostępny' if PSUTIL_AVAILABLE else 'Niedostępny'}")
    print(f" Model AI Emoji: {'Załadowany' if EMOJI_AI_MODEL is not None else '!!! Błąd ładowania !!!'}")
    print("-" * 40)
    print("[ON_READY] Synchronizowanie komend aplikacji [/]...")
    try:
        synced = await bot.tree.sync()
        print(f"[ON_READY] Zsynchronizowano {len(synced)} komend(y).")
    except Exception as e:
        print(f"[ON_READY] !!! BŁĄD synchronizacji komend: {e}")
        traceback.print_exc()
    print("-" * 40)
    print(f"[ON_READY] Cogi powinny być już załadowane przez setup_hook.")

    if HOLIDAY_CHANNEL_ID:
        active_tasks = [t for t in asyncio.all_tasks(loop=bot.loop) if "daily_task_background_loop" in t.get_name()]
        if not active_tasks:
            print(f"[ON_READY] Uruchamianie pętli 'daily_task_background_loop' (cel: {TARGET_DT_TIME.strftime('%H:%M')} {TARGET_TIMEZONE_STR})...")
            bot.loop.create_task(daily_task_background_loop(), name="daily_task_background_loop")
        else:
             print("[ON_READY] Pętla 'daily_task_background_loop' już jest aktywna.")
    else:
        print("[ON_READY] Automatyczne wysyłanie świąt wyłączone (brak HOLIDAY_CHANNEL_ID).")

    print("-" * 40)
    try:
        await bot.change_presence(activity=discord.Game(name="Ciri to styl życia"))
        print(f"[ON_READY] Ustawiono status aktywności.")
    except Exception as e:
         print(f"[ON_READY] Nie udało się ustawić statusu: {e}")
    print(f"[ON_READY] Bot jest gotowy!")
    print("-" * 40)

# --- Slash Commands ---
# ... (Reszta pliku od tego miejsca pozostaje bez zmian)

@bot.tree.command(name="swieto", description="Wyświetla nietypowe święta (ADMIN).")
@default_permissions(moderate_members=True)
async def swieto_slash(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True, ephemeral=False)
    try:
        today_target_zone = datetime.datetime.now(TARGET_TIMEZONE).date()
        # print(f"[CMD:/swieto] Pobieranie świąt na dziś ({today_target_zone}) dla {interaction.user}")
        lista_danych_swiat = await pobierz_nietypowe_swieta_z_opisami_async(target_date=today_target_zone)
        embed = create_holiday_embed(lista_danych_swiat, today_target_zone)
        await interaction.followup.send(embed=embed)
    except Exception as e:
        print(f"[CMD:/swieto] BŁĄD:"); traceback.print_exc()
        try: await interaction.followup.send("Wystąpił błąd podczas pobierania dzisiejszych świąt.", ephemeral=True)
        except discord.HTTPException: pass

@bot.tree.command(name="testswieto", description="Wyświetla święta dla podanej daty (ADMIN).")
@app_commands.describe(dzien="Dzień (1-31)", miesiac="Miesiąc (1-12)", rok="Rok (np. 2024)")
@default_permissions(manage_guild=True)
async def testswieto_slash(interaction: discord.Interaction, dzien: app_commands.Range[int, 1, 31], miesiac: app_commands.Range[int, 1, 12], rok: app_commands.Range[int, 1990, 2100]):
    await interaction.response.defer(thinking=True, ephemeral=False)
    try:
        target_date = datetime.date(rok, miesiac, dzien)
        date_str_human = target_date.strftime("%d.%m.%Y")
        # print(f"[CMD:/testswieto] Zażądano daty: {date_str_human} przez {interaction.user}")
    except ValueError:
        await interaction.followup.send(f"Nieprawidłowa data: {dzien}.{miesiac}.{rok}.", ephemeral=True)
        return
    try:
        lista_danych_swiat = await pobierz_nietypowe_swieta_z_opisami_async(target_date=target_date)
        embed = create_holiday_embed(lista_danych_swiat, target_date)
        await interaction.followup.send(embed=embed)
    except Exception as e:
        print(f"[CMD:/testswieto] BŁĄD dla daty {date_str_human}:"); traceback.print_exc()
        try: await interaction.followup.send(f"Wystąpił błąd podczas pobierania świąt dla {date_str_human}.", ephemeral=True)
        except discord.HTTPException: pass

def format_uptime(delta: timedelta) -> str:
    total_seconds = int(delta.total_seconds())
    if total_seconds < 1: return "< 1 sekunda"
    days, remainder = divmod(total_seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, seconds = divmod(remainder, 60)
    parts = []
    if days > 0: parts.append(f"{days}d")
    if hours > 0: parts.append(f"{hours}g")
    if minutes > 0: parts.append(f"{minutes}m")
    if seconds > 0 or not parts: parts.append(f"{seconds}s")
    return " ".join(parts)

@bot.tree.command(name="info", description="Admin")
@default_permissions(moderate_members=True)
async def info_slash(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=False)
    try:
        embed = discord.Embed(title="ℹ️ Informacje o Bocie", description="Bot do codziennego wysyłania nietypowych świąt i odtwarzania muzyki.", color=discord.Color.blue())
        if HOLIDAY_CHANNEL_ID:
             channel_mention = f"<#{HOLIDAY_CHANNEL_ID}>"
             embed.add_field(name="Kanał postów", value=channel_mention, inline=True)
             embed.add_field(name="Godzina postów", value=f"{TARGET_DT_TIME.strftime('%H:%M')} `{TARGET_TIMEZONE_STR}`", inline=True)
             is_loop_running = any("daily_task_background_loop" in t.get_name() for t in asyncio.all_tasks(loop=bot.loop))
             loop_status = "🟢 Aktywna" if is_loop_running else "🔴 Nieaktywna (!)"
             embed.add_field(name="Pętla zadań", value=loop_status, inline=True)
        else:
            embed.add_field(name="Automatyzacja", value="⚪ Wyłączona (brak ID kanału)", inline=True)
            embed.add_field(name=ZERO_WIDTH_SPACE, value=ZERO_WIDTH_SPACE, inline=True)
            embed.add_field(name=ZERO_WIDTH_SPACE, value=ZERO_WIDTH_SPACE, inline=True)

        uptime_delta = datetime.datetime.now(datetime.timezone.utc) - BOT_START_TIME
        embed.add_field(name="🕒 Czas działania", value=format_uptime(uptime_delta), inline=True)
        latency_ms = round(bot.latency * 1000)
        embed.add_field(name="💓 Opóźnienie API", value=f"{latency_ms} ms", inline=True)

        if PSUTIL_AVAILABLE:
            try:
                process = psutil.Process(os.getpid())
                cpu_percent = process.cpu_percent(interval=0.1)
                memory_info = process.memory_info()
                ram_mb = memory_info.rss / (1024 * 1024)
                embed.add_field(name="🧠 Użycie CPU", value=f"{cpu_percent:.1f}%", inline=True)
                embed.add_field(name="💾 Użycie RAM", value=f"{ram_mb:.1f} MB", inline=True) # To daje 7 pól w tej linii jeśli psutil działa
            except Exception as e:
                 print(f"[CMD:/info] Błąd pobierania danych psutil: {e}")
                 embed.add_field(name="🧠 CPU / 💾 RAM", value="Błąd odczytu", inline=True)
                 embed.add_field(name=ZERO_WIDTH_SPACE, value=ZERO_WIDTH_SPACE, inline=True) # Wyrównanie do 7
        else:
            embed.add_field(name="🧠 CPU / 💾 RAM", value="Niedostępne (brak `psutil`)", inline=True)
            embed.add_field(name=ZERO_WIDTH_SPACE, value=ZERO_WIDTH_SPACE, inline=True) # Wyrównanie do 7
        
        # Jeśli mamy 7 pól (3 z automatyzacji + 2 z uptime/latency + 2 z CPU/RAM),
        # to następne pole powinno być już w nowej linii.
        # Zmieniam inline dla Źródła na False, aby wymusić nową linię.
        embed.add_field(name="Źródło świąt", value=f"[kalbi.pl]({SCRAPE_URL_BASE})", inline=False)
        embed.add_field(name="Biblioteka", value=f"discord.py v{discord.__version__}", inline=True)
        embed.add_field(name="Python", value=f"{platform.python_version()}", inline=True)
        embed.add_field(name="System", value=f"{platform.system()} {platform.release()}", inline=True)

        if bot.user and bot.user.display_avatar:
            embed.set_thumbnail(url=bot.user.display_avatar.url)
        footer_text = "Miłego dnia!"
        if interaction.guild: footer_text += f" | Serwer: {interaction.guild.name}"
        embed.set_footer(text=footer_text)
        embed.timestamp = datetime.datetime.now(datetime.timezone.utc)
        await interaction.followup.send(embed=embed)
    except Exception as e:
         print(f"[CMD:/info] BŁĄD podczas tworzenia odpowiedzi /info:"); traceback.print_exc()
         try: await interaction.followup.send("Wystąpił błąd podczas generowania informacji o bocie.", ephemeral=True)
         except discord.HTTPException: pass

@bot.tree.command(name="powiedz", description="Admin")
@app_commands.describe(wiadomosc="Wiadomość do powtórzenia (max 1900 znaków).")
@default_permissions(manage_guild=True)
@app_commands.checks.has_permissions(mention_everyone=True)
async def powiedz_slash(interaction: discord.Interaction, wiadomosc: str):
    await interaction.response.defer(ephemeral=True)
    if len(wiadomosc) > 1900:
        await interaction.followup.send("Wiadomość jest za długa (max 1900 znaków).", ephemeral=True)
        return
    if not interaction.channel or not isinstance(interaction.channel, (discord.TextChannel, discord.Thread, discord.VoiceChannel)):
         await interaction.followup.send("Nie mogę wysłać wiadomości w tym typie kanału.", ephemeral=True)
         return
    try:
        if interaction.app_permissions.send_messages:
            await interaction.channel.send(wiadomosc, allowed_mentions=discord.AllowedMentions.all())
            # print(f"[CMD:/powiedz] Wiadomość wysłana na #{interaction.channel.name} przez {interaction.user}")
            try: await interaction.edit_original_response(content="✅ Wiadomość wysłana.")
            except discord.HTTPException: pass
        else:
            # print(f"[CMD:/powiedz] BŁĄD: Brak uprawnień (Send Messages) na kanale #{interaction.channel.name}")
            await interaction.followup.send(f"Nie mam uprawnień do wysyłania wiadomości na kanale <#{interaction.channel_id}>.", ephemeral=True)
    except discord.Forbidden:
        # print(f"[CMD:/powiedz] BŁĄD: Brak uprawnień (Forbidden) na kanale #{interaction.channel.name}")
        try: await interaction.followup.send(f"Nie mam uprawnień do wysyłania na kanale <#{interaction.channel_id}> (Forbidden).", ephemeral=True)
        except discord.HTTPException: pass
    except discord.HTTPException as e:
        print(f"[CMD:/powiedz] BŁĄD HTTP Discord: {e.status} - {e.text}")
        try: await interaction.followup.send("Wystąpił błąd Discord podczas wysyłania wiadomości.", ephemeral=True)
        except discord.HTTPException: pass
    except Exception as e:
        print(f"[CMD:/powiedz] Niespodziewany błąd:"); traceback.print_exc()
        try: await interaction.followup.send("Wystąpił wewnętrzny błąd bota.", ephemeral=True)
        except discord.HTTPException: pass

# --- Global Application Command Error Handler ---
@bot.event
async def on_tree_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    command_name = "nieznana"
    if interaction.command: command_name = interaction.command.qualified_name
    elif interaction.data: command_name = interaction.data.get('name', 'nieznana')

    if isinstance(error, discord.errors.NotFound) and "unknown interaction" in str(error).lower():
        print(f"[APP_ERROR] NotFound (Unknown Interaction): Command='{command_name}' User='{interaction.user}'. Interakcja wygasła.")
        return
    original_error = getattr(error, 'original', error)
    if isinstance(original_error, discord.errors.NotFound) and "unknown interaction" in str(original_error).lower():
         print(f"[APP_ERROR] NotFound (Unknown Interaction) inside error: Command='{command_name}' User='{interaction.user}'. Interakcja wygasła.")
         return

    message = "💥 Wystąpił nieoczekiwany wewnętrzny błąd."
    if isinstance(error, app_commands.CommandOnCooldown):
        message = f"⏳ Zwolnij! Poczekaj jeszcze **{error.retry_after:.1f}s** przed użyciem `/{command_name}`."
    elif isinstance(error, app_commands.MissingPermissions):
        missing_perms_str = ', '.join(f"`{perm.replace('_', ' ').title()}`" for perm in error.missing_permissions)
        message = f"⛔ Brak uprawnień Discord ({missing_perms_str}) do *wykonania* komendy `/{command_name}`."
    elif isinstance(error, app_commands.BotMissingPermissions):
        missing_perms_str = ', '.join(f"`{perm.replace('_', ' ').title()}`" for perm in error.missing_permissions)
        message = f"⛔ Bot nie ma wymaganych uprawnień ({missing_perms_str}), aby *wykonać* komendę `/{command_name}`."
    elif isinstance(error, app_commands.CheckFailure) and isinstance(original_error, commands.MissingPermissions): # Sprawdzenie uprawnień w @checks.has_permissions
        missing_perms_str = ', '.join(f"`{perm.replace('_', ' ').title()}`" for perm in original_error.missing_permissions)
        message = f"⛔ Brak uprawnień Discord ({missing_perms_str}) wymaganych przez *sprawdzenie* komendy `/{command_name}`."
    elif isinstance(error, app_commands.CheckFailure):
        message = f"⛔ Nie spełniasz warunków do *wykonania* komendy `/{command_name}`."
    elif isinstance(error, app_commands.CommandNotFound):
        print(f"[APP_ERROR] CommandNotFound: Name='{command_name}' User='{interaction.user}'.")
        return
    elif isinstance(error, (app_commands.TransformerError, app_commands.ArgumentConversionError)):
         message = f"⚠️ Błędny argument dla komendy `/{command_name}`. Sprawdź typ i wartość danych."
    elif isinstance(error, app_commands.CommandInvokeError):
        print(f"[APP_ERROR] Błąd wykonania w `/{command_name}` (User: {interaction.user}):")
        traceback.print_exception(type(original_error), original_error, original_error.__traceback__, file=sys.stderr)
        message = f"💥 Wystąpił błąd podczas wykonywania komendy `/{command_name}`. Skontaktuj się z administratorem."
    else:
        print(f"[APP_ERROR] Niezłapany błąd w `/{command_name}` (User: {interaction.user}):")
        traceback.print_exception(type(error), error, error.__traceback__, file=sys.stderr)

    try:
        if interaction.response.is_done():
             try: await interaction.edit_original_response(content=message, view=None, embed=None)
             except discord.HTTPException:
                 try: await interaction.followup.send(message, ephemeral=True)
                 except discord.HTTPException as e_followup:
                     if e_followup.code != 10062: print(f"[APP_ERROR] HTTP Error on followup: {e_followup.text}")
        else: await interaction.response.send_message(message, ephemeral=True)
    except discord.NotFound: print(f"[APP_ERROR] Cannot send error - interaction expired or unknown.")
    except discord.HTTPException as http_err:
        if http_err.code != 10062: print(f"[APP_ERROR] HTTP Error sending error message: {http_err.text}")
    except Exception as e: print(f"[APP_ERROR] Other error sending error message: {e}")

# --- Prefix Command Error Handler (Legacy) ---
@bot.event
async def on_command_error(ctx, error):
     if ctx.interaction: return
     if isinstance(error, commands.CommandNotFound): return
     if isinstance(error, commands.CommandInvokeError):
         print(f"[PREFIX_CMD_ERROR] Błąd wykonania '{ctx.command.qualified_name}':"); traceback.print_exception(type(error.original), error.original, error.original.__traceback__, file=sys.stderr)
         try: await ctx.send(f"Błąd w komendzie `{ctx.invoked_with}`.", delete_after=15)
         except discord.HTTPException: pass
     elif isinstance(error, (commands.MissingRequiredArgument, commands.BadArgument)):
         try: await ctx.send(f"Brakujące/złe argumenty dla `{ctx.command.qualified_name}`.", delete_after=10)
         except discord.HTTPException: pass
     # ... inne obsługi błędów prefix ...

# --- Bot Startup ---
if __name__ == "__main__":
    print("Inicjalizacja bota...")
    if not bot.intents.message_content:
         print("\n!!! KRYTYCZNY BŁĄD: Brak intencji 'Message Content'!!!\n")
    if not bot.intents.voice_states:
         print("\n!!! OSTRZEŻENIE: Brak intencji 'Voice States'!!! Bot muzyczny może nie działać.\n")

    print("-" * 30)
    print(f"Token: {'*' * (len(TOKEN) - 4)}{TOKEN[-4:] if len(TOKEN) >= 4 else 'ZA KRÓTKI!'}")
    # ... (reszta logów startowych) ...
    print("-" * 30)

    try:
        print("Uruchamianie bota z funkcjami muzycznymi...")
        bot.run(TOKEN, reconnect=True)
    except discord.errors.LoginFailure:
        print("\n!!! KRYTYCZNY BŁĄD LOGOWANIA: Nieprawidłowy token bota.\n"); sys.exit(1)
    except discord.errors.PrivilegedIntentsRequired:
         print("\n!!! KRYTYCZNY BŁĄD: Wymagane uprzywilejowane intencje nie są włączone!\n"); sys.exit(1)
    except ImportError as e:
         print(f"\n!!! KRYTYCZNY BŁĄD IMPORTU: Brak biblioteki: {e.name}\n"); sys.exit(1)
    except Exception as e:
        print(f"\n!!! KRYTYCZNY BŁĄD podczas uruchamiania: {e.__class__.__name__} !!!\n"); traceback.print_exc(); sys.exit(1)
    finally:
        print("Proces bota zakończony.")