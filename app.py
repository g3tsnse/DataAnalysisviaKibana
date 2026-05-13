from flask import Flask, jsonify, request, session, render_template, redirect, url_for
from flask_bcrypt import generate_password_hash, check_password_hash
from models import db, User
from elasticsearch import Elasticsearch
from functools import wraps
import os

app = Flask(__name__)
app.secret_key = 'prodazhi_pro_secret_key_2025'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///dashboard.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db.init_app(app)

ES_HOST = os.environ.get('ES_HOST', 'http://localhost:9200')
es = Elasticsearch([ES_HOST])
INDEX = 'vanzari'

# ── Helpers ──────────────────────────────────────────────────────────────────

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login_page'))
        return f(*args, **kwargs)
    return decorated

def api_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'error': 'Unauthorized'}), 401
        return f(*args, **kwargs)
    return decorated

# ── Pages ────────────────────────────────────────────────────────────────────

@app.route('/')
def index():
    return redirect(url_for('dashboard') if 'user_id' in session else url_for('login_page'))

@app.route('/login')
def login_page():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return render_template('auth.html')

@app.route('/dashboard')
@login_required
def dashboard():
    return render_template('dashboard.html', username=session.get('username', ''))

# ── Auth ─────────────────────────────────────────────────────────────────────

@app.route('/api/register', methods=['POST'])
def register():
    data = request.json or {}
    if not data.get('username') or not data.get('password'):
        return jsonify({'error': 'Необходимо указать логин и пароль'}), 400
    if User.query.filter_by(username=data['username']).first():
        return jsonify({'error': 'Пользователь уже существует'}), 409
    hashed = generate_password_hash(data['password']).decode('utf-8')
    db.session.add(User(username=data['username'], password=hashed))
    db.session.commit()
    return jsonify({'message': 'Пользователь создан'})

@app.route('/api/login', methods=['POST'])
def login():
    data = request.json or {}
    user = User.query.filter_by(username=data.get('username', '')).first()
    if user and check_password_hash(user.password, data.get('password', '')):
        session['user_id'] = user.id
        session['username'] = user.username
        return jsonify({'message': 'Вход выполнен', 'username': user.username})
    return jsonify({'error': 'Неверный логин или пароль'}), 401

@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'message': 'Выход выполнен'})

# ── Elasticsearch helpers ────────────────────────────────────────────────────

def es_search(**kwargs):
    """Совместимый вызов ES для версий 7 и 8"""
    try:
        return es.search(index=INDEX, **kwargs)
    except TypeError:
        # fallback для старых версий клиента
        body = {}
        for k in ('aggs', 'query', 'size', 'sort'):
            if k in kwargs:
                body[k] = kwargs[k]
        return es.search(index=INDEX, body=body)

# ── API: сводка KPI ──────────────────────────────────────────────────────────

@app.route('/api/stats/summary')
@api_auth
def stats_summary():
    res = es_search(
        size=0,
        aggs={
            'total_revenue': {'sum':   {'field': 'valoare_totala'}},
            'total_orders':  {'value_count': {'field': 'id_comanda'}},
            'avg_order':     {'avg':   {'field': 'valoare_totala'}},
            'total_items':   {'sum':   {'field': 'cantitate'}}
        }
    )
    a = res['aggregations']
    return jsonify({
        'total_revenue':   round(a['total_revenue']['value'], 2),
        'total_orders':    a['total_orders']['value'],
        'avg_order_value': round(a['avg_order']['value'], 2),
        'total_items':     int(a['total_items']['value'])
    })

# ── API: по категориям ───────────────────────────────────────────────────────

@app.route('/api/charts/by_category')
@api_auth
def by_category():
    res = es_search(
        size=0,
        aggs={'cats': {
            'terms': {'field': 'categorie.keyword', 'size': 20},
            'aggs':  {'rev': {'sum': {'field': 'valoare_totala'}}}
        }}
    )
    buckets = res['aggregations']['cats']['buckets']
    return jsonify({
        'labels': [b['key'] for b in buckets],
        'values': [round(b['rev']['value'], 2) for b in buckets]
    })

# ── API: по дням (линейный/бар) ───────────────────────────────────────────────

@app.route('/api/charts/by_date')
@api_auth
def by_date():
    res = es_search(
        size=0,
        aggs={'days': {
            'date_histogram': {
                'field': 'data',
                'calendar_interval': 'day',
                'format': 'yyyy-MM-dd'
            },
            'aggs': {
                'rev':    {'sum':         {'field': 'valoare_totala'}},
                'orders': {'value_count': {'field': 'id_comanda'}}
            }
        }}
    )
    buckets = res['aggregations']['days']['buckets']
    return jsonify({
        'dates':   [b['key_as_string'] for b in buckets],
        'revenue': [round(b['rev']['value'], 2) for b in buckets],
        'orders':  [b['orders']['value'] for b in buckets]
    })

# ── API: по городам ───────────────────────────────────────────────────────────

@app.route('/api/charts/by_city')
@api_auth
def by_city():
    res = es_search(
        size=0,
        aggs={'cities': {
            'terms': {'field': 'oras.keyword', 'size': 20},
            'aggs':  {'rev': {'sum': {'field': 'valoare_totala'}},
                      'orders': {'value_count': {'field': 'id_comanda'}}}
        }}
    )
    buckets = res['aggregations']['cities']['buckets']
    return jsonify({
        'labels':  [b['key'] for b in buckets],
        'values':  [round(b['rev']['value'], 2) for b in buckets],
        'orders':  [b['orders']['value'] for b in buckets]
    })

# ── API: по товарам ───────────────────────────────────────────────────────────

@app.route('/api/charts/by_product')
@api_auth
def by_product():
    res = es_search(
        size=0,
        aggs={'prods': {
            'terms': {'field': 'produs.keyword', 'size': 20,
                      'order': {'rev': 'desc'}},
            'aggs':  {'rev': {'sum': {'field': 'valoare_totala'}},
                      'qty': {'sum': {'field': 'cantitate'}}}
        }}
    )
    buckets = res['aggregations']['prods']['buckets']
    return jsonify({
        'labels':   [b['key'] for b in buckets],
        'revenue':  [round(b['rev']['value'], 2) for b in buckets],
        'quantity': [int(b['qty']['value']) for b in buckets]
    })

# ── API: heatmap город × товар ────────────────────────────────────────────────

@app.route('/api/charts/heatmap')
@api_auth
def heatmap():
    res = es_search(
        size=0,
        aggs={'cities': {
            'terms': {'field': 'oras.keyword', 'size': 20},
            'aggs':  {'prods': {
                'terms': {'field': 'produs.keyword', 'size': 20},
                'aggs':  {'rev': {'sum': {'field': 'valoare_totala'}}}
            }}
        }}
    )
    products_set, city_data = set(), {}
    for cb in res['aggregations']['cities']['buckets']:
        city = cb['key']
        city_data[city] = {}
        for pb in cb['prods']['buckets']:
            products_set.add(pb['key'])
            city_data[city][pb['key']] = round(pb['rev']['value'], 2)

    cities   = list(city_data.keys())
    products = sorted(products_set)
    matrix   = [[city_data[c].get(p, 0) for p in products] for c in cities]
    return jsonify({'cities': cities, 'products': products, 'matrix': matrix})

# ── API: по месяцам ───────────────────────────────────────────────────────────

@app.route('/api/charts/by_month')
@api_auth
def by_month():
    res = es_search(
        size=0,
        aggs={'months': {
            'date_histogram': {
                'field': 'data',
                'calendar_interval': 'month',
                'format': 'yyyy-MM'
            },
            'aggs': {'rev': {'sum': {'field': 'valoare_totala'}}}
        }}
    )
    buckets = res['aggregations']['months']['buckets']
    return jsonify({
        'labels': [b['key_as_string'] for b in buckets],
        'values': [round(b['rev']['value'], 2) for b in buckets]
    })

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True, port=5000)
