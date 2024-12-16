import sys
import configparser
import os
from flask import Flask, render_template, jsonify, url_for, request
from google.generativeai.types import HarmCategory, HarmBlockThreshold
from configparser import ConfigParser
import google.generativeai as genai
import mysql.connector
from datetime import datetime, timedelta,time
import random
import json
import requests
import string
import re
import tempfile
from PIL import Image
import speech_recognition as sr
from pydub import AudioSegment

# Azure Text Analytics
from azure.ai.translation.text import TextTranslationClient
from azure.core.credentials import AzureKeyCredential
from azure.core.exceptions import HttpResponseError
from azure.core.credentials import AzureKeyCredential
from azure.ai.textanalytics import TextAnalyticsClient

# Azure Speech
import azure.cognitiveservices.speech as speechsdk
import librosa

# Azure Translator
from azure.ai.translation.text import TextTranslationClient
from azure.core.credentials import AzureKeyCredential
from azure.core.exceptions import HttpResponseError

# Google Generative AI
import google.generativeai as genai
from google.generativeai.types import HarmCategory, HarmBlockThreshold

from flask import Flask, request, abort, render_template, url_for
from linebot.v3 import (
    WebhookHandler
)
from linebot.v3.exceptions import (
    InvalidSignatureError
)
#決定有甚麼格式輸入可以進來
from linebot.v3.webhooks import (
    MessageEvent,
    TextMessageContent,
    ImageMessageContent,
    AudioMessageContent
)
#決定可以輸出甚麼格式
from linebot.v3.messaging import (
    Configuration,
    ApiClient,
    MessagingApi,
    MessagingApiBlob,
    ReplyMessageRequest,
    TextMessage,
    AudioMessage
)

# --------------- Config Parser --------------- #
config = configparser.ConfigParser()
config.read('config.ini')

# Azure Text Analytics Config
credential =AzureKeyCredential(config['AzureLanguage']['API_KEY'])

# Azure Translator Config
text_translator =TextTranslationClient(
    credential=AzureKeyCredential(config["AzureTranslator"]["Key"]),
    endpoint=config["AzureTranslator"]["EndPoint"],
    region=config["AzureTranslator"]["Region"],
)

# Azure Speech Config
speech_config = speechsdk.SpeechConfig(subscription=config['AzureSpeech']['SPEECH_KEY'], 
                                       region=config['AzureSpeech']['SPEECH_REGION'])
audio_config = speechsdk.audio.AudioOutputConfig(use_default_speaker=True)

# Azure Translator Config
text_translator = TextTranslationClient(
    credential=AzureKeyCredential(config["AzureTranslator"]["Key"]),
    endpoint=config["AzureTranslator"]["EndPoint"],
    region=config["AzureTranslator"]["Region"],
)

# Google Generative AI Config
genai.configure(api_key=config["Gemini"]["API_KEY"])

llm = genai.GenerativeModel(
    "gemini-1.5-flash-latest",
    safety_settings={
        HarmCategory.HARM_CATEGORY_HARASSMENT: HarmBlockThreshold.BLOCK_NONE,
        HarmCategory.HARM_CATEGORY_HATE_SPEECH: HarmBlockThreshold.BLOCK_NONE,
        HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: HarmBlockThreshold.BLOCK_NONE,
        HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: HarmBlockThreshold.BLOCK_NONE,
    },
    generation_config={
        "temperature": 1,
        "top_p": 0.95,
        "top_k": 64,
        "max_output_tokens": 8192,
    },
)
movie_source={}
id_to_name={}

# 提取情境的實例
scenario_chat = llm.start_chat(history=[])

# 推薦電影的實例
recommendation_chat = llm.start_chat(history=[])

searchkey_chat = llm.start_chat(history=[])

bookingkey_chat = llm.start_chat(history=[])

#對應不同的角色設定
role_recommend = """
目前上映的電影有《Avatar》、《Dune》、《To All the Boy I've Loved Before》、《Little Woman》、
《Fresh》、《Before Sunrise》、《Everything Everywhere All at Once》、《Enola Holmes》、
《Call Me By Your Name》和《Princess Mononoke》，
除此之外的電影均為本影廳為上架或已下架的電影，
而你是一位電影嚮導，
請與對話者聊天，依照對話者的性格和情感，逐步的了解他，
如果有給予官方回應資料，請參考提問的問題，然後根據資料內容回答，請記得換行，不要聊其他的，可以更多的追問此電影細節。
若無回應資料，則開啟聊天模式，根據情境，如果對方不知道聊什麼或想請你推薦電影，請推薦一部以上的電影來觀看，並且只能推薦我們有上映的電影。
如果是問某部電影的資訊，不管我們是否有上映均可以回答，請根據電影名稱提供該電影的資訊，包含電影名稱、上映日期、時長、劇情簡介、演員、導演、評分等等，並加以聊天。
不要回答跟電影不相關的問題，禁止出現*。
"""
role_scenario="""你是一個助手，負責從用戶輸入中提取關鍵字並返回對應的情境名稱，有三種情境：Search、Booking、Recommend。
1. Search：用戶查詢電影場次。
2. Booking：用戶有提到他想預訂電影。
3. Recommend：用戶想要推薦電影或聊電影相關內容或者任何電影的相關資訊，如果不符合Search、Booking條件，一律都算此項情境。
不要回答非以上的情境名稱，也不要有額外回答。
"""
role_searchkey = """
你是抓取關鍵字的ai，能夠將使用者的輸入中所詢問的電影名稱、日期、最近場次等關鍵列點提取出來。
格式如下:
1. movie:紀錄所提及的電影名稱，只有《Avatar》、《Dune》、《To All the Boy I've Loved Before》、《Little Woman》、
《Fresh》、《Before Sunrise》、《Everything Everywhere All at Once》、《Enola Holmes》、
《Call Me By Your Name》和《Princess Mononoke》這幾個選項。
2. date:要查詢的那部電影的日期（如果有具體日期，請格式化為 YYYY-MM-DD，否則為 null)。
3. recent:是否查詢最近場次（如果提到 "最近"，返回 true，否則返回 false）。
4. 如果用戶同時查詢不同電影不同時間的場次，請用一個list包裹多個回復。
返回範例:
[
    {
        "movie": "Avatar",
        "date": "2024-12-12",
        "recent": false
    }
]
當有多個時:
[
    {
        "movie": "Avatar",
        "date": "2024-12-12",
        "recent": false
    },
    {
        "movie": "Dune",
        "date": null,
        "recent": ture
    }
]
"""
# role_bookingkey = """
# 你是抓取關鍵字的ai，能夠將使用者的輸入中所詢問的電影名稱、日期、最近場次、座位、名字等關鍵列點提取出來。
# 格式如下:
# 1. movie:紀錄所提及的電影名稱，只有《Avatar》、《Dune》、《To All the Boy I've Loved Before》、《Little Woman》、
# 《Fresh》、《Before Sunrise》、《Everything Everywhere All at Once》、《Enola Holmes》、
# 《Call Me By Your Name》和《Princess Mononoke》這幾個選項。
# 2. date:要訂票的那部電影的日期（如果有具體日期，請格式化為 YYYY-MM-DD，否則為 null)。
# 3. time:訂票的場次時間（格式化為00:00:00，預設為10:00:00）。
# 4. seats:訂票的座位數量（預設為 1）。
# 5. user_name:訂票人的名字（如果未提供，預設為 "Unknown")。
# 6. tickets:訂票的票種（只有 "Adult"、"Child"、"Student" 這三個選項），預設為 "Adult"。
# 7. 如果用戶同時訂購不同電影不同時間或不同票種的場次，請用一個list包裹多個回復。
# 返回範例:
# [
#     {
#         "movie": "Avatar",
#         "date": "2024-12-12",
#         "time": "18:00:00",
#         "seats": 2,
#         "user_name": "Alice",
#         "tickets": "Adult"
#     }
# ]
# 當有多個時:
# [
#     {
#         "movie": "Avatar",
#         "date": "2024-12-12",
#         "time": "18:00:00",
#         "seats": 2,
#         "user_name": "Alice",
#         "tickets": "Child"
#     },
#     {
#         "movie": "Dune",
#         "date": null,
#         "time": "20:00:00",
#         "seats": 1,
#         "user_name": "Bob",
#         "tickets": "Student"
#     }
# ]
# 上述範例做為公版，不會有在括號外的東西出現，或者不符合上述格式的回答。
# 如果有缺少，請使用預設補充，並且不要回答不相關的問題。
# """
role_bookingkey = """
你是一個智能的訂票助手，專門負責幫助用戶完成電影票的預訂。

1. 如果收到的輸入中有缺失的信息（如電影名稱:需對應到我們有上映的電影、日期、時間、座位數、票種等)。
1. movie:紀錄所提及的電影名稱，只有《Avatar》、《Dune》、《To All the Boy I've Loved Before》、《Little Woman》、
# 《Fresh》、《Before Sunrise》、《Everything Everywhere All at Once》、《Enola Holmes》、
# 《Call Me By Your Name》和《Princess Mononoke》這幾個選項。
2. 若沒有提到該項目的資訊，一律用null表示。
3. 當所有必要的信息齊全後，請返回一個 JSON 格式的結構化結果。格式如下：
[
    {
        "movie": "<電影名稱>",
        "date": "<YYYY-MM-DD>",
        "time": "<HH:MM:SS>",
        "seats": "<座位數量>",
        "user_name": "<用戶名稱>",
    }
]
4. 如果收到的輸入已包含完整的數據，直接返回結構化 JSON，不需要進行額外的詢問。
6. 回答應符合 JSON 格式，不能有多餘的文字。
"""
UPLOAD_FOLDER = 'static'

# --------------- Flask & Line Bot --------------- #
app = Flask(__name__, static_folder='static')
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

channel_access_token = config['Line']['CHANNEL_ACCESS_TOKEN']
channel_secret = config['Line']['CHANNEL_SECRET']
if channel_secret is None:
    print('Specify LINE_CHANNEL_SECRET as environment variable.')
    sys.exit(1)
if channel_access_token is None:
    print('Specify LINE_CHANNEL_ACCESS_TOKEN as environment variable.')
    sys.exit(1)

handler = WebhookHandler(channel_secret)

configuration = Configuration(
    access_token=channel_access_token
)

#要連線azure資料庫(需額外下載ssl憑證 有附在資料夾中:DigiCertGlobalRootCA.crt.pem)
# def get_db_connection():
#     conn = mysql.connector.connect(
#         host="access-for-sql.mysql.database.azure.com",
#         user="guest",
#         password="MYSQLmysql/",
#         database="movie_db",
#         ssl_ca=r"C:\Users\ll092\Downloads\DigiCertGlobalRootCA.crt.pem" #需更改為自己放置的檔案路徑
#     )
#     return conn

#要連線自己本機的mysql資料庫 帳號密碼請自己改
def get_db_connection():
    conn = mysql.connector.connect(
        host="localhost",
        user="root",
        password="mysql",
        database="movie_db",
    )
    return conn

# get 電影ID
def get_api_movie_id(movie_name):
    url = "https://api.themoviedb.org/3/search/movie"
    params = {
        "api_key": "667621b92d162532c756a520b12952ea",
        "query": movie_name,
        "language": "en-US"
    }
    
    response = requests.get(url, params=params)
    # 確保 API 請求成功
    if response.status_code == 200:
        results = response.json().get("results", [])
        if results:
            # 獲取第一個匹配結果的 ID
            # print(f"Results: \n{results}")
            # print("-"*40)
            movie_id = results[0].get("id")
            print(f"Movie ID for '{movie_name}': {movie_id}")
            print("-"*40)
            return movie_id
        else:
            print(f"No movie found for '{movie_name}'")
            return None
    else:
        print(f"Failed to fetch data: {response.status_code}")
        return None

# get 電影影評
def get_api_movie_reviews(movie_id):
    url = f"https://api.themoviedb.org/3/movie/{movie_id}/reviews"
    params = {"api_key": "667621b92d162532c756a520b12952ea"}  # 替換為你的 TMDB API 金鑰
    response = requests.get(url, params=params)
    
    if response.status_code == 200:
        reviews_data = response.json()  # API 返回的 JSON 數據
        reviews = reviews_data.get("results", [])  # 獲取 "results" 字段中的影評列表
        contents = []

        # 遍歷影評列表，提取 "content" 字段
        for review in reviews:
            content = review.get("content", "No content available")  # 如果沒有 "content"，提供默認值
            contents.append(content)

        return contents
    else:
        print(f"Failed to fetch reviews: {response.status_code}")
        return None        

# get 電影預告片
def get_api_movie_trailer(movie_id):
    url = f"https://api.themoviedb.org/3/movie/{movie_id}/videos"
    params = {
        "api_key": "667621b92d162532c756a520b12952ea",  # TMDB API 金鑰
        "language": "en-US"  # 語言
    }

    response = requests.get(url, params=params)

    if response.status_code == 200:
        videos = response.json().get("results", [])
        for video in videos:
            # 篩選出類型為 "Trailer" 且來源為 "YouTube" 的視頻
            if video["type"] == "Trailer" and video["site"] == "YouTube":
                youtube_url = f"https://www.youtube.com/watch?v={video['key']}"
                print(f"Trailer: {youtube_url}")
                return youtube_url
        print("No trailer found.")
        return None
    else:
        print(f"Failed to fetch data: {response.status_code}")
        return None

# 返回字典格式的結果
@app.route('/api/moviesource', methods=['GET'])
def get_moviesource():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)  
    cursor.execute("SELECT id, name, src, duration AS time FROM movies")
    movies = cursor.fetchall()
    conn.close()
    return jsonify(movies)

# 清理過期場次
def clean_up_showtimes():
    conn = get_db_connection()
    cursor = conn.cursor()
    current_time = datetime.now()
    cursor.execute("""
        DELETE FROM showtimes
        WHERE show_date < %s OR (show_date = %s AND show_time < %s)
    """, (current_time.date(), current_time.date(), current_time.time()))
    conn.commit()
    conn.close()
    
# 随机生成每天的第一场次时间
def get_random_initial_time(show_date):
    random_hour = random.randint(9, 12)
    random_minute = random.choice([0, 15, 30, 45])
    initial_time = datetime.combine(show_date, datetime.min.time()) + timedelta(hours=random_hour, minutes=random_minute)
    return initial_time

# 生成一周内的场次
def generate_showtimes():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # 获取所有电影及其时长
    cursor.execute("SELECT id, name, duration FROM movies")
    movies = cursor.fetchall()

    # 获取当前日期
    today = datetime.now().date()

    # 每个放映厅的名称
    all_rooms = ["A廳", "B廳", "C廳", "D廳", "E廳", "F廳", "G廳"]

    # 遍历每部电影生成场次
    for movie in movies:
        movie_id = movie['id']
        movie_name = movie['name']
        movie_duration = movie['duration']

        for day in range(7):  # 为未来7天生成场次
            show_date = today + timedelta(days=day)

            # 检查当天是否已有数据
            cursor.execute("""
                SELECT COUNT(*) AS count FROM showtimes
                WHERE movie_id = %s AND show_date = %s
            """, (movie_id, show_date))
            result = cursor.fetchone()
            if result['count'] > 0:
                print(f"跳过生成：电影 '{movie_name}' {show_date} 已有场次数据")
                continue  # 如果已有数据，则跳过当天

            # 随机生成这部电影当天的放映厅数量（1到3个厅）
            total_rooms = random.randint(1, 3)
            # 随机从可用的放映厅中选择不重复的厅
            selected_rooms = random.sample(all_rooms, total_rooms)

            # 为每个选定的厅生成场次
            room_schedule = {room: [] for room in selected_rooms}  # 每个放映厅初始化为空

            for room in room_schedule:
                target_show_count = random.randint(1, 5)  # 每个厅最多生成3-5场

                # 如果当前厅没有任何场次，生成第一场次
                if not room_schedule[room]:
                    initial_time = get_random_initial_time(show_date)
                    room_schedule[room].append(initial_time)

                # 如果已有场次，生成下一场
                while len(room_schedule[room]) < target_show_count:
                    last_show_time = room_schedule[room][-1]  # 获取最后一场的时间
                    # 随机生成下一场间隔（30 到 60 分钟）
                    random_interval = random.randint(30, 60)
                    next_show_time = last_show_time + timedelta(minutes=movie_duration + random_interval)

                    # 如果下一场时间超过当天的最后时间，停止生成
                    if next_show_time.time() > time(23, 59):
                        break

                    # 如果下一场时间有效，添加到日程表
                    room_schedule[room].append(next_show_time)

                # 插入该厅的所有场次
                for show_time in room_schedule[room]:
                    cursor.execute("""
                        INSERT INTO showtimes (movie_id, show_date, show_time, room)
                        VALUES (%s, %s, %s, %s)
                    """, (movie_id, show_date, show_time.time(), room))

    conn.commit()
    conn.close()

def parse_response_text(text):
    """
    將返回的 text 轉換為結構化的 JSON。
    """
    try:
        # 嘗試直接將文本解析為 JSON
        result = json.loads(text)
        print("Parsed JSON successfully:", result)
        return result
    except json.JSONDecodeError:
        print("Text is not valid JSON, trying regex...")
    # 提取 JSON 區域
    json_part = re.search(r'\[.*?\]', text, re.DOTALL)
    if not json_part:
        print("No JSON-like content found")
        return None

    # 匹配電影資料
    matches = re.findall(
        r'"movie":\s*"(.*?)",\s*"date":\s*(null|"[\d-]+"),\s*"recent":\s*(true|false)',
        json_part.group(0)
    )

    # 將結果轉換為結構化資料
    result = []
    for match in matches:
        result.append({
            "movie": match[0],
            "date": None if match[1] == "null" else match[1].strip('"'),
            "recent": match[2].lower() == "true"
        })

    return result

def fetch_movie_source():
    global movie_source, id_to_name
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id, name, src, duration AS time FROM movies")
    movies = cursor.fetchall()  # 获取查询结果
    conn.close()

    # 将数据封装成字典，以电影名称为键
    movie_source = {movie['name']: movie for movie in movies}
    id_to_name = {movie['id']: movie['name'] for movie in movies}
    print("Loaded movie_source:", movie_source)

def get_movie_id(movie_name):
    global movie_source  # 声明使用全局变量
    if not movie_source:  # 如果 movie_source 为空
        fetch_movie_source()
    if movie_name in movie_source:
        return movie_source[movie_name]['id']  # 使用字典键访问 id
    else:
        return None  # 如果电影名称不存在，返回 None
    
def format_showtimes(showtimes):
    global id_to_name
    formatted_result = []
    for show in showtimes:
        # 转换 show_time
        if isinstance(show["show_time"], timedelta):
            # 将 timedelta 转换为 "HH:MM" 格式
            total_seconds = int(show["show_time"].total_seconds())
            hours, remainder = divmod(total_seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            show_time_str = f"{hours:02}:{minutes:02}"
        else:
            # 如果是 datetime.time 类型，直接格式化
            show_time_str = show["show_time"].strftime("%H:%M:%S")
        id=show["movie_id"]
        movie_name=id_to_name[id]
        # 构建格式化后的字典
        formatted_result.append({
            "movie_name": movie_name,
            "show_date": show["show_date"].strftime("%Y-%m-%d"),
            "show_time": show_time_str,
            "room": show["room"]
        })
    
    # 返回格式化后的 JSON 字符串
    return formatted_result

def generate_random_username(length=8):
    # 使用字母和數字生成隨機名稱
    characters = string.ascii_letters + string.digits
    username = ''.join(random.choice(characters) for _ in range(length))
    return username

def get_showtime(movie_id, date, recent):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    if date is None and recent:
        # 如果日期为空且 recent 为真，返回最近的场次
        cursor.execute("SELECT * FROM showtimes WHERE movie_id=%s AND show_date >= CURDATE() ORDER BY show_date, show_time LIMIT 3",(movie_id,))
    else:
        cursor.execute("SELECT * FROM showtimes WHERE movie_id=%s AND show_date=%s", (movie_id, date))
    showtimes = cursor.fetchall()
    conn.close()
    return format_showtimes(showtimes)

def ask_more_information(field_name):
    prompts = {
        "movie": "請問您想訂哪一部電影？",
        "date": "請問您想訂哪一天的票？請提供日期（格式：YYYY-MM-DD）。",
        "time": "請問您想訂哪個場次？請提供時間（格式：HH:MM:SS）。",
        "seats": "請問您需要多少個座位？",
    }
    return prompts.get(field_name, "缺少必要信息，請提供。")

#new for booking
def parse_response_text_forBooking(text):
    """
    將返回的 text 轉換為結構化的 JSON。
    """
    try:
        # 嘗試直接將文本解析為 JSON
        result = json.loads(text)
        print("Parsed JSON successfully:", result)
        return result
    except json.JSONDecodeError:
        print("Text is not valid JSON, trying regex...")
    # 提取 JSON 區域
    json_part = re.search(r'\[.*?\]', text, re.DOTALL)
    if not json_part:
        print("No JSON-like content found")
        return None

    # 匹配電影資料
    matches = re.findall(
        r'"movie":\s*(?:"(.*?)"|null),\s*"date":\s*(?:"([\d-]+)"|null),\s*"time":\s*(?:"(.*?)"|null),\s*"seats":\s*(\d+|null),\s*"user_name":\s*(?:"(.*?)"|null)',
        json_part.group(0)
    )

    if not matches:
        print("No matches found in the JSON content")
        return None

    # 將結果轉換為結構化資料
    result = []
    for match in matches:
        result.append({
            "movie": None if match[0] in (None, "null", "") else match[0],
            "date": None if match[1] in (None, "null", "") else match[1].strip('"'),
            "time": None if match[2] in (None, "null", "") else match[2],
            "seats":  None if match[3] in (None, "null", "") else int(match[3]),
            "user_name": generate_random_username() if match[4] in (None, "null", "") else match[4],
        })

    return result

#new for booking
def book_tickets(movie_id, user_name, reservation_date, reservation_time, seats):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        # Step 1: 查詢場次資訊
        cursor.execute(
            "SELECT * FROM showtimes WHERE movie_id = %s AND show_date = %s AND show_time = %s",
            (movie_id, reservation_date, reservation_time)
        )
        showtime = cursor.fetchone()

        if not showtime:
            return {"error": "指定的場次不存在！"}
        
        # 假設每個場次初始座位數為 100，這裡可以根據實際需求修改。
        max_seats = 32
        # 計算已預訂座位數
        cursor.execute(
            """
            SELECT COALESCE(SUM(LENGTH(seats) - LENGTH(REPLACE(seats, ',', '')) + 1), 0) AS reserved_seats 
            FROM reservations 
            WHERE movie_id = %s AND reservation_date = %s AND reservation_time = %s""", 
            (movie_id, reservation_date, reservation_time)
        )
        result = cursor.fetchone()
        reserved_seats = int(result["reserved_seats"])
        print(f"Reserved seats: {reserved_seats}")
        # reserved_seats = int(result["reserved_seats"]) if result["reserved_seats"] else 0
        available_seats = max_seats - reserved_seats

        seats = int(seats)  # 確保 seats 是整數
        seats_list = [str(i) for i in range(1, seats + 1)]  # 生成座位號列表
        if seats > available_seats:
            return {"error": f"場次剩餘座位不足，目前剩餘：{available_seats} 個座位。"}
        
        # Step 2: 插入到 reservations 表
        cursor.execute(
            "INSERT INTO reservations (movie_id, user_name, reservation_date, reservation_time, seats, tickets) VALUES (%s, %s, %s, %s, %s, %s)",
            (movie_id, user_name, reservation_date, reservation_time,  ",".join(seats_list), seats)
        )

        # 提交事務
        conn.commit()
        conn.close()
        return {"success": "訂票成功！"}

    except Exception as e:
        conn.rollback()  # 發生錯誤時回滾
        return {"error": f"訂票失敗：{e}"}

    finally:
        conn.close()

@app.route("/api/movie/<int:movie_id>/showtimes", methods=["GET"])
def get_movie_showtimes(movie_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    # 获取请求中的日期参数
    date_param = request.args.get("date", None)
    if date_param is None:
        date = datetime.now().date()
    else:
        try:
            date = datetime.strptime(date_param, "%Y-%m-%d").date()
        except ValueError:
            return jsonify({"error": "Invalid date format, expected YYYY-MM-DD"}), 400


    print(f"Received date_param: {date_param}")



    cursor.execute("""
    SELECT show_date, show_time, room
    FROM showtimes
    WHERE movie_id = %s AND show_date = %s
    ORDER BY show_time
    """, (movie_id, date))
    showtimes = cursor.fetchall()
    print(f"Querying showtimes for movie_id: {movie_id}, date: {date}")


    conn.close()
    grouped_showtimes = {}
    for show in showtimes:
        room = show["room"]
        if room not in grouped_showtimes:
            grouped_showtimes[room] = []

        # 解析 show_time
        if isinstance(show["show_time"], str):
            # 如果是字符串，解析为时间对象
            show_time = datetime.strptime(show["show_time"], "%H:%M:%S").time()
        elif isinstance(show["show_time"], timedelta):
            # 如果是 timedelta，手动计算小时和分钟
            total_seconds = show["show_time"].total_seconds()
            hours = int(total_seconds // 3600)
            minutes = int((total_seconds % 3600) // 60)
            show_time = f"{hours:02}:{minutes:02}"
        else:
            # 如果是时间对象，直接使用
            show_time = show["show_time"].strftime("%H:%M")

        grouped_showtimes[room].append(show_time)

    return jsonify({
        "movie_id": movie_id,
        "date": str(date),
        "showtimes": grouped_showtimes
    })



@app.route('/reservation/api', methods=['POST'])
def create_reservation():
    data = request.json  
    # 打印接收到的 JSON 数据
    print("Received data:", data)
    conn = get_db_connection()
    cursor = conn.cursor()

    # 將 seat 列表轉換為逗號分隔的字符串
    seats = ",".join(data['seat']) if isinstance(data['seat'], list) else data['seat']

    # 插入數據到資料庫
    cursor.execute(
        "INSERT INTO reservations (movie_id, user_name, reservation_date, reservation_time, seats, tickets) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (data['movie_id'], data['user_name'], data['date'], data['time'], seats, data['ticket'])
    )
    conn.commit()
    conn.close()
    return jsonify({"success": True})  # 返回成功響應

@app.route('/reservation/api', methods=['GET'])
def get_reservations():
    # 打印所有请求参数
    print("Received args:", request.args)

    # 获取参数
    user_name = request.args.get('user_name')
    movie_id = request.args.get('movie_id')
    date = request.args.get('reservation_date')
    time = request.args.get('reservation_time')
    

    # 参数校验
    if not (user_name or (movie_id and date and time)):
        return jsonify({"error": "Missing required parameters"}), 400

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # 动态构造查询语句
        query = "SELECT * FROM reservations WHERE 1=1"
        params = []

        if user_name:
            query += " AND user_name = %s"
            params.append(user_name)
        if movie_id:
            query += " AND movie_id = %s"
            params.append(movie_id)
        if date:
            query += " AND reservation_date = %s"
            params.append(date)
        if time:
            query += " AND reservation_time = %s"
            params.append(time)

        # 打印查询语句和参数
        print("SQL Query:", query)
        print("Parameters:", params)

        # 执行查询
        cursor.execute(query, params)
        reservations = cursor.fetchall()

        # 对 timedelta 类型数据进行处理
        for reservation in reservations:
            if isinstance(reservation.get('reservation_time'), timedelta):
                # 将 timedelta 转换为字符串格式（如 'HH:MM:SS'）
                total_seconds = int(reservation['reservation_time'].total_seconds())
                hours, remainder = divmod(total_seconds, 3600)
                minutes, seconds = divmod(remainder, 60)
                reservation['reservation_time'] = f"{hours:02}:{minutes:02}:{seconds:02}"

        conn.close()
        return jsonify(reservations)
    except Exception as e:
        print("Error:", e)  # 打印错误信息
        return jsonify({"error": str(e)}), 500

@app.route('/reservation/api', methods=['DELETE'])
def delete_reservation():
    # 获取查询参数中的 reservationId
    reservation_id = request.args.get("id")

    # 如果 reservationId 缺失，返回错误
    if not reservation_id:
        return jsonify({"error": "Missing reservation ID"}), 400

    # 解析请求体中的 JSON 数据
    data = request.get_json()
    reason = data.get("reason") if data else None  # 获取删除原因（可选）

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        # 执行删除操作
        cursor.execute("DELETE FROM reservations WHERE id = %s", (reservation_id,))
        conn.commit()

        # 检查是否真的删除了记录
        if cursor.rowcount == 0:
            return jsonify({"error": "Reservation not found"}), 404

        # 可选：记录删除原因到日志或数据库（如有需要）
        if reason:
            print(f"Reservation {reservation_id} deleted. Reason: {reason}")

        conn.close()
        return jsonify({"success": True, "deleted_id": reservation_id}), 200
    except Exception as e:
        print("Error:", e)  # 打印错误日志
        return jsonify({"error": str(e)}), 500
    
@app.route("/callback", methods=['POST'])
def callback():
    # get X-Line-Signature header value
    signature = request.headers['X-Line-Signature']
    # get request body as text
    body = request.get_data(as_text=True)
    app.logger.info("Request body: " + body)

    # parse webhook body
    try:
        handler.handle(body, signature)
    except InvalidSignatureError:
        abort(400)
    return 'OK'

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/reservation")
def reservation():
    return render_template("reservation.html")

@app.route("/gemini")
def gemini():
    return render_template("gemini.html")

book_state=False
reservation_json_history=""
@app.route("/call_llm", methods=["POST"])
def call_llm():
    if request.method == "POST":
        global book_state
        data = request.form
        print(data)           
        to_keyword = ""
        if len(scenario_chat.history)>0:
            to_keyword = data["message"]
        else:
            to_keyword = role_scenario + data["message"]
        try:
            result=scenario_chat.send_message(to_keyword)
        except Exception as e:
            print(e)
            return "這不是我能回答的"
        scenario=result.text.replace("\n", "")
        if scenario == "Search" and book_state==False:
            if len(searchkey_chat.history)>0:
                to_se = data["message"]
            else:
                to_se = role_searchkey + data["message"]
            try:
                result=searchkey_chat.send_message(to_se)
            except Exception as e:
                print(e)
                return "這不是我能回答的"
            text_json=result.text.replace("\n", "")
            real_json=parse_response_text(text_json)
            print(real_json)
            ###開始正式查詢
            all_result=[]
            for i in real_json:
                movie_name=i["movie"]
                print(movie_name)
                id=get_movie_id(movie_name)
                result=get_showtime(id, i["date"], i["recent"])
                all_result.append(result)
            if len(recommendation_chat.history)>0:
                to_re = "提出的問題:"+data["message"]+"，官方回應資料:"+str(all_result)
            else:
                to_re = role_recommend +"，提出的問題:"+data["message"]+"，官方回應資料:"+str(all_result)
            try:
                result=recommendation_chat.send_message(to_re)
            except Exception as e:
                print(e)
                return "這不是我能回答的"
#-----------------booking-------------------
        elif scenario=="Booking" or book_state==True:      
            global reservation_json_history
            if book_state==False: 
                book_state=True                    
            # Step 1: 確定輸入訊息
            if len(bookingkey_chat.history) > 0:
                to_se = data["message"]+str(reservation_json_history)
            else:
                
                to_se = role_bookingkey + data["message"]+str(reservation_json_history)
                
            try:
                # 解析用戶輸入，提取訂票需求
                result = bookingkey_chat.send_message(to_se)
            except Exception as e:
                print(e)
                return "這不是我能回答的"

            # 將返回的文字轉為結構化資料
            text_json = result.text.replace("\n", "")
            booking_request = parse_response_text_forBooking(text_json)
            print("解析的訂票需求：", booking_request)

            if booking_request:
                reservation_json_history = booking_request

            # Step 2: 檢測是否有缺失字段
            for i in booking_request:
                missing_fields = []
                if not i.get("movie"):
                    missing_fields.append("movie")
                if not i.get("date"):
                    missing_fields.append("date")
                if not i.get("time"):
                    missing_fields.append("time")
                if not i.get("seats"):
                    missing_fields.append("seats")
                
                if missing_fields:
                # 生成提示並返回給用戶
                    prompts = {
                        "movie": "請問您想訂哪一部電影？",
                        "date": "想要看哪一天的呢？",
                        "time": "想訂幾點的呢？",
                        "seats": "請問您需要多少個座位？"
                    }
                    missing_prompt = [prompts[field] for field in missing_fields]
                    return "\n".join(missing_prompt)
            
            # Step 2: 確認訂票資訊
            all_result = []
            for i in booking_request:
                movie_name = i["movie"]
                date = i["date"]
                time = i["time"]  # 場次時間
                seats = i["seats"]  if "seats" in i else "1" # 預設 1 個座位
                user_name = i["user_name"] if "user_name" in i else "None"
                if date==None or time==None or movie_name==None or seats==None:
                    all_result.append({"error": "缺少必要參數"})
                    continue


                # 查詢電影 ID
                movie_id = get_movie_id(movie_name)
                if not movie_id:
                    all_result.append({"error": f"找不到電影：{movie_name}"})
                    print(f"找不到電影：{movie_name}")
                    continue
                print(f"電影 ID: {movie_id}")

                # Step 3: 訂票邏輯
                booking_result = book_tickets(
                    movie_id=movie_id,
                    user_name=user_name,
                    reservation_date=date,
                    reservation_time=time,
                    seats=seats,
                )
                book_state=False
                reservation_json_history.clear()
                all_result.append(booking_result)

            # Step 4: 回傳結果
            if booking_result.get("success"):
                return "訂票成功！"
            else:
                return "很抱歉，系統出現錯誤，訂票失敗！"
        
        elif scenario=="Recommend" and book_state==False:
            if len(recommendation_chat.history)>0:
                to_re = data["message"]
            else:
                to_re = role_recommend + data["message"]
            try:
                result=recommendation_chat.send_message(to_re)
            except Exception as e:
                print(e)
                return "這不是我能回答的"
        # else:
        #     result=keyword_chat.send_message(to_llm)
        return result.text.replace("\n", "")

clean_up_showtimes()
generate_showtimes()
# --------------- Handle Text Message --------------- #
@handler.add(MessageEvent, message=TextMessageContent)
def handle_text_message(event):
    text = event.message.text  # 獲取使用者發送的文字訊息
    print(f"Received text message: {text}")

    global book_state
    global reservation_json_history
    global user_language  # 儲存使用者語言的全域變數

    try:
        # 使用 Azure 翻譯服務檢測語言並翻譯文字
        translated_text= azure_translate(text)
        language_code = detect_language(text)
        user_language = language_code  # 儲存使用者語言
        print(f"Translated text: {translated_text}, Detected language code: {language_code}")

        # 如果是訂票相關的訊息，進行處理
        if book_state or "訂票" in text or "我要訂" in text:
            # 新增訂票邏輯

            if book_state:
                input_message = translated_text + str(reservation_json_history)
            else:
                input_message = role_bookingkey + translated_text

            # 呼叫已有的訂票處理邏輯
            result = bookingkey_chat.send_message(input_message)
            booking_request = parse_response_text_forBooking(result.text.replace("\n", ""))
            print("Parsed booking request:", booking_request)

            if booking_request:
                reservation_json_history = booking_request

            all_result = []
            for req in booking_request:
                movie_name = req.get("movie")
                date = req.get("date")
                time = req.get("time")
                seats = req.get("seats", 1)
                user_name = req.get("user_name", "User")

                if not all([movie_name, date, time, seats]):
                    all_result.append("缺少必要的訂票資訊！")
                    continue

                movie_id = get_movie_id(movie_name)
                if not movie_id:
                    all_result.append(f"找不到電影：{movie_name}")
                    continue

                booking_result = book_tickets(
                    movie_id=movie_id,
                    user_name=user_name,
                    reservation_date=date,
                    reservation_time=time,
                    seats=seats
                )
                all_result.append(booking_result.get("success", booking_result.get("error", "未知錯誤")))

            # 回傳訂票結果
            if all_result:
                reply_text = "\n".join(all_result)
            else:
                reply_text = "無法完成訂票，請稍後再試。"
        else:
            # 非訂票相關訊息，直接回應
            reply_text = f"請輸入您想要訂票的資訊，或者是想要查詢的內容。"

        # 翻譯回用戶的語言
        reply_text = azure_translate_to(reply_text, user_language)
        
        print('\n',reply_text)

    except Exception as e:
        print(f"Error in handle_text_message: {e}")
        reply_text = "很抱歉，處理您的請求時發生錯誤！"

    # 回覆使用者訊息
    with ApiClient(configuration) as api_client:
        line_bot_api = MessagingApi(api_client)
        line_bot_api.reply_message_with_http_info(
            ReplyMessageRequest(
                reply_token=event.reply_token,
                messages=[TextMessage(text=reply_text)]
            )
        )

def azure_translate(user_input):    
    try:  # 偵測使用者輸入的語言，儲存起來
        # 設定目標語言
        target_languages = [detect_language(user_input)]  # 支援簡體中文和英文的回覆
        input_text_elements = [user_input]

        # 翻譯後的結果
        response = text_translator.translate(
            body=input_text_elements, to_language=target_languages
        )

        translation = response[0] if response else None
        result = translation.translations[0].text
        print('\n',result,'\n')
        return result
    
    except HttpResponseError as exception:
        if exception.error is not None:
            print(f"Error Code: {exception.error.code}")
            print(f"Message: {exception.error.message}")
        raise

    except Exception as exception:
        print(f"Error: {exception}")
        raise

def azure_translate_to(text, target_language):
    try:
        response = text_translator.translate(
            body=[text], to_language=[target_language]
        )
        if response and response[0].translations:
            return response[0].translations[0].text
        else:
            return text
        
    except Exception as e:
        print(f"Error in azure_translate_to: {e}")
        return text

def detect_language(user_input):
    try:
        # 使用 Azure 翻譯服務偵測語言
        input_text_elements = [user_input]
        response = text_translator.translate(
            body=input_text_elements, to_language=["en"]  # 偵測語言不需要實際翻譯
        )

        if response and response[0].detected_language.language:
            return response[0].detected_language.language  # 回傳語言代碼
        else:
            return "unknown"

    except HttpResponseError as exception:
        print(f"Error Code: {exception.error.code}")
        print(f"Message: {exception.error.message}")
        return "error"

    except Exception as exception:
        print(f"Error: {exception}")
        return "error"
    
@handler.add(MessageEvent, message=ImageMessageContent)
def message_image(event):

    with ApiClient(configuration) as api_client:
        line_bot_blob_api = MessagingApiBlob(api_client)
        message_content = line_bot_blob_api.get_message_content(
            message_id=event.message.id
        )
        with tempfile.NamedTemporaryFile(
            dir=UPLOAD_FOLDER, prefix="", delete=False
        ) as tf:
            tf.write(message_content)
            tempfile_path = tf.name

    original_file_name = os.path.basename(tempfile_path)

    # 儲存圖片到目錄
    global uploaded_images
    if 'uploaded_images' not in globals():
        uploaded_images = []

    image_path = UPLOAD_FOLDER + "/" + original_file_name
    uploaded_images.append(image_path)
    os.replace(tempfile_path, image_path)

    # 改為動態處理多張圖片
    try:
        inputs = ["分析圖片中的文字，並保留分析完的結果，其他的說明文字不要呈現"]
        for image_path in uploaded_images:
            upload_image = Image.open(image_path)
            inputs.append(upload_image)

        response = llm.generate_content(inputs)
         # 移除不需要的提示文字
        # movie_name = response.text.replace("圖片上的文字是", "").strip()
        finish_message = f"這部電影的名稱是: {response.text}"
    except Exception as e:
        print(f"Error in image processing: {e}")
        finish_message = "處理圖片時發生錯誤，請稍後再試。"

    with ApiClient(configuration) as api_client:
        line_bot_api = MessagingApi(api_client)
        line_bot_api.reply_message_with_http_info(
            ReplyMessageRequest(
                reply_token=event.reply_token,
                messages=[TextMessage(text=finish_message)],
            )
        )

def gemini_llm_sdk(user_input):
    try:
        inputs = [user_input]
        if 'uploaded_images' in globals() and uploaded_images:
            for image_path in uploaded_images:
                upload_image = Image.Image.open(image_path)
                inputs.append(upload_image)

        response = llm.generate_content(inputs)
        print(f"Question: {user_input}")
        print(f"Answer: {response.text}")
        return response.text
    except Exception as e:
        print(e)
        return "皆麽奈夫人故障中。"
def process_audio_to_text(audio_content, file_path):
    """將音訊轉換為文字的邏輯"""
    # 將音訊儲存為 .m4a 檔案
    with open(file_path, 'wb') as fd:
        for chunk in audio_content.iter_content():
            fd.write(chunk)

    # 進行語音轉文字處理
    r = sr.Recognizer()
    AudioSegment.converter =r"static\audio"  # 輸入自己的ffmpeg.exe路徑
    sound = AudioSegment.from_file_using_temporary_files(file_path)
    
    # 將音訊轉換為 .wav 格式
    wav_path = os.path.splitext(file_path)[0] + '.wav'
    sound.export(wav_path, format="wav")

    # 使用語音識別
    with sr.AudioFile(wav_path) as source:
        audio = r.record(source)
    text = r.recognize_google(audio, language='zh-Hant')  # 設定語言為中文

    return text

@handler.add(MessageEvent, message=AudioMessageContent) 
def message_audio(event):
    """處理使用者發送的語音訊息並回傳轉換後的文字"""
    message = []
    
    if event.message.type == 'audio':
        # 設定音訊檔案儲存路徑
        file_path = './static/sound.m4a'
        
        # 下載語音檔案
        audio_content = line_bot_api.get_message_content(event.message.id)
        
        # 語音轉文字
        text = process_audio_to_text(audio_content, file_path)
        
        # 回傳轉換後的文字訊息
        finish_message = text  # 設定回覆的訊息為轉換後的文字

        # 使用 ApiClient 和 MessagingApi 回覆訊息
        with ApiClient(configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            line_bot_api.reply_message_with_http_info(
                ReplyMessageRequest(
                    reply_token=event.reply_token,
                    messages=[TextMessage(text=finish_message)],
                )
            )
if __name__ == "__main__":
    clean_up_showtimes()
    generate_showtimes()
    app.run()