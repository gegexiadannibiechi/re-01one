from flask import Flask, render_template, request
import psycopg2
app = Flask(__name__)
DB_CONFIG = {
    "host": "localhost",
    "port": "54321",
    "dbname": "kingbase",
    "user": "system",
    "password": "jklll"
}
def query_orders_by_id_card(id_card):
    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()
    sql = """
        SELECT order_id, id_card, hotel_id, house_id, pname, phone, must_money, order_time
        FROM "order"
        WHERE id_card = %s
        ORDER BY order_time DESC;
    """
    cur.execute(sql, (id_card,))
    rows = cur.fetchall()

    orders = []
    for row in rows:
        order = {
            "order_id": row[0],
            "id_card": row[1],
            "hotel_id": row[2],
            "house_id": row[3],
            "pname": row[4],
            "phone": row[5],
            "must_money": f"¥{row[6]:.2f}",
            "order_time": row[7].strftime("%Y-%m-%d %H:%M:%S")
        }
        orders.append(order)
    cur.close()
    conn.close()
    return orders
@app.route('/')
def index():
    return render_template('index.html')
@app.route('/search', methods=['POST'])
def search():
    # 从表单获取身份证号
    id_card = request.form.get('id_card', '').strip()
    orders = query_orders_by_id_card(id_card)
    return render_template('result.html', id_card=id_card, orders=orders)
if __name__ == '__main__':
    # 启动 Flask 开发服务器
    app.run(debug=True)