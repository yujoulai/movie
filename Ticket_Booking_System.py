# 訂票系統
import sys
import configparser

import requests
import configparser
import urllib.request
import mysql.connector as pymysql

from flask import Flask, request, abort, render_template, url_for
import json, time

from linebot.v3 import (
    WebhookHandler
)
from linebot.v3.exceptions import (
    InvalidSignatureError
)
from linebot.v3.webhooks import (
    MessageEvent,
    TextMessageContent,
)
from linebot.v3.messaging import (
    Configuration,
    ApiClient,
    MessagingApi,
    ReplyMessageRequest,
    TextMessage
)

#Config Parser
config = configparser.ConfigParser()
config.read('config.ini')

app = Flask(__name__)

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

@handler.add(MessageEvent, message=TextMessageContent)
def message_text(event):
    reply_text = ""
    lines = event.message.text.splitlines()
    input_parser = [word for line in lines for word in line.split()]

    if input_parser[0] == "查詢電影院":
        lat, lng = get_latitude_longtitude(input_parser[1])     #經緯度
        cinemas = find_nearby_cinemas(lat, lng)                 #附近的電影院
        reply_text = "附近的電影院有：\n"
        for cinema in cinemas:
            reply_text += f"{cinema['name']} ({cinema['vicinity']})\n"
    elif input_parser[0] == "查詢剩餘座位":
        conn = pymysql.connect(
            host=config['DB']['HOST'],
            user=config['DB']['USER'],
            password=config['DB']['PASSWORD'],
            database=config['DB']['DATABASE']
        )
        remaining_seats = query_remaining_seats(conn, input_parser[1], input_parser[2])
        reply_text = f"剩餘座位數：{remaining_seats}"
    elif input_parser[0] == "訂票":
        conn = pymysql.connect(
            host=config['DB']['HOST'],
            user=config['DB']['USER'],
            password=config['DB']['PASSWORD'],
            database=config['DB']['DATABASE']
        )
        booking_id = book_ticket(conn, input_parser[1], input_parser[2], input_parser[3])
        # reply_text = f"訂票成功！訂票編號：{booking_id}"
        ### 還沒寫 ###

    with ApiClient(configuration) as api_client:
        line_bot_api = MessagingApi(api_client)
        line_bot_api.reply_message_with_http_info(
            ReplyMessageRequest(
                reply_token=event.reply_token,
                messages=[TextMessage(text=event.message.text)]
            )
        )

# 查詢經緯度
def get_latitude_longtitude(address):
    # decode url
    address = urllib.request.quote(address)
    google_api_key = config['Google']['GOOGLE_API_KEY']
    url = "https://maps.googleapis.com/maps/api/geocode/json?address=" + address + '&key=' + google_api_key
    
    while True:
        res = requests.get(url)
        js = json.loads(res.text)

        if js["status"] != "OVER_QUERY_LIMIT":
            time.sleep(1)
            break

    result = js["results"][0]["geometry"]["location"]
    lat = result["lat"]
    lng = result["lng"]
    print(lat,lng)
    return lat, lng


# 查詢剩餘座位 還沒好
# DG 好像要再加上一個剩餘座位數的欄位之類的欸
def query_remaining_seats(conn, cinema_id, movie_id):    
    cursor = conn.cursor()
    query = "SELECT remaining_seats FROM screenings WHERE cinema_id = %s AND movie_id = %s"
    cursor.execute(query, (cinema_id, movie_id))
    result = cursor.fetchone()
    conn.close()
    return result[0] if result else None

# 訂票 還沒好
def book_ticket(conn, user_id, screening_id, seat_number):
    cursor = conn.cursor()
    query = "INSERT INTO bookings (user_id, screening_id, seat_number) VALUES (%s, %s, %s)"
    cursor.execute(query, (user_id, screening_id, seat_number))
    conn.commit()
    conn.close()
    return cursor.lastrowid

# 找尋附近的電影院 可能還沒好
def find_nearby_cinemas(user_location):
    # 使用Google Places API或其他地理位置API來查詢附近的電影院
    api_key = config['Google']['GOOGLE_API_KEY']    
    url = f"https://maps.googleapis.com/maps/api/place/nearbysearch/json?location={user_location}&radius=5000&type=movie_theater&key={api_key}"
    response = requests.get(url)
    cinemas = response.json().get('results', [])
    return cinemas

if __name__ == "__main__":
    app.run()