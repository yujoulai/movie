from flask import Flask, render_template, jsonify, url_for 
from flask import request
from configparser import ConfigParser
import google.generativeai as genai
import mysql.connector
from datetime import datetime, timedelta,time

import random

app = Flask(__name__, static_folder='static')

#要連線azure資料庫(需額外下載ssl憑證 有附在資料夾中)
def get_db_connection():
    conn = mysql.connector.connect(
        host="access-for-sql.mysql.database.azure.com",
        user="guest",
        password="MYSQLmysql/",
        database="movie_db",
        ssl_ca=r"C:\Users\ll092\Downloads\DigiCertGlobalRootCA.crt.pem" #需更改為自己放置的檔案路徑
    )
    return conn

#要連線自己本機的mysql資料庫
# def get_db_connection():
#     conn = mysql.connector.connect(
#         host="access-for-sql.mysql.database.azure.com",
#         user="guest",
#         password="MYSQLmysql/",
#         database="movie_db",
#         ssl_ca=r"C:\Users\ll092\Downloads\DigiCertGlobalRootCA.crt.pem"
#     )
#     return conn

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




clean_up_showtimes()
generate_showtimes()

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/reservation")
def reservation():
    return render_template("reservation.html")

if __name__ == "__main__":
    app.run(debug=True)