import os
import sqlite3, random
import csv, io
import base64
import time
import uuid
from flask import Flask, render_template_string, request, redirect, url_for, session, flash, Response
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = 'super_secret_key_store'
DB_PATH = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'datastore.db')
UPLOAD_FOLDER = os.path.join(app.root_path, 'static', 'uploads')
UPLOAD_URL_PREFIX = '/static/uploads'
CATEGORY_LABELS = {
    'san-pham-moi': 'Sản phẩm mới',
    'sale': 'Sale',
    'dien-thoai': 'Điện thoại',
    'may-tinh': 'Máy tính',
    'tai-nghe': 'Tai nghe',
}

ORDER_STATUSES = ('Đang xử lý', 'Đang giao', 'Đã hoàn thành', 'Đã hủy')
REPUTATION_DELTA_BY_STATUS = {
    'Đã hoàn thành': 5,
    'Đã hủy': -10
}


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def log_behavior(user_id, action_type, target_id):
    conn = None
    try:
        conn = get_db_connection()
        conn.execute('INSERT INTO behaviors (user_id, action_type, target_id, duration) VALUES (?, ?, ?, ?)',
                     (user_id, action_type, str(target_id), 0))
        conn.commit()
    except sqlite3.OperationalError as e:
        print("Không thể ghi lịch sử tương tác:", e)
    finally:
        if conn:
            conn.close()


def save_base64_upload(image_base64, prefix, name=''):
    header, encoded = image_base64.split(",", 1)
    image_data = base64.b64decode(encoded)

    os.makedirs(UPLOAD_FOLDER, exist_ok=True)

    safe_name = secure_filename(name) or 'image'
    filename = f"{prefix}_{int(time.time())}_{uuid.uuid4().hex[:8]}_{safe_name}.jpg"
    filepath = os.path.join(UPLOAD_FOLDER, filename)

    with open(filepath, "wb") as f:
        f.write(image_data)

    return f"{UPLOAD_URL_PREFIX}/{filename}"


def category_label(value):
    if value is None:
        return ''
    key = str(value).strip()
    return CATEGORY_LABELS.get(key, key)


def get_current_user_id(conn):
    user_id = session.get('user_id')
    username = session.get('username')
    user = None

    if user_id:
        user = conn.execute('SELECT id, username FROM users WHERE id = ?', (user_id,)).fetchone()

    if username and (not user or user['username'] != username):
        user = conn.execute('SELECT id, username FROM users WHERE username = ?', (username,)).fetchone()

    if user:
        session['user_id'] = user['id']
        session['username'] = user['username']
        return user['id']

    return None


def apply_order_status_change(conn, order, new_status):
    if not order or new_status not in ORDER_STATUSES:
        return False

    old_delta = order['reputation_delta'] if 'reputation_delta' in order.keys() else 0
    new_delta = REPUTATION_DELTA_BY_STATUS.get(new_status, 0)
    delta_change = new_delta - (old_delta or 0)

    if delta_change and order['user_id']:
        conn.execute(
            'UPDATE users SET reputation_score = COALESCE(reputation_score, 100) + ? WHERE id = ?',
            (delta_change, order['user_id'])
        )

    if new_status == 'Đã hủy' and old_delta != REPUTATION_DELTA_BY_STATUS['Đã hủy']:
        conn.execute(
            'INSERT INTO user_warnings (user_id, reason) VALUES (?, ?)',
            (order['user_id'], f'Đơn {order["order_code"]} bị hủy')
        )

    conn.execute(
        'UPDATE orders SET status = ?, reputation_delta = ?, cancel_requested = 0 WHERE id = ?',
        (new_status, new_delta, order['id'])
    )
    return True


HTML_BASE = '''
<!DOCTYPE html>
<html lang="vi">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Cửa Hàng Trực Tuyến</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
        html { font-size: 16px; } 
        body { 
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; 
            margin: 0; padding: 0; background-color: #f9fafb; color: #111827; line-height: 1.5; 
        }

        /* Modern minimalist header */
        header.main-header {
            background-color: #ffffff;
            padding: 0.85rem 2rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid #e5e7eb;
            position: sticky;
            top: 0;
            z-index: 1000;
            gap: 2rem;
        }
        .header-left {
            display: flex;
            align-items: center;
            gap: 2.5rem;
        }
        .logo {
            font-size: 1.3rem;
            font-weight: 700;
            color: #111827;
            text-decoration: none;
            letter-spacing: -0.5px;
            flex-shrink: 0;
        }
        .main-nav {
            display: flex;
            align-items: center;
            gap: 1.5rem;
        }
        .nav-item {
            position: relative;
        }
        .nav-link {
            text-decoration: none;
            color: #4b5563;
            font-weight: 500;
            font-size: 0.9rem;
            padding: 0.5rem 0;
            transition: color 0.15s ease;
            display: block;
        }
        .nav-link:hover {
            color: #111827;
        }
        /* Dropdown Menu */
        .dropdown-menu {
            display: none;
            position: absolute;
            top: 100%;
            left: 0;
            background: #ffffff;
            box-shadow: 0 10px 15px -3px rgba(0, 0, 0, 0.05), 0 4px 6px -2px rgba(0, 0, 0, 0.02);
            border-radius: 6px;
            min-width: 180px;
            padding: 0.4rem 0;
            border: 1px solid #e5e7eb;
            margin-top: 0;
            z-index: 1001;
        }
        .dropdown-menu a {
            display: block;
            padding: 0.5rem 1rem;
            color: #4b5563;
            text-decoration: none;
            font-size: 0.85rem;
            font-weight: 500;
            transition: all 0.15s ease;
        }
        .dropdown-menu a:hover {
            background-color: #f3f4f6;
            color: #111827;
        }
        .nav-item:hover .dropdown-menu {
            display: block;
        }
        /* Search bar */
        .search-bar {
            flex-grow: 1;
            max-width: 400px;
            display: flex;
        }
        .search-bar input {
            width: 100%;
            padding: 0.45rem 0.75rem;
            border: 1px solid #d1d5db;
            border-right: none;
            outline: none;
            font-size: 0.875rem;
            border-radius: 6px 0 0 6px;
            font-family: inherit;
        }
        .search-bar input:focus {
            border-color: #9ca3af;
        }
        .search-bar button {
            padding: 0.45rem 1rem;
            background: #111827;
            color: #ffffff;
            border: none;
            cursor: pointer;
            font-size: 0.875rem;
            border-radius: 0 6px 6px 0;
            transition: background-color 0.15s ease;
        }
        .search-bar button:hover {
            background: #374151;
        }
        /* User links */
        .nav-links {
            display: flex;
            align-items: center;
            gap: 1.25rem;
            flex-shrink: 0;
        }
        .nav-links a {
            text-decoration: none;
            color: #4b5563;
            font-weight: 500;
            font-size: 0.9rem;
            transition: color 0.15s ease;
        }
        .nav-links a:hover {
            color: #111827;
        }
        .user-greeting {
            font-size: 0.85rem;
            color: #6b7280;
            font-weight: 500;
        }
        .register-btn {
            background-color: #111827;
            color: #ffffff !important;
            padding: 0.45rem 0.9rem;
            border-radius: 6px;
            transition: background-color 0.15s ease !important;
            font-size: 0.85rem !important;
        }
        .register-btn:hover {
            background-color: #374151;
        }
        .admin-link {
            color: #ef4444 !important;
        }

        .container { max-width: 1200px; margin: 2rem auto; padding: 0 1.25rem; }

        .product-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(15.625rem, 1fr)); gap: 1.5rem; }
        .product-card { background: #ffffff; padding: 1.25rem; border: 1px solid #e5e7eb; border-radius: 8px; display: flex; flex-direction: column; position: relative; transition: border-color 0.15s ease;}
        .product-card:hover { border-color: #9ca3af; }
        .product-card img { width: 100%; aspect-ratio: 1 / 1; object-fit: cover; border-radius: 6px; }
        .product-card h3 { font-size: 0.95rem; font-weight: 600; color: #111827; margin: 0.75rem 0; flex-grow: 1; line-height: 1.4; }
        .product-price { font-size: 1rem; margin-bottom: 1rem; }

        .btn-add { background: #111827; color: #ffffff; border: none; padding: 0.55rem; width: 100%; cursor: pointer; font-size: 0.85rem; border-radius: 6px; transition: background-color 0.15s ease; font-weight: 600; font-family: inherit;}
        .btn-add:hover { background: #374151; }

        .alert { padding: 0.75rem; background: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0; margin-bottom: 1.25rem; text-align: center; border-radius: 6px; font-size: 0.9rem;}

        .site-notice-overlay { position: fixed; inset: 0; z-index: 9999; background: rgba(0,0,0,0.4); display: flex; align-items: center; justify-content: center; padding: 1rem; }
        .site-notice-box { width: min(500px, 100%); background: #ffffff; border-radius: 8px; box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.1); padding: 1.5rem; text-align: center; border-top: 4px solid #111827; }
        .site-notice-box h2 { margin: 0 0 0.75rem 0; color: #111827; font-size: 1.15rem; line-height: 1.4; }
        .site-notice-box button { background: #111827; color: #ffffff; border: none; border-radius: 6px; padding: 0.55rem 1.25rem; font-weight: 600; cursor: pointer; font-family: inherit; font-size: 0.85rem;}
        .site-notice-box button:hover { background: #374151; }
    </style>
</head>
<body>
    {% if request.path == '/' %}
    <div class="site-notice-overlay" id="siteNotice" style="display: none;">
        <div class="site-notice-box" role="dialog" aria-modal="true" aria-labelledby="siteNoticeTitle">
            <h2 id="siteNoticeTitle">Web được xây dựng để làm bài tập của sinh viên. Không mang tính chất thương mại!!!</h2>
            <button type="button" id="closeSiteNotice">Đóng trong 1h</button>
        </div>
    </div>
    <script>
        (function () {
            const notice = document.getElementById('siteNotice');
            const closeButton = document.getElementById('closeSiteNotice');
            const storageKey = 'siteNoticeClosedUntil';
            const oneHour = 60 * 60 * 1000;
            const closedUntil = Number(localStorage.getItem(storageKey) || 0);

            if (notice && Date.now() > closedUntil) {
                notice.style.display = 'flex';
            }

            if (notice && closeButton) {
                closeButton.addEventListener('click', function () {
                    localStorage.setItem(storageKey, String(Date.now() + oneHour));
                    notice.style.display = 'none';
                });
            }
        })();
    </script>
    {% endif %}
    
    <header class="main-header">
        <div class="header-left">
            <a href="/" class="logo">ShopOnline</a>
            <nav class="main-nav">
                <div class="nav-item dropdown">
                    <a href="/products?category=dien-thoai" class="nav-link">Điện thoại ▾</a>
                    <div class="dropdown-menu">
                        <a href="/products?category=dien-thoai">Tất cả điện thoại</a>
                        <a href="/products?category=dien-thoai&filter=new">Sản phẩm mới</a>
                        <a href="/products?category=dien-thoai&filter=sale">Đang Sale</a>
                    </div>
                </div>
                <div class="nav-item dropdown">
                    <a href="/products?category=may-tinh" class="nav-link">Máy tính ▾</a>
                    <div class="dropdown-menu">
                        <a href="/products?category=may-tinh">Tất cả máy tính</a>
                        <a href="/products?category=may-tinh&filter=new">Sản phẩm mới</a>
                        <a href="/products?category=may-tinh&filter=sale">Đang Sale</a>
                    </div>
                </div>
                <div class="nav-item dropdown">
                    <a href="/products?category=tai-nghe" class="nav-link">Tai nghe ▾</a>
                    <div class="dropdown-menu">
                        <a href="/products?category=tai-nghe">Tất cả tai nghe</a>
                        <a href="/products?category=tai-nghe&filter=new">Sản phẩm mới</a>
                        <a href="/products?category=tai-nghe&filter=sale">Đang Sale</a>
                    </div>
                </div>
            </nav>
        </div>
        
        <div class="search-bar">
            <form action="/products" method="GET" style="display:flex; width: 100%;">
                <input type="text" name="q" placeholder="Tìm kiếm sản phẩm..." value="{{ request.args.get('q', '') }}">
                {% if request.args.get('category') %}
                    <input type="hidden" name="category" value="{{ request.args.get('category') }}">
                {% endif %}
                {% if request.args.get('filter') %}
                    <input type="hidden" name="filter" value="{{ request.args.get('filter') }}">
                {% endif %}
                <button type="submit">🔍</button>
            </form>
        </div>
        
        <div class="nav-links">
            {% if session.get('user_id') %}
                <span class="user-greeting">Hi, {{ session.get('username') }}</span>
                {% if session.get('role') == 'admin' %}
                    <a href="/admin" class="admin-link">⚙️ Admin</a>
                {% endif %}
                <a href="/cart">🛒 Giỏ hàng</a>
                <a href="/my_orders">📦 Đơn của tôi</a>
                <a href="/logout">Đăng xuất</a>
            {% else %}
                <a href="/login">Đăng nhập</a>
                <a href="/register" class="register-btn">Đăng ký</a>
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


ADMIN_HTML_BASE = '''
<!DOCTYPE html>
<html lang="vi">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Quản trị hệ thống - ShopOnline</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
        html { font-size: 16px; } 
        body { 
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; 
            margin: 0; padding: 0; background-color: #f9fafb; color: #111827; line-height: 1.5; 
        }

        /* Modern minimalist header matching storefront */
        header.admin-header {
            background-color: #ffffff;
            padding: 0.85rem 2rem;
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid #e5e7eb;
            position: sticky;
            top: 0;
            z-index: 1000;
        }
        .admin-logo-container {
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }
        .admin-logo {
            font-size: 1.3rem;
            font-weight: 700;
            color: #111827;
            text-decoration: none;
            letter-spacing: -0.5px;
        }
        .admin-badge {
            background-color: #f3f4f6;
            color: #4b5563;
            font-size: 0.75rem;
            padding: 0.2rem 0.5rem;
            border-radius: 4px;
            font-weight: 600;
        }
        .admin-nav {
            display: flex;
            align-items: center;
            gap: 1.5rem;
        }
        .admin-nav a {
            text-decoration: none;
            color: #4b5563;
            font-weight: 500;
            font-size: 0.9rem;
            transition: color 0.15s ease;
            display: flex;
            align-items: center;
            gap: 6px;
        }
        .admin-nav a:hover {
            color: #111827;
        }
        .admin-nav a.active {
            color: #111827;
            font-weight: 600;
        }
        .store-link {
            color: #4f46e5 !important; /* Indigo */
            margin-left: 1.5rem;
        }
        .store-link:hover {
            color: #4338ca !important;
        }
        .logout-link {
            color: #ef4444 !important; /* Red */
        }
        .logout-link:hover {
            color: #dc2626 !important;
        }
        
        .container { max-width: 1200px; margin: 2rem auto; padding: 0 1.25rem; }
        .alert { padding: 0.75rem; background: #ecfdf5; color: #065f46; border: 1px solid #a7f3d0; margin-bottom: 1.25rem; text-align: center; border-radius: 6px; font-size: 0.9rem;}
    </style>
</head>
<body>
    <header class="admin-header">
        <div class="admin-logo-container">
            <a href="/admin" class="admin-logo">ShopOnline</a>
            <span class="admin-badge">Admin Portal</span>
        </div>
        <nav class="admin-nav">
            <a href="/admin" class="{% if request.path == '/admin' %}active{% endif %}">📊 Tổng quan</a>
            <a href="/admin/add_product" class="{% if request.path == '/admin/add_product' %}active{% endif %}">➕ Thêm sản phẩm</a>
            <a href="/admin/add_banner" class="{% if request.path == '/admin/add_banner' %}active{% endif %}">🖼️ Thêm banner</a>
            <a href="/" class="store-link">🌐 Xem Cửa hàng</a>
            <a href="/logout" class="logout-link">🚪 Đăng xuất</a>
        </nav>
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





@app.route('/')
def index():
    search_query = request.args.get('q', '').strip()
    user_id = session.get('user_id', 0)

    conn = get_db_connection()
    if search_query:
        log_behavior(user_id, 'search', search_query)
        products = conn.execute('SELECT * FROM products WHERE name LIKE ?', (f'%{search_query}%',)).fetchall()
    else:
        log_behavior(user_id, 'view_homepage', 'home')
        products = conn.execute('SELECT * FROM products').fetchall()
    banners = conn.execute('SELECT * FROM banners').fetchall()
    conn.close()

    content = '''
    {% block content %}
    <style>
        .banner-wrapper { 
            width: 100%; 
            max-width: 1200px; 
            margin: 0 auto 2rem auto; 
            overflow: hidden; 
            border-radius: 12px; 
            position: relative; 
            box-shadow: 0 4px 12px rgba(0,0,0,0.1);
        }
        .banner-slides { 
            display: flex; 
            width: 100%; 
        } 
        .banner-slides img { 
            width: 100%; 
            flex-shrink: 0; 
            aspect-ratio: 8 / 4; 
            object-fit: cover; 
            object-position: center; 
            display: block; 
        }
    </style>

    <div class="banner-wrapper">
        <div class="banner-slides" id="bannerSlides">
            {% for b in banners %}
                <img src="{{ b['image_url'] }}" alt="Banner">
            {% else %}
                <img src="https://via.placeholder.com/1200x600/007bff/ffffff?text=Chao+Mung+Den+Voi+Shop" alt="Banner Default">
            {% endfor %}
        </div>
    </div>
</div>
        </div>
    </div>

    <script>
        const slidesContainer = document.getElementById('bannerSlides');

        setInterval(() => {

            slidesContainer.style.transition = 'transform 0.6s ease-in-out';
            slidesContainer.style.transform = 'translateX(-100%)';


            setTimeout(() => {
                slidesContainer.style.transition = 'none'; 
                slidesContainer.appendChild(slidesContainer.firstElementChild);
                slidesContainer.style.transform = 'translateX(0)';
            }, 600); 

        }, 3000); 
    </script>

    <h2>Sản phẩm nổi bật</h2>
    <div class="product-grid">
        {% for p in products %}
        <div class="product-card">
            <img src="{{ p['image_url'] }}" alt="{{ p['name'] }}">
            <h3>{{ p['name'] }}</h3>
            <div class="product-price">
                {% if p['origin_price'] and p['origin_price'] > p['price'] %}
                    <span style="text-decoration: line-through; color: #777; font-size: 0.9rem; font-weight: normal; margin-right: 8px;">{{ "{:,.0f}".format(p['origin_price']) }}đ</span>
                {% endif %}
                <span>{{ "{:,.0f}".format(p['price']) }} VNĐ</span>
            </div>
            <form action="/add_to_cart/{{ p['product_id'] }}" method="POST">
                <button type="submit" class="btn-add">Thêm vào giỏ hàng</button>
            </form>
        </div>
        {% else %}
        <p>Không tìm thấy sản phẩm nào.</p>
        {% endfor %}
    </div>
    {% endblock %}
    '''
    return render_template_string(HTML_BASE.replace('{% block content %}{% endblock %}', content),
                                  products=products, banners=banners, request=request)


@app.route('/add_to_cart/<int:product_id>', methods=['POST'])
def add_to_cart(product_id):
    if 'user_id' not in session:
        flash('Bạn cần đăng nhập để mua hàng!')
        return redirect(url_for('login'))

    user_id = session['user_id']
    conn = get_db_connection()
    item = conn.execute('SELECT * FROM cart WHERE user_id = ? AND product_id = ?', (user_id, product_id)).fetchone()

    if item:
        # Nếu đã có, tăng số lượng
        conn.execute('UPDATE cart SET quantity = quantity + 1 WHERE user_id = ? AND product_id = ?',
                     (user_id, product_id))
    else:
        # Nếu chưa có, thêm mới
        conn.execute('INSERT INTO cart (user_id, product_id, quantity) VALUES (?, ?, 1)', (user_id, product_id))

    conn.commit()
    conn.close()

    log_behavior(user_id, 'add_to_cart', product_id)
    flash('Đã thêm sản phẩm vào giỏ hàng!')
    return redirect(url_for('index'))


# khoi tao db & run
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # 1. Bảng Users
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT DEFAULT 'user'
        )
    ''')

    # 2. Bảng Products
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS products (
            product_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            price REAL NOT NULL,
            image_url TEXT
        )
    ''')

    # 3. Bảng Cart
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS cart (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(product_id) REFERENCES products(product_id)
        )
    ''')

    # 4. Bảng Behaviors
    cursor.execute('''
            CREATE TABLE IF NOT EXISTS behaviors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                action_type TEXT NOT NULL,
                target_id TEXT,
                duration INTEGER DEFAULT 0,
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        ''')
    # Cập nhật lại phần tạo bảng trong hàm init_db():
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS products (
            product_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            price REAL NOT NULL,
            image_url TEXT,
            category TEXT DEFAULT 'khac',
            is_sale INTEGER DEFAULT 0,
            is_new INTEGER DEFAULT 0,
            origin_price REAL
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            product_id INTEGER,
            rating INTEGER CHECK(rating >= 1 AND rating <= 5),
            comment TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(product_id) REFERENCES products(product_id)
        )
    ''')
    # Tạo bảng quản lý Banner
    cursor.execute('''
            CREATE TABLE IF NOT EXISTS banners (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                image_url TEXT NOT NULL
            )
        ''')
    # 1. Cập nhật bảng users (Thêm Tên và Số điện thoại an toàn)
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN full_name TEXT")
        cursor.execute("ALTER TABLE users ADD COLUMN phone TEXT")
    except sqlite3.OperationalError:
        pass

    # 2. Tạo bảng Sổ địa chỉ (Tối đa 3 địa chỉ/user)
    cursor.execute('''
            CREATE TABLE IF NOT EXISTS addresses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                receiver_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                street TEXT NOT NULL,
                district TEXT NOT NULL,
                province TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        ''')

    # 3. Tạo bảng Quản lý Đơn Hàng
    cursor.execute('''
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_code TEXT UNIQUE NOT NULL,
                user_id INTEGER,
                customer_info TEXT NOT NULL,
                total_price REAL NOT NULL,
                status TEXT DEFAULT 'Đang xử lý',
                cancel_requested INTEGER DEFAULT 0,
                reputation_delta INTEGER DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        ''')
    try:
        cursor.execute("ALTER TABLE orders ADD COLUMN reputation_delta INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute("ALTER TABLE orders ADD COLUMN cancel_requested INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass

    # Thêm cột điểm uy tín nếu chưa có
    try:
        cursor.execute("ALTER TABLE users ADD COLUMN reputation_score INTEGER DEFAULT 100")
    except sqlite3.OperationalError:
        pass

    # Tạo bảng log cảnh báo hành vi
    cursor.execute('''
            CREATE TABLE IF NOT EXISTS user_warnings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                reason TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        ''')

    # Tự động cập nhật thêm cột category nếu file DB phiên bản cũ chưa có
    try:
        cursor.execute("ALTER TABLE products ADD COLUMN category TEXT DEFAULT 'khac'")
    except sqlite3.OperationalError:
        pass  
    try:
        cursor.execute("ALTER TABLE products ADD COLUMN is_sale INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute("ALTER TABLE products ADD COLUMN is_new INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    try:
        cursor.execute("ALTER TABLE products ADD COLUMN origin_price REAL")
    except sqlite3.OperationalError:
        pass

    cursor.execute(
        "UPDATE products SET category = 'dien-thoai' WHERE name LIKE '%Smartphone%' AND COALESCE(category, 'khac') = 'khac'")
    cursor.execute(
        "UPDATE products SET category = 'may-tinh' WHERE name LIKE '%Laptop%' AND COALESCE(category, 'khac') = 'khac'")
    cursor.execute(
        "UPDATE products SET category = 'tai-nghe' WHERE name LIKE '%Tai nghe%' AND COALESCE(category, 'khac') = 'khac'")
    cursor.execute("UPDATE products SET is_new = 1 WHERE name LIKE '%Đồng hồ%' AND COALESCE(is_new, 0) = 0")

    cursor.execute('SELECT COUNT(*) FROM products')
    if cursor.fetchone()[0] == 0:
        sample_products = [
            ('Điện thoại Smartphone X', 15000000,
             'https://via.placeholder.com/250x250/007bff/ffffff?text=Smartphone+X', 'dien-thoai', 0, 1),
            ('Laptop Gaming Pro', 32000000, 'https://via.placeholder.com/250x250/28a745/ffffff?text=Laptop+Gaming',
             'may-tinh', 0, 1),
            ('Tai nghe Bluetooth TWS', 1200000, 'https://via.placeholder.com/250x250/dc3545/ffffff?text=Tai+nghe+TWS',
             'tai-nghe', 0, 1),
            ('Đồng hồ thông minh Z', 3500000, 'https://via.placeholder.com/250x250/ffc107/000000?text=Smartwatch+Z',
             'dien-thoai', 1, 1)
        ]
        cursor.executemany(
            'INSERT INTO products (name, price, image_url, category, is_sale, is_new) VALUES (?, ?, ?, ?, ?, ?)',
            sample_products)

        # Thêm tài khoản Admin mẫu một cách an toàn
        admin_exists = cursor.execute("SELECT 1 FROM users WHERE username = 'admin'").fetchone()
        if not admin_exists:
            cursor.execute("INSERT INTO users (username, password, role) VALUES ('admin', '123456', 'admin')")

    conn.commit()
    conn.close()
    print("Database đã được khởi tạo thành công!")


@app.route('/admin')
def admin():
    if session.get('role') != 'admin':
        return redirect(url_for('index'))

    conn = get_db_connection()
    selected_user_id = request.args.get('user_id', '0')
    user_search = request.args.get('user_search', '').strip()
    time_filter = request.args.get('time_filter', 'all')

    products = conn.execute('SELECT * FROM products').fetchall()
    users = conn.execute('SELECT id, username, role FROM users').fetchall()
    if user_search:
        matched_user = conn.execute(
            'SELECT id, username FROM users WHERE username LIKE ? ORDER BY username LIMIT 1',
            (f'%{user_search}%',)
        ).fetchone()
        selected_user_id = str(matched_user['id']) if matched_user else '0'
    selected_username = ''
    if selected_user_id != '0':
        selected_user = conn.execute('SELECT username FROM users WHERE id = ?', (selected_user_id,)).fetchone()
        selected_username = selected_user['username'] if selected_user else user_search

    try:
        banners = conn.execute('SELECT * FROM banners').fetchall()
    except sqlite3.OperationalError:
        banners = []

    # 1. TẠO ĐIỀU KIỆN LỌC THỜI GIAN
    time_condition = ""
    if time_filter == '1d':
        time_condition = "AND b.timestamp >= datetime('now', '-1 day')"
    elif time_filter == '3d':
        time_condition = "AND b.timestamp >= datetime('now', '-3 days')"
    elif time_filter == '7d':
        time_condition = "AND b.timestamp >= datetime('now', '-7 days')"
    elif time_filter == '1m':
        time_condition = "AND b.timestamp >= datetime('now', '-1 month')"
    elif time_filter == '1y':
        time_condition = "AND b.timestamp >= datetime('now', '-1 year')"

    # 2. XỬ LÝ DỮ LIỆU ĐƠN HÀNG & VIP
    try:
        active_orders = conn.execute(
            "SELECT * FROM orders WHERE status IN ('Đang xử lý', 'Đang giao') ORDER BY id DESC").fetchall()
        history_orders = conn.execute(
            "SELECT * FROM orders WHERE status IN ('Đã hoàn thành', 'Đã hủy') ORDER BY id DESC").fetchall()
        completed_order_count = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE status = 'Đã hoàn thành'").fetchone()[0]
        cancelled_order_count = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE status = 'Đã hủy'").fetchone()[0]
        completed_revenue = conn.execute(
            "SELECT COALESCE(SUM(total_price), 0) FROM orders WHERE status = 'Đã hoàn thành'").fetchone()[0]
        cancelled_value = conn.execute(
            "SELECT COALESCE(SUM(total_price), 0) FROM orders WHERE status = 'Đã hủy'").fetchone()[0]
        ranking = conn.execute('SELECT username, reputation_score FROM users ORDER BY reputation_score DESC').fetchall()
        warnings = conn.execute(
            "SELECT u.username, w.reason, w.created_at FROM user_warnings w JOIN users u ON w.user_id = u.id WHERE u.reputation_score <= 70 ORDER BY w.created_at DESC").fetchall()

        # Lọc VIP (Chỉ tính user thật, user_id > 0)
        vip_query = f'''
            SELECT u.username, 
                   SUM(CASE WHEN b.action_type = 'view_category' THEN b.duration ELSE 0 END) as total_time, 
                   COUNT(b.id) as actions
            FROM users u JOIN behaviors b ON u.id = b.user_id
            WHERE b.user_id > 0 {time_condition}
            GROUP BY u.id 
            ORDER BY (total_time + (actions * 10)) DESC LIMIT 5
        '''
        vip_users = conn.execute(vip_query).fetchall()
    except sqlite3.OperationalError:
        active_orders = [];
        history_orders = [];
        completed_order_count = 0;
        cancelled_order_count = 0;
        completed_revenue = 0;
        cancelled_value = 0;
        ranking = [];
        warnings = [];
        vip_users = []

    reputation_score = "N/A"
    if selected_user_id != '0':
        try:
            completed_count = conn.execute("SELECT COUNT(*) FROM orders WHERE user_id = ? AND status = 'Đã hoàn thành'",
                                           (selected_user_id,)).fetchone()[0]
            cancelled_count = conn.execute("SELECT COUNT(*) FROM orders WHERE user_id = ? AND status = 'Đã hủy'",
                                           (selected_user_id,)).fetchone()[0]
            total_resolved = completed_count + cancelled_count
            if total_resolved > 0: reputation_score = f"{round((completed_count / total_resolved) * 100)}%"
        except sqlite3.OperationalError:
            pass

    # 3. XỬ LÝ TIME TRACKER
    time_tracker = []
    try:
        if selected_user_id == '0':
            query = f'''
                SELECT target_id, 
                       COUNT(DISTINCT user_id) as unique_users,
                       SUM(CASE WHEN action_type = 'visit_category' THEN 1 ELSE 0 END) as visits,
                       SUM(duration) as total_seconds 
                FROM behaviors b
                WHERE action_type IN ('visit_category', 'view_category') {time_condition}
                  AND target_id IS NOT NULL
                  AND TRIM(target_id) != ''
                  AND target_id != 'None'
                GROUP BY target_id
                ORDER BY total_seconds DESC, visits DESC
            '''
            raw_tracker = conn.execute(query).fetchall()
        else:
            query = f'''
                SELECT target_id, 
                       1 as unique_users,
                       SUM(CASE WHEN action_type = 'visit_category' THEN 1 ELSE 0 END) as visits,
                       SUM(duration) as total_seconds 
                FROM behaviors b
                WHERE action_type IN ('visit_category', 'view_category') AND b.user_id = ? {time_condition}
                  AND target_id IS NOT NULL
                  AND TRIM(target_id) != ''
                  AND target_id != 'None'
                GROUP BY target_id
                ORDER BY total_seconds DESC, visits DESC
            '''
            raw_tracker = conn.execute(query, (selected_user_id,)).fetchall()

        for row in raw_tracker:
            target = str(row['target_id']).strip()
            if target and target != 'None':
                total_sec = int(row['total_seconds'] or 0)
                minutes = round(total_sec / 60.0, 1)
                time_tracker.append({
                    'target_id': target,
                    'target_label': category_label(target),
                    'unique_users': int(row['unique_users'] or 0),
                    'visits': int(row['visits'] or 0),
                    'total_minutes': minutes
                })
    except Exception as e:
        print("Lỗi khi truy vấn tracker:", e)

    # 4. XỬ LÝ ĐANG XEM HIỆN TẠI
    active_categories = []
    try:
        active_now_query = '''
            SELECT target_id as category, COUNT(DISTINCT user_id) as active_count
            FROM behaviors 
            WHERE action_type = 'active_category' AND timestamp >= datetime('now', '-45 seconds')
              AND target_id IS NOT NULL
              AND TRIM(target_id) != ''
              AND target_id != 'None'
            GROUP BY target_id
        '''
        active_categories = conn.execute(active_now_query).fetchall()
    except Exception as e:
        print("Lỗi truy vấn active_categories:", e)
    active_categories = [
        {
            'category': row['category'],
            'category_label': category_label(row['category']),
            'active_count': row['active_count']
        }
        for row in active_categories
    ]

    consulting_users = build_consulting_user_rows(conn)

    conn.close()

    # Chuẩn bị dữ liệu cho Chart.js
    chart_labels = [str(row['target_label']) for row in time_tracker]
    chart_data_time = [float(row['total_minutes']) for row in time_tracker]
    chart_data_visits = [int(row['visits']) for row in time_tracker]

    return render_template_string(ADMIN_HTML_BASE.replace('{% block content %}{% endblock %}', get_admin_html()),
                                  products=products, users=users, selected_user_id=selected_user_id,
                                  selected_username=selected_username,
                                  time_filter=time_filter, active_orders=active_orders, history_orders=history_orders,
                                  completed_order_count=completed_order_count,
                                  cancelled_order_count=cancelled_order_count,
                                  completed_revenue=completed_revenue, cancelled_value=cancelled_value,
                                  time_tracker=time_tracker, active_categories=active_categories, banners=banners,
                                  reputation_score=reputation_score, chart_labels=chart_labels,
                                  chart_data_time=chart_data_time, chart_data_visits=chart_data_visits,
                                  str=str, ranking=ranking, warnings=warnings, vip_users=vip_users,
                                  consulting_users=consulting_users, category_label=category_label)


def build_consulting_user_rows(conn, limit=20):
    users = conn.execute('SELECT id, username FROM users WHERE role != ? ORDER BY id DESC', ('admin',)).fetchall()
    rows = []

    for user in users:
        has_order = conn.execute('SELECT 1 FROM orders WHERE user_id = ? LIMIT 1', (user['id'],)).fetchone()
        if has_order:
            continue

        top_behavior = conn.execute('''
            SELECT target_id, SUM(duration) as total_seconds
            FROM behaviors
            WHERE user_id = ?
              AND action_type = 'view_category'
              AND target_id IS NOT NULL
              AND TRIM(target_id) != ''
              AND target_id != 'None'
            GROUP BY target_id
            ORDER BY total_seconds DESC
            LIMIT 1
        ''', (user['id'],)).fetchone()

        total_seconds = int(top_behavior['total_seconds'] or 0) if top_behavior else 0
        rows.append({
            'user': user['username'],
            'top_category': category_label(top_behavior['target_id']) if top_behavior else 'Chưa có tương tác',
            'total_minutes': round(total_seconds / 60.0, 1),
            'status_note': 'Chưa đặt hàng - cần tư vấn'
        })

        if len(rows) >= limit:
            break

    return rows


@app.route('/admin/export_consulting_csv')
def export_consulting_csv():
    if session.get('role') != 'admin':
        return redirect(url_for('index'))

    conn = get_db_connection()
    rows = build_consulting_user_rows(conn, limit=20)
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['User', 'Danh mục tương tác và thời gian xem nhiều nhất', 'Tình trạng đã đặt hàng hay chưa'])
    for row in rows:
        writer.writerow([
            row['user'],
            f"{row['top_category']} - {row['total_minutes']} phút",
            row['status_note']
        ])

    return Response(
        output.getvalue(),
        mimetype='text/csv; charset=utf-8',
        headers={'Content-Disposition': 'attachment; filename=tu_van_20_user.csv'}
    )


def get_admin_html():
    return '''
    {% block content %}
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        .admin-layout { display: flex; flex-direction: column; gap: 30px; margin-top: 20px; }
        .dashboard-row { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
        .admin-card { background: #fff; padding: 25px; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,0.06); }
        .admin-table { width: 100%; border-collapse: collapse; margin-top: 15px; }
        .admin-table th, .admin-table td { border: 1px solid #eee; padding: 12px 10px; text-align: left; font-size: 14px; }
        .admin-table th { background-color: #f8f9fa; font-weight: bold; color: #555; }
        .btn-add { background: #007bff; color: white; border: none; padding: 6px 12px; border-radius: 4px; cursor: pointer; text-decoration: none; font-weight: bold;}
        .action-link { text-decoration: none; font-weight: bold; margin-right: 10px; }
    </style>

    <h2>⚙️ admin system</h2>

    <div style="background: #e9ecef; padding: 15px; border-radius: 6px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
        <form method="GET" action="/admin" id="filterForm" style="display: flex; gap: 15px; align-items: center; flex-wrap: wrap;">
            <div>
                <strong>🔍 Khách hàng:</strong>
                <input type="search" name="user_search" list="userOptions" value="{{ selected_username }}" placeholder="Tìm username..." style="padding: 6px 10px; margin-left:5px; min-width: 220px;">
                <datalist id="userOptions">
                    {% for u in users %}
                    <option value="{{ u['username'] }}"></option>
                    {% endfor %}
                </datalist>
                <button type="submit" style="padding:6px 10px; margin-left:5px; border:none; background:#007bff; color:white; border-radius:4px; cursor:pointer;">Xem</button>
                <button type="submit" name="user_id" value="0" onclick="this.form.user_search.value='';" style="padding:6px 10px; border:none; background:#6c757d; color:white; border-radius:4px; cursor:pointer;">Toàn bộ</button>
            </div>
            <div>
                <strong>⏱️ Thời gian:</strong>
                <select name="time_filter" onchange="this.form.submit()" style="padding: 5px; margin-left:5px;">
                    <option value="all" {% if time_filter == 'all' %}selected{% endif %}>Toàn thời gian</option>
                    <option value="1d" {% if time_filter == '1d' %}selected{% endif %}>1 ngày qua</option>
                    <option value="3d" {% if time_filter == '3d' %}selected{% endif %}>3 ngày qua</option>
                    <option value="7d" {% if time_filter == '7d' %}selected{% endif %}>7 ngày qua</option>
                    <option value="1m" {% if time_filter == '1m' %}selected{% endif %}>1 tháng qua</option>
                    <option value="1y" {% if time_filter == '1y' %}selected{% endif %}>1 năm qua</option>
                </select>
            </div>
        </form>

        {% if selected_user_id != '0' %}
        <div style="background: #fff; padding: 8px 20px; border-radius: 50px; font-weight: bold; box-shadow: 0 2px 5px rgba(0,0,0,0.1);">
            ⭐ Uy Tín: 
            <span style="color: {% if reputation_score != 'N/A' and reputation_score.strip('%')|int >= 80 %}#28a745{% elif reputation_score != 'N/A' %}#dc3545{% else %}#666{% endif %}; font-size: 18px;">
                {{ reputation_score }}
            </span>
        </div>
        {% endif %}
    </div>

    <div class="dashboard-row" style="margin-top: 20px;">
        <div class="admin-card" style="border-left: 5px solid #ffc107;">
            <h3 style="margin-top:0;">Bảng xếp hạng lịch sử tương tác của người dùng</h3>
            <table class="admin-table">
                <thead><tr><th>Username</th><th>Tương tác</th><th>Thời gian xem</th></tr></thead>
                <tbody>
                    {% for v in vip_users %}
                    <tr><td><strong>{{ v['username'] }}</strong></td><td>{{ v['actions'] }} lượt</td><td>{{ v['total_time'] }} giây</td></tr>
                    {% else %}
                    <tr><td colspan="3" style="text-align:center;">Không có dữ liệu trong thời gian này</td></tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>

        <div class="admin-card" style="border-left: 5px solid #28a745;">
            <h3 style="margin-top:0; color:#28a745;">🟢 Đang Xem Hiện Tại</h3>
            <table class="admin-table">
                <thead><tr><th>Danh Mục Sản Phẩm</th><th>Lượng Truy Cập</th></tr></thead>
                <tbody>
                    {% for a in active_categories %}
                    <tr>
                        <td><strong>{{ a['category_label'] }}</strong></td>
                        <td><span style="background: #e8f4ea; color: #28a745; padding: 3px 8px; border-radius: 20px; font-weight:bold;">{{ a['active_count'] }} người đang xem</span></td>
                    </tr>
                    {% else %}
                    <tr><td colspan="2" style="text-align:center; color:#999;">Không có ai đang xem lúc này.</td></tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
    </div>

    <div class="admin-card" style="border-left: 5px solid #17a2b8;">
        <div style="display:flex; justify-content: space-between; align-items:center; gap: 12px; flex-wrap: wrap;">
            <h3 style="margin:0;">Bảng xếp hạng người dùng cần ưu tiên tư vấn</h3>
            <a href="/admin/export_consulting_csv" class="btn-add" style="background:#17a2b8;">Xuất CSV</a>
        </div>
        <table class="admin-table">
            <thead><tr><th>User</th><th>Danh mục tương tác nhiều nhất</th><th>Thời gian xem</th><th>Tình trạng</th></tr></thead>
            <tbody>
                {% for row in consulting_users %}
                <tr>
                    <td><strong>{{ row['user'] }}</strong></td>
                    <td>{{ row['top_category'] }}</td>
                    <td>{{ row['total_minutes'] }} phút</td>
                    <td>{{ row['status_note'] }}</td>
                </tr>
                {% else %}
                <tr><td colspan="4" style="text-align:center; color:#999;">Chưa có dữ liệu user để xuất CSV.</td></tr>
                {% endfor %}
            </tbody>
        </table>
    </div>

    <div class="admin-layout">
        <div class="dashboard-row">
            <div class="admin-card">
                <h3>📊 Biểu Đồ Lượt Truy Cập & Thời Gian</h3>
                <div style="height: 300px; position: relative; margin-top: 15px;">
                    <canvas id="behaviorChart"></canvas>
                </div>
            </div>
            <div class="admin-card">
                <h3>⏱️ Chi Tiết Thời Gian Theo Danh Mục</h3>
                <table class="admin-table">
                    <thead><tr><th>Danh mục</th><th>Lượt truy cập</th>{% if selected_user_id == '0' %}<th>User (Khách)</th>{% endif %}<th>Tổng thời gian</th></tr></thead>
                    <tbody>
                        {% for t in time_tracker %}
                        <tr>
                            <td><strong style="color: #007bff;">{{ t['target_label'] }}</strong></td>
                            <td>{{ t['visits'] }} lượt</td>
                            {% if selected_user_id == '0' %}<td>{{ t['unique_users'] }} User</td>{% endif %}
                            <td>{{ t['total_minutes'] }} phút</td>
                        </tr>
                        {% else %}
                        <tr><td colspan="4" style="text-align:center;">Chưa có dữ liệu theo dõi.</td></tr>
                        {% endfor %}
                    </tbody>
                </table>
            </div>
        </div>

        <div class="dashboard-row">
            <div class="admin-card">
                <div style="display:flex; justify-content: space-between; align-items:center;">
                    <h3 style="margin:0;">📦 Quản Lý Cửa Hàng</h3>
                    <a href="/admin/add_product" class="btn-add">+ Thêm Sản Phẩm</a>
                </div>
                <table class="admin-table">
                    <thead><tr><th>Tên Sản Phẩm</th><th>Giá bán</th><th>Thao tác</th></tr></thead>
                    <tbody>
                        {% for p in products %}
                        <tr>
                            <td><strong>{{ p['name'] }}</strong></td>
                            <td style="color:#dc3545;">{{ "{:,.0f}".format(p['price']) }}đ</td>
                            <td>
                                <a href="/admin/edit/{{ p['product_id'] }}" class="action-link" style="color: #28a745;">Sửa</a>
                                <a href="/admin/delete/{{ p['product_id'] }}" class="action-link" style="color: #dc3545;" onclick="return confirm('Xóa sản phẩm?');">Xóa</a>
                            </td>
                        </tr>
                        {% endfor %}
                    </tbody>
                </table>
            </div>


            <div class="admin-card">
                <div style="display:flex; justify-content: space-between; align-items:center; margin-bottom: 15px;">
                    <h3 style="margin:0;">🖼️ Banner Đang Chạy</h3>
                    <a href="/admin/add_banner" class="btn-add" style="background:#28a745;">+ Đăng Banner (8:4)</a>
                </div>
                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
                    {% for b in banners %}
                    <div style="border:1px solid #ddd; padding:5px; text-align:center;">
                        <img src="{{ b['image_url'] }}" style="width:100%; aspect-ratio:8/4; object-fit:cover;">
                        <a href="/admin/delete_banner/{{ b['id'] }}" onclick="return confirm('Xóa banner này?');"><button style="background:#dc3545; color:#fff; border:none; padding:4px 8px; width:100%; cursor:pointer;">❌ Xóa</button></a>
                    </div>
                    {% endfor %}
                </div>
            </div>
        </div>


        <div class="dashboard-row" style="grid-template-columns: 1fr;">
            <div class="admin-card" style="border-left: 5px solid #007bff;">
                <h3>🚚 Đơn Hàng Đang Xử Lý & Giao Hàng</h3>
                <table class="admin-table active-orders-table">
                    <thead><tr><th>Mã Đơn</th><th>Khách Hàng</th><th>Yêu cầu</th><th>Trạng Thái</th></tr></thead>
                    <tbody>
                        {% for o in active_orders %}
                        <tr>
                            <td><strong>{{ o['order_code'] }}</strong></td>
                            <td style="font-size:13px;">{{ o['customer_info'].split('|')[0] }}<br><b style="color:#dc3545;">{{ "{:,.0f}".format(o['total_price']) }}đ</b></td>
                            <td>
                                {% if o['cancel_requested'] %}
                                <span style="background:#f8d7da; color:#721c24; padding:5px 10px; border-radius:20px; font-weight:bold; font-size:12px;">Khách yêu cầu hủy</span>
                                {% else %}
                                <span style="color:#999; font-size:12px;">Không có</span>
                                {% endif %}
                            </td>
                            <td style="width: 200px;">
                                <select name="status" onchange="updateOrderStatus(this, {{ o['id'] }})" style="padding: 4px; font-weight: bold; width:100%;">
                                    <option value="Đang xử lý" {% if o['status'] == 'Đang xử lý' %}selected{% endif %}>⏳ Đang xử lý</option>
                                    <option value="Đang giao" {% if o['status'] == 'Đang giao' %}selected{% endif %}>🚚 Đang giao</option>
                                    <option value="Đã hoàn thành" {% if o['status'] == 'Đã hoàn thành' %}selected{% endif %}>✅ Đã hoàn thành</option>
                                    <option value="Đã hủy" {% if o['status'] == 'Đã hủy' %}selected{% endif %}>❌ Đã hủy</option>
                                </select>
                            </td>
                        </tr>
                        {% else %}
                        <tr><td colspan="4" style="text-align:center;">Không có đơn hàng.</td></tr>
                        {% endfor %}
                    </tbody>
                </table>
            </div>
        </div>

        <div class="dashboard-row" style="grid-template-columns: 1fr;">
            <div class="admin-card" style="border-left: 5px solid #28a745;">
                <div style="display:flex; justify-content: space-between; align-items:center; gap: 15px; flex-wrap: wrap;">
                    <h3 style="margin:0;">📜 Lịch Sử Đơn Đã Hoàn Thành / Đã Hủy</h3>
                    <div style="display:flex; gap: 10px; flex-wrap: wrap; font-weight:bold;">
                        <span style="background:#d4edda; color:#155724; padding:6px 12px; border-radius:20px;">
                            Doanh thu: {{ "{:,.0f}".format(completed_revenue) }}đ
                        </span>
                        <span style="background:#e8f4ea; color:#155724; padding:6px 12px; border-radius:20px;">
                            Hoàn thành: {{ completed_order_count }} đơn
                        </span>
                        <span style="background:#f8d7da; color:#721c24; padding:6px 12px; border-radius:20px;">
                            Đã hủy: {{ cancelled_order_count }} đơn - {{ "{:,.0f}".format(cancelled_value) }}đ
                        </span>
                    </div>
                </div>
                <table class="admin-table history-orders-table">
                    <thead><tr><th>Mã Đơn</th><th>Khách Hàng</th><th>Ngày đặt</th><th>Tổng tiền</th><th>Trạng Thái</th></tr></thead>
                    <tbody>
                        {% for o in history_orders %}
                        <tr>
                            <td><strong>{{ o['order_code'] }}</strong></td>
                            <td style="font-size:13px;">{{ o['customer_info'].split('|')[0] }}</td>
                            <td>{{ o['created_at'].split()[0] }}</td>
                            <td style="color:#dc3545; font-weight:bold;">{{ "{:,.0f}".format(o['total_price']) }}đ</td>
                            <td style="width: 210px;">
                                <select name="status" onchange="updateOrderStatus(this, {{ o['id'] }})" style="padding: 4px; font-weight: bold; width:100%;">
                                    <option value="Đang xử lý" {% if o['status'] == 'Đang xử lý' %}selected{% endif %}>⏳ Đang xử lý</option>
                                    <option value="Đang giao" {% if o['status'] == 'Đang giao' %}selected{% endif %}>🚚 Đang giao</option>
                                    <option value="Đã hoàn thành" {% if o['status'] == 'Đã hoàn thành' %}selected{% endif %}>✅ Đã hoàn thành</option>
                                    <option value="Đã hủy" {% if o['status'] == 'Đã hủy' %}selected{% endif %}>❌ Đã hủy</option>
                                </select>
                            </td>
                        </tr>
                        {% else %}
                        <tr><td colspan="5" style="text-align:center;">Chưa có lịch sử đơn hoàn thành hoặc bị hủy.</td></tr>
                        {% endfor %}
                    </tbody>
                </table>
            </div>
        </div>
    </div>


    <script>
        const ctx = document.getElementById('behaviorChart').getContext('2d');
        const labelsData = {{ chart_labels | tojson }};
        const timeData = {{ chart_data_time | tojson }};
        const visitsData = {{ chart_data_visits | tojson }};

        if(labelsData.length > 0) {
            new Chart(ctx, {
                type: 'bar',
                data: {
                    labels: labelsData,
                    datasets: [
                        {
                            type: 'bar',
                            label: 'So luot truy cap',
                            data: visitsData,
                            backgroundColor: 'rgba(0, 123, 255, 0.72)',
                            borderColor: '#007bff',
                            borderRadius: 5,
                            borderWidth: 1,
                            yAxisID: 'visitsAxis'
                        },
                        {
                            type: 'line',
                            label: 'Thoi gian xem (phut)',
                            data: timeData,
                            borderColor: '#dc3545',
                            backgroundColor: 'rgba(220, 53, 69, 0.12)',
                            borderWidth: 3,
                            pointRadius: 4,
                            pointHoverRadius: 6,
                            tension: 0.35,
                            fill: false,
                            yAxisID: 'timeAxis'
                        }
                    ]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: 'index', intersect: false },
                    plugins: {
                        legend: { position: 'bottom' },
                        tooltip: {
                            callbacks: {
                                label: function(context) {
                                    const suffix = context.dataset.yAxisID === 'timeAxis' ? ' phut' : ' luot';
                                    return context.dataset.label + ': ' + context.parsed.y + suffix;
                                }
                            }
                        }
                    },
                    scales: {
                        visitsAxis: {
                            type: 'linear',
                            display: true,
                            position: 'left',
                            beginAtZero: true,
                            ticks: { precision: 0 },
                            title: { display: true, text: 'Luot truy cap' }
                        },
                        timeAxis: {
                            type: 'linear',
                            display: true,
                            position: 'right',
                            beginAtZero: true,
                            title: { display: true, text: 'Thoi gian xem (phut)' },
                            grid: { drawOnChartArea: false }
                        },
                        x: {
                            ticks: { maxRotation: 35, minRotation: 0 }
                        }
                    }
                }
            });
        } else {
            ctx.font = "14px Arial"; ctx.fillStyle = "#999"; ctx.textAlign = "center";
            ctx.fillText("Chưa có dữ liệu thời gian", 150, 120);
        }

        // AJAX update order status
        function updateOrderStatus(selectElement, orderId) {
            const newStatus = selectElement.value;
            const formData = new FormData();
            formData.append('status', newStatus);

            selectElement.disabled = true;

            fetch(`/admin/update_order/${orderId}`, {
                method: 'POST',
                body: formData
            })
            .then(response => {
                if (response.ok) {
                    showToast('Cập nhật trạng thái thành công!', 'success');
                    
                    const row = selectElement.closest('tr');
                    const table = selectElement.closest('table');
                    
                    if (table) {
                        if (table.classList.contains('active-orders-table')) {
                            if (newStatus === 'Đã hoàn thành' || newStatus === 'Đã hủy') {
                                row.style.transition = 'opacity 0.4s';
                                row.style.opacity = 0;
                                setTimeout(() => row.remove(), 400);
                            }
                        } else if (table.classList.contains('history-orders-table')) {
                            if (newStatus === 'Đang xử lý' || newStatus === 'Đang giao') {
                                row.style.transition = 'opacity 0.4s';
                                row.style.opacity = 0;
                                setTimeout(() => row.remove(), 400);
                            }
                        }
                    }
                } else {
                    response.json().then(data => {
                        showToast(data.message || 'Lỗi khi cập nhật trạng thái!', 'error');
                    }).catch(() => {
                        showToast('Lỗi khi cập nhật trạng thái!', 'error');
                    });
                }
            })
            .catch(error => {
                console.error('Error:', error);
                showToast('Lỗi kết nối mạng!', 'error');
            })
            .finally(() => {
                selectElement.disabled = false;
            });
        }

        // Toast notifications
        function showToast(message, type = 'success') {
            let toastContainer = document.getElementById('toast-container');
            if (!toastContainer) {
                toastContainer = document.createElement('div');
                toastContainer.id = 'toast-container';
                toastContainer.style.cssText = 'position: fixed; top: 20px; right: 20px; z-index: 10000;';
                document.body.appendChild(toastContainer);
            }
            
            const toast = document.createElement('div');
            toast.style.cssText = `
                background: ${type === 'success' ? '#28a745' : '#dc3545'};
                color: white;
                padding: 12px 25px;
                margin-bottom: 10px;
                border-radius: 4px;
                box-shadow: 0 4px 12px rgba(0,0,0,0.15);
                font-weight: bold;
                opacity: 0;
                transition: opacity 0.3s ease, transform 0.3s ease;
                transform: translateY(-20px);
                font-family: Arial, sans-serif;
            `;
            toast.textContent = message;
            toastContainer.appendChild(toast);
            
            setTimeout(() => {
                toast.style.opacity = 1;
                toast.style.transform = 'translateY(0)';
            }, 10);
            
            setTimeout(() => {
                toast.style.opacity = 0;
                toast.style.transform = 'translateY(-20px)';
                setTimeout(() => toast.remove(), 300);
            }, 3000);
        }
    </script>
    {% endblock %}
    '''


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')

        conn = get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE username = ? AND password = ?', (username, password)).fetchone()
        conn.close()

        if user:
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            flash('Đăng nhập thành công!')
            if user['role'] == 'admin':
                return redirect(url_for('admin'))
            return redirect(url_for('index'))
        else:
            flash('Sai tên đăng nhập hoặc mật khẩu!')

    # Form đăng nhập căn giữa
    login_content = '''
    {% block content %}
    <style>
        .login-box { 
            background: #fff; padding: 30px; max-width: 400px; 
            margin: 50px auto; border-radius: 8px; 
            box-shadow: 0 4px 15px rgba(0,0,0,0.1); 
        }
        .login-box input { 
            width: 100%; padding: 12px; margin-bottom: 15px; 
            border: 1px solid #ddd; border-radius: 4px; 
            box-sizing: border-box; font-size: 14px; display: block;
        }
        .login-box button { 
            width: 100%; padding: 12px; background: #007bff; 
            color: white; border: none; font-size: 16px; 
            font-weight: bold; border-radius: 4px; cursor: pointer; 
        }
        .login-box button:hover { background: #0056b3; }
    </style>

    <div class="login-box">
        <h2 style="text-align: center; margin-bottom: 20px;">🔑 Đăng Nhập</h2>
        <form method="POST" action="/login">
            <input type="text" name="username" placeholder="Tên đăng nhập" required>
            <input type="password" name="password" placeholder="Mật khẩu" required>
            <button type="submit">Đăng nhập</button>
        </form>
        <p style="text-align: center; margin-top: 20px; font-size: 14px;">
            Chưa có tài khoản? <a href="/register" style="color: #007bff; text-decoration: none; font-weight: bold;">Đăng ký ngay</a>
        </p>
    </div>
    {% endblock %}
    '''
    return render_template_string(HTML_BASE.replace('{% block content %}{% endblock %}', login_content),
                                  request=request)


@app.route('/logout')
def logout():
    session.clear()
    flash('Bạn đã đăng xuất thành công!')
    return redirect(url_for('index'))


@app.route('/admin/add_product', methods=['GET', 'POST'])
def admin_add_product():
    if session.get('role') != 'admin':
        flash('Bạn không có quyền truy cập!')
        return redirect(url_for('index'))

    if request.method == 'POST':
        name = request.form['name']
        price = float(request.form['price'])
        origin_price_raw = request.form.get('origin_price')
        origin_price = float(origin_price_raw) if origin_price_raw else None
        category = request.form.get('category')
        is_sale = 1 if request.form.get('is_sale') == '1' else 0
        is_new = 1 if request.form.get('is_new') == '1' else 0
        image_base64 = request.form['image_base64']

        if category not in ('dien-thoai', 'may-tinh', 'tai-nghe'):
            flash('Vui lòng chọn 1 danh mục chính: Điện thoại, Máy tính hoặc Tai nghe!')
            return redirect(request.url)
        if not image_base64:
            flash('Vui lòng chọn ảnh sản phẩm!')
            return redirect(request.url)

        try:
            image_url = save_base64_upload(image_base64, 'prod', name)
            conn = get_db_connection()
            conn.execute(
                'INSERT INTO products (name, price, image_url, category, is_sale, is_new, origin_price) VALUES (?, ?, ?, ?, ?, ?, ?)',
                (name, price, image_url, category, is_sale, is_new, origin_price))
            conn.commit()
            conn.close()
            flash('Đăng tải sản phẩm mới thành công!')
            return redirect(url_for('admin'))
        except Exception as e:
            flash(f'Lỗi xử lý ảnh: {str(e)}')
            return redirect(request.url)

    form_content = '''
    {% block content %}
    <style>
        .upload-container { max-width: 600px; margin: 30px auto; background: #fff; padding: 30px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
        .upload-container h2 { text-align: center; margin-bottom: 20px; }
        .upload-container label { font-weight: bold; display: block; margin-top: 15px; }
        .upload-container input, .upload-container select { width: 100%; padding: 10px; margin-top: 5px; border: 1px solid #ddd; box-sizing: border-box; border-radius: 4px; }
        .preview-cropped { width: 200px; height: 150px; border: 2px dashed #ccc; margin-top: 15px; object-fit: cover; display: none; }
        .btn-submit { background: #007bff; color: white; border: none; padding: 12px; width: 100%; cursor: pointer; font-size: 16px; margin-top: 25px; border-radius: 4px; font-weight: bold; }
    </style>
    <div class="upload-container">
        <h2>Đăng Tải Sản Phẩm Mới</h2>
        <form method="POST" action="/admin/add_product" id="productForm">
            <label>Tên sản phẩm:</label><input type="text" name="name" required placeholder="Ví dụ: iPhone 15 Pro Max">
            <label>Giá bán (VNĐ):</label><input type="number" name="price" required placeholder="Ví dụ: 29990000">
            <label>Giá gốc trước khi giảm (Không bắt buộc):</label><input type="number" name="origin_price" placeholder="Ví dụ: 34990000">
            <label>Danh mục chính bắt buộc:</label>
            <select name="category" required><option value="" disabled selected>Chọn Điện thoại / Máy tính / Tai nghe</option><option value="dien-thoai">Điện thoại</option><option value="may-tinh">Máy tính</option><option value="tai-nghe">Tai nghe</option></select>
            <label>Nhãn phụ tùy chọn:</label>
            <label style="font-weight:normal; display:flex; align-items:center; gap:8px; margin-top:8px;"><input type="checkbox" name="is_sale" value="1" style="width:auto; margin:0;"> Sale</label>
            <label style="font-weight:normal; display:flex; align-items:center; gap:8px; margin-top:8px;"><input type="checkbox" name="is_new" value="1" style="width:auto; margin:0;"> Sản phẩm mới</label>
            <label>Hình ảnh sản phẩm:</label><input type="file" id="fileInput" accept="image/png,image/jpeg,image/webp" required>
            <img src="" class="preview-cropped" id="imagePreview"><input type="hidden" name="image_base64" id="imageBase64">
            <button type="submit" class="btn-submit">Đăng tải sản phẩm</button>
        </form>
    </div>
    <script>
        const fileInput = document.getElementById('fileInput');
        const imageBase64Input = document.getElementById('imageBase64');
        const imagePreview = document.getElementById('imagePreview');
        fileInput.addEventListener('change', function(e) {
            const file = e.target.files && e.target.files[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = function(event) { imageBase64Input.value = event.target.result; imagePreview.src = event.target.result; imagePreview.style.display = 'block'; };
            reader.readAsDataURL(file);
        });
        document.getElementById('productForm').addEventListener('submit', function(e) { if (!imageBase64Input.value) { e.preventDefault(); alert('Vui lòng chọn ảnh sản phẩm trước khi đăng tải!'); } });
    </script>
    {% endblock %}
    '''
    return render_template_string(ADMIN_HTML_BASE.replace('{% block content %}{% endblock %}', form_content), request=request)


@app.route('/admin/add_banner', methods=['GET', 'POST'])
def admin_add_banner():
    if session.get('role') != 'admin':
        return redirect(url_for('index'))
    if request.method == 'POST':
        image_base64 = request.form['image_base64']
        if not image_base64:
            flash('Vui lòng chọn ảnh banner!')
            return redirect(request.url)
        try:
            image_url = save_base64_upload(image_base64, 'banner', 'image')
            conn = get_db_connection()
            conn.execute('INSERT INTO banners (image_url) VALUES (?)', (image_url,))
            conn.commit()
            conn.close()
            flash('Đã thêm Banner mới thành công!')
            return redirect(url_for('admin'))
        except Exception as e:
            flash(f'Lỗi xử lý ảnh: {str(e)}')
            return redirect(request.url)
    form_content = '''
    {% block content %}
    <div class="form-container" style="max-width: 800px;"><h2 style="text-align: center;">Đăng Tải Banner Mới</h2><form method="POST" action="/admin/add_banner" id="bannerForm"><label style="font-weight: bold; margin-bottom: 10px; display: block;">Chọn hình ảnh banner:</label><input type="file" id="fileInput" accept="image/png,image/jpeg,image/webp" required style="width: 100%; margin-bottom: 15px;"><img src="" id="croppedPreview" style="width: 100%; aspect-ratio: 8/4; object-fit: cover; display: none; margin-top: 15px; border: 2px dashed #ccc;"><input type="hidden" name="image_base64" id="imageBase64"><button type="submit" style="background: #007bff; color: white; padding: 12px; width: 100%; border: none; cursor: pointer; margin-top: 20px; font-weight: bold; border-radius: 4px;">Đăng Tải Banner</button></form></div>
    <script>
        const fileInput = document.getElementById('fileInput'); const imageBase64Input = document.getElementById('imageBase64'); const preview = document.getElementById('croppedPreview');
        fileInput.addEventListener('change', function(e) { const file = e.target.files && e.target.files[0]; if (!file) return; const reader = new FileReader(); reader.onload = function(event) { imageBase64Input.value = event.target.result; preview.src = event.target.result; preview.style.display = 'block'; }; reader.readAsDataURL(file); });
        document.getElementById('bannerForm').addEventListener('submit', function(e) { if (!imageBase64Input.value) { e.preventDefault(); alert('Vui lòng chọn ảnh banner trước khi đăng!'); } });
    </script>
    {% endblock %}
    '''
    return render_template_string(ADMIN_HTML_BASE.replace('{% block content %}{% endblock %}', form_content), request=request)


@app.route('/category/<string:cat_name>')
def category_view(cat_name):
    if cat_name == 'sale':
        return redirect(url_for('products_view', filter='sale'))
    elif cat_name == 'san-pham-moi':
        return redirect(url_for('products_view', filter='new'))
    else:
        return redirect(url_for('products_view', category=cat_name))


@app.route('/products')
def products_view():
    user_id = session.get('user_id', 0)
    category_param = request.args.get('category', '').strip()
    filter_param = request.args.get('filter', '').strip()
    search_query = request.args.get('q', '').strip()
    sort_by = request.args.get('sort', '').strip()

    # Log behavior if visiting a category
    if category_param and category_param != 'all':
        log_behavior(user_id, 'visit_category', category_param)
    elif filter_param and filter_param != 'all':
        log_behavior(user_id, 'visit_category', filter_param)
    elif search_query:
        log_behavior(user_id, 'search', search_query)

    conn = get_db_connection()
    
    query = 'SELECT * FROM products WHERE 1=1'
    params = []

    if category_param and category_param != 'all':
        query += ' AND category = ?'
        params.append(category_param)

    if filter_param == 'new':
        query += ' AND (is_new = 1 OR category = "san-pham-moi")'
    elif filter_param == 'sale':
        query += ' AND (is_sale = 1 OR category = "sale")'

    if search_query:
        query += ' AND name LIKE ?'
        params.append(f'%{search_query}%')

    if sort_by == 'asc':
        query += ' ORDER BY price ASC'
    elif sort_by == 'desc':
        query += ' ORDER BY price DESC'
    else:
        query += ' ORDER BY product_id DESC'

    products = conn.execute(query, params).fetchall()
    conn.close()

    plp_content = '''
    {% block content %}
    <style>
        .plp-container {
            display: grid;
            grid-template-columns: 240px 1fr;
            gap: 2rem;
            margin-top: 1.5rem;
        }
        .plp-sidebar {
            background: #fff;
            padding: 1.5rem;
            border-radius: 8px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.05);
            align-self: start;
        }
        .filter-section {
            margin-bottom: 2rem;
        }
        .filter-section h4 {
            margin-top: 0;
            margin-bottom: 0.75rem;
            color: #333;
            font-size: 1rem;
            border-bottom: 2px solid #f1f3f5;
            padding-bottom: 0.5rem;
        }
        .filter-list {
            list-style: none;
            padding: 0;
            margin: 0;
        }
        .filter-list li {
            margin-bottom: 0.5rem;
        }
        .filter-list a {
            text-decoration: none;
            color: #495057;
            font-size: 0.9rem;
            display: block;
            padding: 0.4rem 0.6rem;
            border-radius: 4px;
            transition: all 0.2s;
            font-weight: 500;
        }
        .filter-list a:hover {
            background-color: #f8f9fa;
            color: #007bff;
        }
        .filter-list a.active {
            background-color: #e8f0fe;
            color: #1a73e8;
            font-weight: bold;
        }
        .plp-main {
            display: flex;
            flex-direction: column;
            gap: 1.5rem;
        }
        .plp-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 1rem;
            border-bottom: 1px solid #dee2e6;
            padding-bottom: 1rem;
        }
        .plp-header h2 {
            margin: 0;
            font-size: 1.5rem;
        }
        .active-filters {
            display: flex;
            gap: 0.5rem;
            flex-wrap: wrap;
        }
        .filter-tag {
            background-color: #e9ecef;
            color: #495057;
            padding: 0.25rem 0.75rem;
            border-radius: 20px;
            font-size: 0.8rem;
            font-weight: 600;
        }
        .badge-container {
            position: absolute;
            top: 10px;
            left: 10px;
            display: flex;
            flex-direction: column;
            gap: 5px;
            z-index: 10;
        }
        .badge {
            color: white;
            padding: 3px 8px;
            border-radius: 4px;
            font-size: 0.75rem;
            font-weight: bold;
            text-transform: uppercase;
        }
        .badge-new {
            background-color: #28a745;
        }
        .badge-sale {
            background-color: #dc3545;
        }
        .product-card {
            position: relative;
        }
        .no-products {
            text-align: center;
            padding: 3rem;
            background: #fff;
            border-radius: 8px;
            color: #6c757d;
            font-size: 1.1rem;
        }
        @media (max-width: 768px) {
            .plp-container {
                grid-template-columns: 1fr;
            }
        }
    </style>

    <div class="plp-container">
        <aside class="plp-sidebar">
            <div class="filter-section">
                <h4>Danh Mục</h4>
                <ul class="filter-list">
                    <li><a href="/products?category=all{% if current_filter %}&filter={{ current_filter }}{% endif %}{% if sort_by %}&sort={{ sort_by }}{% endif %}{% if search_query %}&q={{ search_query }}{% endif %}" class="{% if current_cat == 'all' or not current_cat %}active{% endif %}">Tất cả</a></li>
                    <li><a href="/products?category=dien-thoai{% if current_filter %}&filter={{ current_filter }}{% endif %}{% if sort_by %}&sort={{ sort_by }}{% endif %}{% if search_query %}&q={{ search_query }}{% endif %}" class="{% if current_cat == 'dien-thoai' %}active{% endif %}">Điện thoại</a></li>
                    <li><a href="/products?category=may-tinh{% if current_filter %}&filter={{ current_filter }}{% endif %}{% if sort_by %}&sort={{ sort_by }}{% endif %}{% if search_query %}&q={{ search_query }}{% endif %}" class="{% if current_cat == 'may-tinh' %}active{% endif %}">Máy tính</a></li>
                    <li><a href="/products?category=tai-nghe{% if current_filter %}&filter={{ current_filter }}{% endif %}{% if sort_by %}&sort={{ sort_by }}{% endif %}{% if search_query %}&q={{ search_query }}{% endif %}" class="{% if current_cat == 'tai-nghe' %}active{% endif %}">Tai nghe</a></li>
                </ul>
            </div>
            
            <div class="filter-section">
                <h4>Bộ Lọc</h4>
                <ul class="filter-list">
                    <li><a href="/products?filter=all{% if current_cat %}&category={{ current_cat }}{% endif %}{% if sort_by %}&sort={{ sort_by }}{% endif %}{% if search_query %}&q={{ search_query }}{% endif %}" class="{% if current_filter == 'all' or not current_filter %}active{% endif %}">Tất cả sản phẩm</a></li>
                    <li><a href="/products?filter=new{% if current_cat %}&category={{ current_cat }}{% endif %}{% if sort_by %}&sort={{ sort_by }}{% endif %}{% if search_query %}&q={{ search_query }}{% endif %}" class="{% if current_filter == 'new' %}active{% endif %}">Mới (New)</a></li>
                    <li><a href="/products?filter=sale{% if current_cat %}&category={{ current_cat }}{% endif %}{% if sort_by %}&sort={{ sort_by }}{% endif %}{% if search_query %}&q={{ search_query }}{% endif %}" class="{% if current_filter == 'sale' %}active{% endif %}">Đang Sale</a></li>
                </ul>
            </div>

            <div class="filter-section">
                <h4>Sắp xếp giá</h4>
                <ul class="filter-list">
                    <li><a href="/products?sort=default{% if current_cat %}&category={{ current_cat }}{% endif %}{% if current_filter %}&filter={{ current_filter }}{% endif %}{% if search_query %}&q={{ search_query }}{% endif %}" class="{% if sort_by == 'default' or not sort_by %}active{% endif %}">Mặc định</a></li>
                    <li><a href="/products?sort=asc{% if current_cat %}&category={{ current_cat }}{% endif %}{% if current_filter %}&filter={{ current_filter }}{% endif %}{% if search_query %}&q={{ search_query }}{% endif %}" class="{% if sort_by == 'asc' %}active{% endif %}">Giá tăng dần 📈</a></li>
                    <li><a href="/products?sort=desc{% if current_cat %}&category={{ current_cat }}{% endif %}{% if current_filter %}&filter={{ current_filter }}{% endif %}{% if search_query %}&q={{ search_query }}{% endif %}" class="{% if sort_by == 'desc' %}active{% endif %}">Giá giảm dần 📉</a></li>
                </ul>
            </div>
        </aside>

        <main class="plp-main">
            <div class="plp-header">
                <h2>Danh sách sản phẩm ({{ products|length }})</h2>
                <div class="active-filters">
                    {% if current_cat and current_cat != 'all' %}
                        <span class="filter-tag">Danh mục: {{ category_label(current_cat) }}</span>
                    {% endif %}
                    {% if current_filter and current_filter != 'all' %}
                        <span class="filter-tag">Bộ lọc: {{ 'Sản phẩm mới' if current_filter == 'new' else 'Đang Sale' }}</span>
                    {% endif %}
                    {% if search_query %}
                        <span class="filter-tag">Tìm kiếm: "{{ search_query }}"</span>
                    {% endif %}
                </div>
            </div>
            
            <div class="product-grid">
                {% for p in products %}
                <div class="product-card">
                    <div class="badge-container">
                        {% if p['is_new'] %}<span class="badge badge-new">Mới</span>{% endif %}
                        {% if p['is_sale'] %}<span class="badge badge-sale">Sale</span>{% endif %}
                    </div>
                    <img src="{{ p['image_url'] }}" alt="{{ p['name'] }}">
                    <h3>{{ p['name'] }}</h3>
                    <div class="product-price">
                        {% if p['origin_price'] and p['origin_price'] > p['price'] %}
                            <span style="text-decoration: line-through; color: #777; font-size: 0.9rem; font-weight: normal; margin-right: 8px;">{{ "{:,.0f}".format(p['origin_price']) }}đ</span>
                        {% endif %}
                        <span>{{ "{:,.0f}".format(p['price']) }} VNĐ</span>
                    </div>
                    <form action="/add_to_cart/{{ p['product_id'] }}" method="POST">
                        <button type="submit" class="btn-add">Thêm vào giỏ hàng</button>
                    </form>
                </div>
                {% else %}
                <div class="no-products">
                    <p>Không tìm thấy sản phẩm nào khớp với bộ lọc.</p>
                </div>
                {% endfor %}
            </div>
        </main>
    </div>

    <script>
        (function() {
            let startTime = Date.now();
            let catName = {{ (current_cat or current_filter or 'all') | tojson }};
            let sent = false;

            function sendTime() {
                if (sent || !catName) return;
                const duration = Math.floor((Date.now() - startTime) / 1000);
                if (duration <= 0) return;
                sent = true;
                const payload = JSON.stringify({ category: catName, duration: duration });
                if (navigator.sendBeacon) {
                    navigator.sendBeacon('/log_category_time', new Blob([payload], { type: 'application/json' }));
                    return;
                }
                fetch('/log_category_time', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: payload, keepalive: true });
            }

            function sendActive() {
                if (!catName || document.visibilityState === 'hidden') return;
                fetch('/log_category_active', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ category: catName }),
                    keepalive: true
                });
            }

            sendActive();
            setInterval(sendActive, 30000);
            window.addEventListener('beforeunload', sendTime);
            document.addEventListener('visibilitychange', function() {
                if (document.visibilityState === 'hidden') {
                    sendTime();
                } else {
                    startTime = Date.now();
                    sent = false;
                }
            });
        })();
    </script>
    {% endblock %}
    '''
    return render_template_string(HTML_BASE.replace('{% block content %}{% endblock %}', plp_content),
                                  products=products, current_cat=category_param, current_filter=filter_param,
                                  search_query=search_query, sort_by=sort_by, category_label=category_label, request=request)


@app.route('/log_category_active', methods=['POST'])
def log_category_active():
    user_id = session.get('user_id')
    if not user_id:
        if 'guest_id' not in session:
            session['guest_id'] = -random.randint(10000, 99999)
        user_id = session['guest_id']
    data = request.get_json(silent=True) or {}
    category = data.get('category') or request.form.get('category')
    if category and category != 'None':
        conn = get_db_connection()
        conn.execute('INSERT INTO behaviors (user_id, action_type, target_id, duration) VALUES (?, ?, ?, ?)',
                     (user_id, 'active_category', category, 0))
        conn.commit()
        conn.close()
    return '', 204


@app.route('/log_category_time', methods=['POST'])
def log_category_time():
    user_id = session.get('user_id') or session.get('guest_id') or 0
    data = request.get_json(silent=True) or {}
    category = data.get('category') or request.form.get('category')
    try:
        duration = int(data.get('duration') or request.form.get('duration') or 0)
    except (TypeError, ValueError):
        duration = 0
    if category and category != 'None' and duration > 0:
        conn = get_db_connection()
        conn.execute('INSERT INTO behaviors (user_id, action_type, target_id, duration) VALUES (?, ?, ?, ?)',
                     (user_id, 'view_category', category, duration))
        conn.commit()
        conn.close()
    return '', 204


@app.route('/admin/edit/<int:product_id>', methods=['GET', 'POST'])
def edit_product(product_id):
    if session.get('role') != 'admin':
        return redirect(url_for('index'))
    conn = get_db_connection()
    if request.method == 'POST':
        name = request.form['name'];
        price = float(request.form['price']);
        origin_price_raw = request.form.get('origin_price')
        origin_price = float(origin_price_raw) if origin_price_raw else None
        category = request.form.get('category');
        is_sale = 1 if request.form.get('is_sale') == '1' else 0;
        is_new = 1 if request.form.get('is_new') == '1' else 0
        if category not in ('dien-thoai', 'may-tinh', 'tai-nghe'):
            flash('Vui lòng chọn 1 danh mục chính: Điện thoại, Máy tính hoặc Tai nghe!')
            return redirect(request.url)
        conn.execute(
            'UPDATE products SET name = ?, price = ?, category = ?, is_sale = ?, is_new = ?, origin_price = ? WHERE product_id = ?',
            (name, price, category, is_sale, is_new, origin_price, product_id));
        conn.commit();
        conn.close();
        flash('Cập nhật thông tin sản phẩm thành công!');
        return redirect(url_for('admin'))
    product = conn.execute('SELECT * FROM products WHERE product_id = ?', (product_id,)).fetchone();
    conn.close()
    edit_content = '''
    {% block content %}<div class="form-container" style="max-width: 500px;"><h2 style="text-align: center;">Sửa Thông Tin Sản Phẩm</h2><form method="POST"><label>Tên sản phẩm:</label><input type="text" name="name" value="{{ p['name'] }}" required><label>Giá bán (VNĐ):</label><input type="number" name="price" value="{{ p['price'] }}" required><label>Giá gốc trước khi giảm (Không bắt buộc):</label><input type="number" name="origin_price" value="{{ p['origin_price'] or '' }}"><label>Danh mục chính bắt buộc:</label><select name="category" required style="width: 100%; padding: 10px; margin: 10px 0; border: 1px solid #ddd;"><option value="dien-thoai" {% if p['category'] == 'dien-thoai' %}selected{% endif %}>Điện thoại</option><option value="may-tinh" {% if p['category'] == 'may-tinh' %}selected{% endif %}>Máy tính</option><option value="tai-nghe" {% if p['category'] == 'tai-nghe' %}selected{% endif %}>Tai nghe</option></select><label>Nhãn phụ tùy chọn:</label><label style="font-weight:normal; display:flex; align-items:center; gap:8px; margin-top:8px;"><input type="checkbox" name="is_sale" value="1" {% if p['is_sale'] %}checked{% endif %} style="width:auto; margin:0;"> Sale</label><label style="font-weight:normal; display:flex; align-items:center; gap:8px; margin-top:8px;"><input type="checkbox" name="is_new" value="1" {% if p['is_new'] %}checked{% endif %} style="width:auto; margin:0;"> Sản phẩm mới</label><button type="submit" style="margin-top: 15px;">Lưu Thay Đổi</button><a href="/admin" style="display: block; text-align: center; margin-top: 15px; text-decoration: none; color: #555;">Hủy bỏ</a></form></div>{% endblock %}
    '''
    return render_template_string(ADMIN_HTML_BASE.replace('{% block content %}{% endblock %}', edit_content), p=product,
                                  request=request)


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        full_name = request.form['full_name'];
        username = request.form['username'];
        password = request.form['password'];
        phone = request.form['phone']
        conn = get_db_connection();
        existing_user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        if existing_user:
            flash('Tên đăng nhập này đã có người sử dụng!')
        else:
            conn.execute('INSERT INTO users (full_name, username, password, phone) VALUES (?, ?, ?, ?)',
                         (full_name, username, password, phone));
            conn.commit();
            flash('Đăng ký thành công! Vui lòng đăng nhập.');
            conn.close();
            return redirect(url_for('login'))
        conn.close()
    register_content = '''
    {% block content %}
    <style>
        .register-box { 
            background: #fff; padding: 30px; max-width: 400px; 
            margin: 50px auto; border-radius: 8px; 
            box-shadow: 0 4px 15px rgba(0,0,0,0.1); 
        }
        .register-box input { 
            width: 100%; padding: 12px; margin-bottom: 15px; 
            border: 1px solid #ddd; border-radius: 4px; 
            box-sizing: border-box; font-size: 14px; display: block;
        }
        .register-box button { 
            width: 100%; padding: 12px; background: #28a745; 
            color: white; border: none; font-size: 16px; 
            font-weight: bold; border-radius: 4px; cursor: pointer; 
            transition: background 0.2s;
        }
        .register-box button:hover { background: #218838; }
    </style>

    <div class="register-box">
        <h2 style="text-align: center; margin-bottom: 20px;">📝 Đăng Ký Tài Khoản</h2>
        <form method="POST" action="/register">
            <input type="text" name="full_name" placeholder="Họ và tên của bạn" required>
            <input type="text" name="phone" placeholder="Số điện thoại" required>
            <input type="text" name="username" placeholder="Tên đăng nhập" required>
            <input type="password" name="password" placeholder="Mật khẩu" required>
            <button type="submit">Đăng ký ngay</button>
        </form>
        <p style="text-align: center; margin-top: 20px; font-size: 14px;">
            Đã có tài khoản? <a href="/login" style="color: #007bff; text-decoration: none; font-weight: bold;">Đăng nhập</a>
        </p>
    </div>
    {% endblock %}
    '''
    return render_template_string(HTML_BASE.replace('{% block content %}{% endblock %}', register_content),
                                  request=request)


@app.route('/cart')
def view_cart():
    if 'user_id' not in session:
        flash('Vui lòng đăng nhập để xem giỏ hàng!')
        return redirect(url_for('login'))

    user_id = session['user_id']
    conn = get_db_connection()

    # Lấy sản phẩm trong giỏ hàng
    cart_items = conn.execute('''
        SELECT c.id as cart_id, c.quantity, p.* FROM cart c JOIN products p ON c.product_id = p.product_id 
        WHERE c.user_id = ?
    ''', (user_id,)).fetchall()

    # Tính tổng tiền
    total_price = sum(item['price'] * item['quantity'] for item in cart_items)

    # Lấy danh sách địa chỉ của user
    addresses = conn.execute('SELECT * FROM addresses WHERE user_id = ?', (user_id,)).fetchall()
    conn.close()

    cart_content = '''
    {% block content %}
    <style>
        .checkout-grid { display: grid; grid-template-columns: 2fr 1fr; gap: 30px; }
        .box-section { background: #fff; padding: 25px; border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,0.05); }
        .address-item { border: 1px solid #ddd; padding: 15px; margin-bottom: 10px; border-radius: 6px; cursor: pointer; display: flex; align-items: flex-start; gap: 10px;}
        .address-item input[type="radio"] { margin-top: 5px; }
        .cart-item-row { display: flex; justify-content: space-between; border-bottom: 1px solid #eee; padding: 10px 0; }
    </style>

    <h2>🛒 Giỏ Hàng & Thanh Toán</h2>
    {% if cart_items %}
    <div class="checkout-grid">
        <div class="box-section">
            <h3>📍 Địa chỉ giao hàng</h3>
            <form action="/place_order" method="POST" id="orderForm">
                {% for addr in addresses %}
                <label class="address-item">
                    <input type="radio" name="address_id" value="{{ addr['id'] }}" required {% if loop.first %}checked{% endif %}>
                    <div>
                        <strong>{{ addr['receiver_name'] }}</strong> - {{ addr['phone'] }}<br>
                        <span style="color: #666;">{{ addr['street'] }}, {{ addr['district'] }}, {{ addr['province'] }}</span>
                    </div>
                </label>
                {% else %}
                <p style="color: #dc3545;">Bạn chưa có địa chỉ giao hàng nào!</p>
                {% endfor %}
                <input type="hidden" name="total_price" value="{{ total_price }}">
            </form>

            <hr style="border:0; border-top:1px solid #eee; margin: 20px 0;">

            {% if addresses|length < 3 %}
            <h4>➕ Thêm địa chỉ mới (Tối đa 3)</h4>
            <form action="/add_address" method="POST" style="display: grid; gap: 10px;">
                <input type="text" name="receiver_name" placeholder="Tên người nhận" required style="padding:8px;">
                <input type="text" name="phone" placeholder="Số điện thoại" required style="padding:8px;">
                <input type="text" name="street" placeholder="Số nhà, Tên đường" required style="padding:8px;">
                <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
                    <input type="text" name="district" placeholder="Quận / Huyện" required style="padding:8px;">
                    <input type="text" name="province" placeholder="Tỉnh / Thành phố" required style="padding:8px;">
                </div>
                <button type="submit" style="padding:10px; background:#28a745; color:white; border:none; cursor:pointer;">Lưu Địa Chỉ</button>
            </form>
            {% else %}
            <p style="color:#888; font-style:italic;">Bạn đã đạt tối đa 3 địa chỉ. Vui lòng quản lý trong trang cá nhân (Tính năng đang pt).</p>
            {% endif %}
        </div>

        <div class="box-section" style="height: fit-content;">
            <h3>🧾 Tóm tắt đơn hàng</h3>
            {% for item in cart_items %}
            <div class="cart-item-row">
                <span>{{ item['name'] }} <strong>x{{ item['quantity'] }}</strong></span>
                <span style="color: #dc3545; font-weight: bold;">{{ "{:,.0f}".format(item['price'] * item['quantity']) }}đ</span>
            </div>
            {% endfor %}
            <div class="cart-item-row" style="font-size: 18px; border-bottom: none; margin-top: 15px;">
                <strong>Tổng cộng:</strong>
                <strong style="color: #dc3545; font-size: 22px;">{{ "{:,.0f}".format(total_price) }} VNĐ</strong>
            </div>

            <button type="button" onclick="document.getElementById('orderForm').submit();" style="width:100%; padding: 15px; background: #007bff; color: white; border: none; font-size: 18px; font-weight: bold; border-radius: 6px; margin-top: 20px; cursor: pointer;">
                ✅ ĐẶT HÀNG NGAY
            </button>
        </div>
    </div>
    {% else %}
    <div class="box-section" style="text-align: center; padding: 50px;">
        <h3>Giỏ hàng của bạn đang trống!</h3>
        <a href="/" style="display:inline-block; margin-top: 20px; padding: 10px 20px; background:#007bff; color:white; text-decoration:none; border-radius:4px;">Tiếp tục mua sắm</a>
    </div>
    {% endif %}
    {% endblock %}
    '''
    return render_template_string(HTML_BASE.replace('{% block content %}{% endblock %}', cart_content),
                                  cart_items=cart_items, addresses=addresses, total_price=total_price, request=request)


@app.route('/add_address', methods=['POST'])
def add_address():
    user_id = session['user_id']
    conn = get_db_connection()
    count = conn.execute('SELECT COUNT(*) FROM addresses WHERE user_id = ?', (user_id,)).fetchone()[0]

    if count < 3:
        conn.execute('''
            INSERT INTO addresses (user_id, receiver_name, phone, street, district, province) 
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (user_id, request.form['receiver_name'], request.form['phone'],
              request.form['street'], request.form['district'], request.form['province']))
        conn.commit()
        flash('Đã thêm địa chỉ giao hàng mới!')
    conn.close()
    return redirect(url_for('view_cart'))


@app.route('/place_order', methods=['POST'])
def place_order():
    address_id = request.form.get('address_id')
    total_price = request.form.get('total_price')

    if not address_id:
        flash('Vui lòng chọn địa chỉ giao hàng!')
        return redirect(url_for('view_cart'))

    conn = get_db_connection()
    user_id = get_current_user_id(conn)
    if not user_id:
        conn.close()
        flash('Vui lòng đăng nhập lại để đặt hàng!')
        return redirect(url_for('login'))

    # 1. Lấy thông tin địa chỉ ghép thành 1 chuỗi để lưu vào ticket đơn hàng
    addr = conn.execute('SELECT * FROM addresses WHERE id = ? AND user_id = ?', (address_id, user_id)).fetchone()
    if not addr:
        conn.close()
        flash('Địa chỉ giao hàng không hợp lệ!')
        return redirect(url_for('view_cart'))
    customer_info = f"{addr['receiver_name']} | {addr['phone']} | {addr['street']}, {addr['district']}, {addr['province']}"

    # 2. Tạo mã đơn hàng ngẫu nhiên     
    order_code = f"ORD-{random.randint(1000, 9999)}"

    # 3. Tạo Đơn hàng
    conn.execute('''
        INSERT INTO orders (order_code, user_id, customer_info, total_price) 
        VALUES (?, ?, ?, ?)
    ''', (order_code, user_id, customer_info, total_price))

    # 4. Xóa giỏ hàng của user sau khi đặt thành công
    conn.execute('DELETE FROM cart WHERE user_id = ?', (user_id,))
    conn.commit()
    conn.close()

    log_behavior(user_id, 'place_order', order_code)
    flash(f'🎉 Đặt hàng thành công! Mã đơn của bạn là: {order_code}')
    return redirect(url_for('my_orders'))


@app.route('/my_orders')
def my_orders():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    conn = get_db_connection()
    user_id = get_current_user_id(conn)
    if not user_id:
        conn.close()
        flash('Vui lòng đăng nhập lại để xem đơn hàng!')
        return redirect(url_for('login'))

    orders = conn.execute('SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC', (user_id,)).fetchall()
    conn.close()

    order_content = '''
    {% block content %}
    <div style="background: #fff; padding: 30px; border-radius: 8px; max-width: 1000px; margin: 0 auto; box-shadow: 0 2px 10px rgba(0,0,0,0.05);">
        <h2>📦 Trạng Thái Đơn Đặt Hàng Của Bạn</h2>
        <table style="width: 100%; border-collapse: collapse; margin-top: 20px;">
            <thead style="background: #f8f9fa;">
                <tr>
                    <th style="padding: 12px; border: 1px solid #ddd;">Mã Đơn</th>
                    <th style="padding: 12px; border: 1px solid #ddd;">Ngày đặt</th>
                    <th style="padding: 12px; border: 1px solid #ddd;">Tổng tiền</th>
                    <th style="padding: 12px; border: 1px solid #ddd;">Trạng thái</th>
                    <th style="padding: 12px; border: 1px solid #ddd;">Thao tác</th>
                </tr>
            </thead>
            <tbody>
                {% for o in orders %}
                <tr style="text-align: center;">
                    <td style="padding: 12px; border: 1px solid #ddd; font-weight: bold;">{{ o['order_code'] }}</td>
                    <td style="padding: 12px; border: 1px solid #ddd;">{{ o['created_at'].split()[0] }}</td>
                    <td style="padding: 12px; border: 1px solid #ddd; color: #dc3545; font-weight: bold;">{{ "{:,.0f}".format(o['total_price']) }}đ</td>
                    <td style="padding: 12px; border: 1px solid #ddd;">
                        <span style="padding: 4px 8px; border-radius: 4px; font-weight: bold; font-size: 13px;
                            {% if o['status'] == 'Đang xử lý' %} background:#fff3cd; color:#856404;
                            {% elif o['status'] == 'Đang giao' %} background:#cce5ff; color:#004085;
                            {% elif o['status'] == 'Đã hoàn thành' %} background:#d4edda; color:#155724;
                            {% else %} background:#f8d7da; color:#721c24; {% endif %}">
                            {{ o['status'] }}
                        </span>
                        {% if o['cancel_requested'] and o['status'] not in ['Đã hoàn thành', 'Đã hủy'] %}
                        <div style="margin-top: 6px; color:#dc3545; font-size:12px; font-weight:bold;">Đã gửi yêu cầu hủy</div>
                        {% endif %}
                    </td>
                    <td style="padding: 12px; border: 1px solid #ddd;">
                        {% if o['cancel_requested'] and o['status'] not in ['Đã hoàn thành', 'Đã hủy'] %}
                        <span style="color:#dc3545; font-size:13px; font-weight:bold;">Chờ admin xử lý</span>
                        {% elif o['status'] in ['Đang xử lý', 'Đang giao'] %}
                        <form action="/cancel_order/{{ o['id'] }}" method="POST" onsubmit="return confirm('Bạn muốn gửi yêu cầu hủy đơn này đến admin?');">
                            <button type="submit" style="background:#dc3545; color:white; border:none; padding:6px 12px; border-radius:4px; cursor:pointer;">Gửi yêu cầu hủy</button>
                        </form>
                        {% else %}
                        <span style="color: #999; font-size: 13px;">Không thể hủy</span>
                        {% endif %}
                    </td>
                </tr>
                {% else %}
                <tr><td colspan="5" style="padding: 20px; text-align: center;">Bạn chưa có đơn hàng nào.</td></tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
    {% endblock %}
    '''
    return render_template_string(HTML_BASE.replace('{% block content %}{% endblock %}', order_content),
                                  orders=orders, request=request)


@app.route('/cancel_order/<int:order_id>', methods=['POST'])
def cancel_order(order_id):
    if 'user_id' not in session: return redirect(url_for('login'))

    conn = get_db_connection()
    result = conn.execute("""
        UPDATE orders
        SET cancel_requested = 1
        WHERE id = ?
          AND user_id = ?
          AND status IN ('Đang xử lý', 'Đang giao')
          AND COALESCE(cancel_requested, 0) = 0
    """, (order_id, session['user_id']))
    conn.commit()
    conn.close()

    if result.rowcount:
        flash('Đã gửi yêu cầu hủy đơn đến admin!')
    else:
        flash('Không thể gửi yêu cầu hủy cho đơn hàng này!')
    return redirect(url_for('my_orders'))


@app.route('/admin/update_order/<int:order_id>', methods=['POST'])
def update_order_status(order_id):
    if session.get('role') != 'admin': return {"error": "Unauthorized"}, 403

    new_status = request.form.get('status')
    conn = get_db_connection()

    # Lấy thông tin đơn hàng và user
    order = conn.execute('SELECT * FROM orders WHERE id = ?', (order_id,)).fetchone()

    success = False
    if apply_order_status_change(conn, order, new_status):
        conn.commit()
        success = True
    conn.close()
    
    if success:
        return {"success": True}
    else:
        return {"success": False, "message": "Trạng thái đơn hàng không hợp lệ!"}, 400


@app.route('/admin/delete/<int:product_id>')
def delete_product(product_id):
    if session.get('role') != 'admin':
        return redirect(url_for('index'))

    conn = get_db_connection()
    product = conn.execute('SELECT image_url FROM products WHERE product_id = ?', (product_id,)).fetchone()
    conn.execute('DELETE FROM cart WHERE product_id = ?', (product_id,))
    conn.execute('DELETE FROM reviews WHERE product_id = ?', (product_id,))
    conn.execute('DELETE FROM products WHERE product_id = ?', (product_id,))
    conn.commit()
    conn.close()

    if product and product['image_url'] and product['image_url'].startswith(f'{UPLOAD_URL_PREFIX}/'):
        filename = product['image_url'].rsplit('/', 1)[-1]
        filepath = os.path.abspath(os.path.join(UPLOAD_FOLDER, filename))
        upload_root = os.path.abspath(UPLOAD_FOLDER)
        if filepath.startswith(upload_root + os.sep) and os.path.exists(filepath):
            try:
                os.remove(filepath)
            except OSError as e:
                print("Không thể xóa file ảnh sản phẩm:", e)

    flash('Đã xóa sản phẩm thành công!')
    return redirect(url_for('admin'))


@app.route('/admin/delete_banner/<int:banner_id>')
def delete_banner(banner_id):
    if session.get('role') != 'admin':
        return redirect(url_for('index'))

    conn = get_db_connection()
    conn.execute('DELETE FROM banners WHERE id = ?', (banner_id,))
    conn.commit()
    conn.close()

    flash('Đã gỡ bỏ tấm banner thành công!')
    return redirect(url_for('admin'))


if __name__ == '__main__':
    init_db()
    app.run(debug=True, port=5000)

