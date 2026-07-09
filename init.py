import os
import sqlite3
from flask import Flask, render_template_string, request, redirect, url_for, session, flash
app = Flask(__name__)
app.secret_key = 'super_secret_key_store'
DB_PATH = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'datastore.db')


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def log_behavior(user_id, action_type, target_id):
    conn = get_db_connection()
    conn.execute('INSERT INTO behaviors (user_id, action_type, target_id) VALUES (?, ?, ?)',
                 (user_id, action_type, str(target_id)))
    conn.commit()
    conn.close()


HTML_BASE = '''
<!DOCTYPE html>
<html lang="vi">
<head>
    <meta charset="UTF-8">
    <title>Cửa Hàng Trực Tuyến</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 0; padding: 0; background-color: #f5f5f5; color: #333; }
        header { background-color: #fff; padding: 15px 40px; display: flex; justify-content: space-between; align-items: center; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }
        .logo { font-size: 24px; font-weight: bold; color: #007bff; text-decoration: none; }
        .nav-links a { margin-left: 20px; text-decoration: none; color: #333; font-weight: 500; }
        .nav-links a:hover { color: #007bff; }
        .search-bar { display: flex; }
        .search-bar input { padding: 8px 12px; border: 1px solid #ccc; border-right: none; outline: none; width: 250px; }
        .search-bar button { padding: 8px 15px; background: #007bff; color: white; border: none; cursor: pointer; }
        .container { max-width: 1200px; margin: 30px auto; padding: 0 20px; }
        .product-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 20px; }
        .product-card { background: #fff; padding: 20px; text-align: center; transition: transform 0.2s, box-shadow 0.2s; cursor: pointer; }
        .product-card:hover { transform: translateY(-5px); box-shadow: 0 10px 20px rgba(0,0,0,0.1); }
        .product-card img { max-width: 100%; height: auto; }
        .product-price { color: #dc3545; font-size: 18px; font-weight: bold; margin: 10px 0; }
        .btn-add { background: #007bff; color: white; border: none; padding: 10px; width: 100%; cursor: pointer; font-size: 14px; }
        .btn-add:hover { background: #0056b3; }
        .alert { padding: 10px; background: #d4edda; color: #155724; margin-bottom: 20px; text-align: center; }
        .form-container { background: #fff; padding: 30px; max-width: 400px; margin: 50px auto; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
        .form-container input { width: 100%; padding: 10px; margin: 10px 0; border: 1px solid #ddd; box-sizing: border-box; }
        .form-container button { width: 100%; padding: 10px; background: #007bff; color: white; border: none; font-size: 16px; cursor: pointer; }
    </style>
</head>
<body>
    <header>
        <a href="/" class="logo">ShopOnline</a>
        <div class="search-bar">
            <form action="/" method="GET" style="display:flex;">
                <input type="text" name="q" placeholder="Tìm kiếm sản phẩm..." value="{{ request.args.get('q', '') }}">
                <button type="submit">🔍</button>
            </form>
        </div>
        <div class="nav-links">
            {% if session.get('user_id') %}
                <span>Xin chào, {{ session.get('username') }}</span>
                {% if session.get('role') == 'admin' %}
                    <a href="/admin" style="color: #dc3545; font-weight: bold;">⚙️ Quản trị</a>
                {% endif %}
                <a href="/cart">🛒 Giỏ hàng</a>
                <a href="/logout">Đăng xuất</a>
            {% else %}
                <a href="/login">Đăng nhập</a>
            {% endif %}
        </div>
    </header>
    <div class="container">
        {% with messages = get_flashed_messages() %}
          {% if messages %}
            {% for message in messages %}
              <div class="alert">{{ message }}</div>
            {% endfor %}
          {% endif %}
        {% endwith %}

        {% block content %}{% endblock %}
    </div>
</body>
</html>
'''


