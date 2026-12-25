import os
import secrets
import json
import ctypes
import pyodbc
from decimal import Decimal
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session
from werkzeug.security import generate_password_hash, check_password_hash
import project_api as api

app = Flask(__name__)
app.config['SECRET_KEY'] = 'tactical-airsoft-secret-2026'

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, 'Database_SK.accdb')
USERS_FILE = os.path.join(BASE_DIR, 'users.json')


@app.template_filter('money')
def format_money(value):
    if isinstance(value, (Decimal, float, int)):
        return f"{float(value):.2f}"
    return value


def get_db_connection():
    buf = ctypes.create_unicode_buffer(512)
    ctypes.windll.kernel32.GetShortPathNameW(DB_PATH, buf, 512)
    safe_path = buf.value if buf.value else DB_PATH

    conn_str = (
        r'DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};'
        f'DBQ={safe_path};'
    )
    return pyodbc.connect(conn_str)


def fetch_all_dict(cursor):
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def load_users():
    if not os.path.exists(USERS_FILE):
        default_users = {
            "admin": {"password": generate_password_hash("admin"), "role": "admin", "igrok_id": 1},
            "komar": {"password": generate_password_hash("1234"), "role": "user", "igrok_id": 1}
        }
        with open(USERS_FILE, 'w', encoding='utf-8') as f:
            json.dump(default_users, f, ensure_ascii=False, indent=4)
        return default_users
    with open(USERS_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_users(users):
    with open(USERS_FILE, 'w', encoding='utf-8') as f:
        json.dump(users, f, ensure_ascii=False, indent=4)


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'username' not in session:
            flash('Требуется авторизация бойца или командира.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if session.get('role') != 'admin':
            flash('Доступ запрещен! Раздел только для Администратора.', 'danger')
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function


TABLES_META = {
    'TovarISnaryajenie': {'title': 'Снаряжение и Аренда', 'user_access': True},
    'ZayavkaNaIgry': {'title': 'Заявки на игры', 'user_access': True},
    'Scenarii': {'title': 'Сценарии игр', 'user_access': True},
    'IgrovayaSessiya': {'title': 'Игровые сессии', 'user_access': True},
    'ChekMagazinaIProkata': {'title': 'Мои чеки / Прокат', 'user_access': True},
    'Igrok': {'title': 'Игроки клуба', 'user_access': False},
    'Sotrydnik': {'title': 'Сотрудники', 'user_access': False},
    'Postavwik': {'title': 'Поставщики', 'user_access': False},
    'Postavka': {'title': 'Поставки на склад', 'user_access': False},
}


@app.context_processor
def inject_menu():
    role = session.get('role')
    if role == 'admin':
        allowed = TABLES_META
    elif role == 'user':
        allowed = {k: v for k, v in TABLES_META.items() if v['user_access']}
    else:
        allowed = {}
    return dict(allowed_tables=allowed)


@app.route('/')
def index():
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM [IgrovayaSessiya]")
    sessii_raw = cursor.fetchall()

    cursor.execute("SELECT * FROM [Scenarii]")
    scenarii_raw = cursor.fetchall()
    conn.close()

    scenarii_map = {row[0]: row for row in scenarii_raw}
    sessii = []
    for s in sessii_raw:
        sc = scenarii_map.get(s[1], [0, 'Сценарий', 'Бой', '2 часа', '16+'])
        usd_info = api.load_extra(api.price_usd, float(s[4]))
        sessii.append({
            'КодСессии': s[0],
            'НомерПолигона': s[2],
            'ДатаВремя': s[3],
            'БазоваяСтоимость': s[4],
            'ЦенаUSD': usd_info.get('text') or usd_info.get('error'),
            'Название': sc[1],
            'ТипИгры': sc[2],
            'Продолжительность': sc[3],
            'ВозрастноеОграничение': sc[4]
        })

    weather_info = api.load_extra(api.weather, 56.85, 53.20)
    return render_template('index.html', sessii=sessii, weather=weather_info)


@app.route('/book', methods=['POST'])
@app.route('/book/<int:sessiya_id>', methods=['POST'])
@login_required
def book_game(sessiya_id=None):
    if sessiya_id is None:
        sessiya_id = int(request.form.get('sessiya_id', 1))
    komanda = request.form.get('komanda') or 'Одиночка'
    igrok_id = int(session.get('igrok_id', 1))
    now_dt = datetime.now().replace(microsecond=0)
    now_str = now_dt.strftime('%d.%m.%Y')
    bron_code = f'BR-{secrets.token_hex(3).upper()}'
    qr_code = f'QR-{now_dt.year}-{secrets.token_hex(4).upper()}'

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        # 1. Узнаем стоимость игровой сессии
        cursor.execute("SELECT * FROM [IgrovayaSessiya]")
        summa = 0
        for r in cursor.fetchall():
            if int(r[0]) == int(sessiya_id):
                summa = float(r[4])
                break

        # 2. Проверяем реальный ID игрока
        cursor.execute("SELECT * FROM [Igrok]")
        igroki_ids = [int(r[0]) for r in cursor.fetchall()]
        if igrok_id not in igroki_ids and igroki_ids:
            igrok_id = igroki_ids[0]

        # 3. Записываем заявку в ZayavkaNaIgry
        cursor.execute("SELECT * FROM [ZayavkaNaIgry]")
        cols = [c[0] for c in cursor.description]
        insert_sql = (
            f"INSERT INTO [ZayavkaNaIgry] "
            f"([{cols[1]}], [{cols[2]}], [{cols[3]}], [{cols[4]}], [{cols[5]}], [{cols[6]}], [{cols[7]}], [{cols[8]}]) "
            f"VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
        )
        cursor.execute(insert_sql, (int(sessiya_id), igrok_id, komanda, 'одобренно', now_str, summa, bron_code, qr_code))

        # 4. Пробиваем чек за участие в игре в ChekMagazinaIProkata
        cursor.execute("SELECT * FROM [TovarISnaryajenie]")
        tov_row = cursor.fetchone()
        artikul_id = int(tov_row[0]) if tov_row else 1

        cursor.execute("SELECT * FROM [Sotrydnik]")
        sot_row = cursor.fetchone()
        sotrudnik_id = int(sot_row[0]) if sot_row else 1

        cursor.execute("SELECT * FROM [ChekMagazinaIProkata]")
        c_cols = [c[0] for c in cursor.description]
        chek_sql = (
            f"INSERT INTO [ChekMagazinaIProkata] "
            f"([{c_cols[1]}], [{c_cols[2]}], [{c_cols[3]}], [{c_cols[4]}], [{c_cols[5]}], [{c_cols[6]}], [{c_cols[7]}]) "
            f"VALUES (?, ?, ?, ?, ?, ?, ?)"
        )
        cursor.execute(chek_sql, (artikul_id, igrok_id, sotrudnik_id, 1, summa, now_dt, 'Карта'))

        conn.commit()
        flash(f'Заявка принята (бронь {bron_code}), а чек на сумму {summa:.2f} руб. добавлен в «Мои чеки / Прокат»!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Ошибка при оформлении заявки и чека: {e}', 'danger')
    finally:
        conn.close()

    return redirect(url_for('single_table', table_name='ZayavkaNaIgry'))

@app.route('/rent/<int:artikul>', methods=['POST'])
@login_required
def rent_item(artikul):
    qty = int(request.form.get('kolichestvo', 1))
    sposob = request.form.get('sposob_oplaty', 'Карта')
    igrok_id = int(session.get('igrok_id', 1))
    now_dt = datetime.now().replace(microsecond=0)

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT * FROM [TovarISnaryajenie]")
        t_cols = [c[0] for c in cursor.description]
        tovar = None
        for r in cursor.fetchall():
            if int(r[0]) == int(artikul):
                tovar = r
                break

        if not tovar or int(tovar[4]) < qty:
            flash('Недостаточно снаряжения на складе!', 'danger')
            return redirect(url_for('single_table', table_name='TovarISnaryajenie'))

        cursor.execute("SELECT * FROM [Sotrydnik]")
        sot_row = cursor.fetchone()
        sotrudnik_id = int(sot_row[0]) if sot_row else 1

        cursor.execute("SELECT * FROM [Igrok]")
        igroki_ids = [int(r[0]) for r in cursor.fetchall()]
        if igrok_id not in igroki_ids and igroki_ids:
            igrok_id = igroki_ids[0]

        total_sum = float(tovar[3]) * qty

        cursor.execute("SELECT * FROM [ChekMagazinaIProkata]")
        c_cols = [c[0] for c in cursor.description]
        
        insert_sql = (
            f"INSERT INTO [ChekMagazinaIProkata] "
            f"([{c_cols[1]}], [{c_cols[2]}], [{c_cols[3]}], [{c_cols[4]}], [{c_cols[5]}], [{c_cols[6]}], [{c_cols[7]}]) "
            f"VALUES (?, ?, ?, ?, ?, ?, ?)"
        )
        cursor.execute(insert_sql, (int(artikul), int(igrok_id), int(sotrudnik_id), int(qty), total_sum, now_dt, str(sposob)))

        new_stock = int(tovar[4]) - qty
        cursor.execute(
            f"UPDATE [TovarISnaryajenie] SET [{t_cols[4]}] = ? WHERE [{t_cols[0]}] = ?",
            (new_stock, int(artikul))
        )
        conn.commit()
        flash(f'Успешно! Оформлен чек на «{tovar[1]}» ({qty} шт.) на сумму {total_sum:.2f} руб.', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Ошибка Access при создании чека: {e}', 'danger')
    finally:
        conn.close()

    return redirect(url_for('single_table', table_name='ChekMagazinaIProkata'))


@app.route('/table/<table_name>')
@login_required
def single_table(table_name):
    if table_name not in TABLES_META:
        flash('Таблица не найдена.', 'danger')
        return redirect(url_for('index'))

    role = session.get('role')
    if role != 'admin' and not TABLES_META[table_name]['user_access']:
        flash('У вас нет доступа к этой служебной таблице.', 'danger')
        return redirect(url_for('index'))

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(f"SELECT * FROM [{table_name}]")
    columns = [col[0] for col in cursor.description]
    rows = cursor.fetchall()

    # Если открыта страница заявок, подгружаем список игр для формы записи
    available_sessions = []
    if table_name == 'ZayavkaNaIgry':
        cursor.execute("SELECT * FROM [Scenarii]")
        sc_map = {int(r[0]): r[1] for r in cursor.fetchall()}
        cursor.execute("SELECT * FROM [IgrovayaSessiya]")
        for s in cursor.fetchall():
            available_sessions.append({
                'id': s[0],
                'name': sc_map.get(int(s[1]), 'Операция'),
                'poligon': s[2],
                'date': s[3],
                'price': s[4]
            })

    conn.close()

    if role == 'user':
        igrok_id = int(session.get('igrok_id', 1))
        if table_name == 'ZayavkaNaIgry':
            rows = [r for r in rows if int(r[2]) == igrok_id]
        elif table_name == 'ChekMagazinaIProkata':
            rows = [r for r in rows if int(r[2]) == igrok_id]

    return render_template(
        'table_page.html',
        table_name=table_name,
        table_title=TABLES_META[table_name]['title'],
        columns=columns,
        rows=rows,
        available_sessions=available_sessions
    )


@app.route('/add_record/<table_name>', methods=['POST'])
@admin_required
def add_record(table_name):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(f"SELECT * FROM [{table_name}]")
        cols = [c[0] for c in cursor.description]
        values = [request.form.get(col, '') for col in cols[1:]]
        placeholders = ', '.join(['?'] * len(cols[1:]))
        col_names = ', '.join([f'[{c}]' for c in cols[1:]])
        cursor.execute(f"INSERT INTO [{table_name}] ({col_names}) VALUES ({placeholders})", values)
        conn.commit()
        flash(f'Новая запись добавлена в «{TABLES_META[table_name]["title"]}»!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Ошибка при добавлении: {e}', 'danger')
    finally:
        conn.close()

    return redirect(url_for('single_table', table_name=table_name))

@app.route('/delete_record/<table_name>/<int:record_id>', methods=['POST'])
@admin_required
def delete_record(table_name, record_id):
    if table_name not in TABLES_META:
        flash('Раздел не найден.', 'danger')
        return redirect(url_for('index'))

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(f"SELECT * FROM [{table_name}]")
        pk_col = cursor.description[0][0]
        cursor.execute(f"DELETE FROM [{table_name}] WHERE [{pk_col}] = ?", (record_id,))
        conn.commit()
        flash('Запись успешно удалена!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Невозможно удалить запись (возможно, она связана с другими разделами): {e}', 'danger')
    finally:
        conn.close()

    return redirect(url_for('single_table', table_name=table_name))

@app.route('/queries', methods=['GET', 'POST'])
@admin_required
def queries_view():
    query_type = request.form.get('query_type', 'q1')
    min_price = float(request.form.get('min_price', 1000))

    conn = get_db_connection()
    cursor = conn.cursor()

    def get_table(name):
        cursor.execute(f"SELECT * FROM [{name}]")
        return cursor.fetchall()

    columns = []
    results = []
    title = ""

    if query_type == 'q1':
        title = "1. Сводка заявок на игры (Игрок + Сценарий + Полигон + Сумма)"
        columns = ['№ Заявки', 'Позывной', 'ФИО Игрока', 'Сценарий', 'Полигон', 'Команда', 'Статус', 'Сумма (руб)']
        igroki = {r[0]: r for r in get_table('Igrok')}
        scenarii = {r[0]: r for r in get_table('Scenarii')}
        sessii = {r[0]: r for r in get_table('IgrovayaSessiya')}
        for z in get_table('ZayavkaNaIgry'):
            igr = igroki.get(z[2], [0, 'Неизвестно', '—'])
            ses = sessii.get(z[1], [0, 0, '—'])
            sc = scenarii.get(ses[1], [0, '—'])
            results.append([z[0], igr[2], igr[1], sc[1], ses[2], z[3], z[4], z[6]])

    elif query_type == 'q2':
        title = f"2. Снаряжение и товары дороже {min_price:.2f} руб. в наличии"
        columns = ['Артикул', 'Наименование', 'Категория', 'Цена (руб)', 'Остаток на складе']
        for t in get_table('TovarISnaryajenie'):
            if float(t[3]) >= min_price and int(t[4]) > 0:
                results.append([t[0], t[1], t[2], t[3], t[4]])
        results.sort(key=lambda x: float(x[3]), reverse=True)

    elif query_type == 'q3':
        title = "3. Выручка магазина и проката по сотрудникам"
        columns = ['Код', 'ФИО Сотрудника', 'Должность', 'Кол-во чеков', 'Общая выручка (руб)']
        cheki = get_table('ChekMagazinaIProkata')
        for s in get_table('Sotrydnik'):
            s_cheki = [c for c in cheki if c[3] == s[0]]
            total = sum(float(c[5]) for c in s_cheki)
            results.append([s[0], s[1], s[2], len(s_cheki), total])

    elif query_type == 'q4':
        title = "4. Журнал поставок от поставщиков"
        columns = ['№ Поставки', 'Поставщик', 'Товар', 'Дата', 'Сумма поставки (руб)']
        postavwiki = {r[0]: r for r in get_table('Postavwik')}
        tovary = {r[0]: r for r in get_table('TovarISnaryajenie')}
        for p in get_table('Postavka'):
            post = postavwiki.get(p[1], [0, '—'])
            tov = tovary.get(p[2], [0, '—'])
            results.append([p[0], post[1], tov[1], p[3], p[4]])

    elif query_type == 'q5':
        title = "5. Рейтинг бойцов по количеству бонусов"
        columns = ['Позывной', 'ФИО', 'Телефон', 'Бонусы']
        for i in get_table('Igrok'):
            results.append([i[2], i[1], i[3], i[5]])
        results.sort(key=lambda x: int(x[3] or 0), reverse=True)

    conn.close()
    return render_template('queries.html', columns=columns, results=results, title=title, query_type=query_type, min_price=min_price)


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        role = request.form['role']
        admin_code = request.form.get('admin_code', '')
        fio = request.form['fio']
        pozyvnoy = request.form['pozyvnoy']
        telefon = request.form.get('telefon', '')
        email = request.form.get('email', '')

        users = load_users()
        if username in users:
            flash('Такой логин уже занят!', 'danger')
            return redirect(url_for('register'))

        if role == 'admin' and admin_code != 'STALKER2026':
            flash('Неверный секретный код штаба! (Код: STALKER2026)', 'danger')
            return redirect(url_for('register'))

        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM [Igrok]")
        cols = [c[0] for c in cursor.description]
        cursor.execute(
            f"INSERT INTO [Igrok] ([{cols[1]}], [{cols[2]}], [{cols[3]}], [{cols[4]}], [{cols[5]}]) VALUES (?, ?, ?, ?, ?)",
            (fio, pozyvnoy, telefon, email, 100)
        )
        conn.commit()
        cursor.execute(f"SELECT MAX([{cols[0]}]) FROM [Igrok]")
        new_igrok_id = cursor.fetchone()[0]
        conn.close()

        users[username] = {
            "password": generate_password_hash(password),
            "role": role,
            "igrok_id": new_igrok_id
        }
        save_users(users)
        flash('Регистрация успешна! Выполните вход.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        users = load_users()

        if username in users and check_password_hash(users[username]['password'], password):
            session['username'] = username
            session['role'] = users[username]['role']
            session['igrok_id'] = users[username]['igrok_id']
            flash(f'Добро пожаловать, {username}!', 'success')
            return redirect(url_for('index'))
        flash('Неверный логин или пароль!', 'danger')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('Вы вышли из системы.', 'info')
    return redirect(url_for('index'))


if __name__ == '__main__':
    app.run(debug=True)
