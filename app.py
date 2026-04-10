from flask import Flask, jsonify, request, render_template
import sqlite3
import os
from datetime import datetime

app = Flask(__name__)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'books.db')


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with get_db() as conn:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                author TEXT NOT NULL,
                type TEXT NOT NULL CHECK(type IN ('ebook', 'audiobook')),
                total_length INTEGER NOT NULL,
                current_progress INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'not_started',
                rating INTEGER CHECK(rating IS NULL OR (rating BETWEEN 1 AND 5)),
                notes TEXT DEFAULT '',
                color TEXT DEFAULT '#6366f1',
                created_at TEXT DEFAULT (datetime('now')),
                completed_at TEXT
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
                date TEXT NOT NULL,
                amount INTEGER NOT NULL,
                notes TEXT DEFAULT '',
                created_at TEXT DEFAULT (datetime('now'))
            )
        ''')
        conn.commit()


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/books', methods=['GET'])
def get_books():
    with get_db() as conn:
        books = conn.execute('SELECT * FROM books ORDER BY created_at DESC').fetchall()
        return jsonify([dict(b) for b in books])


@app.route('/api/books', methods=['POST'])
def add_book():
    data = request.json
    if not data or not data.get('title') or not data.get('author'):
        return jsonify({'error': 'title and author are required'}), 400
    with get_db() as conn:
        cursor = conn.execute(
            '''INSERT INTO books (title, author, type, total_length, current_progress, color)
               VALUES (?, ?, ?, ?, ?, ?)''',
            (
                data['title'].strip(),
                data['author'].strip(),
                data.get('type', 'ebook'),
                int(data.get('total_length', 1)),
                int(data.get('current_progress', 0)),
                data.get('color', '#6366f1'),
            ),
        )
        conn.commit()
        book = conn.execute('SELECT * FROM books WHERE id = ?', (cursor.lastrowid,)).fetchone()
        return jsonify(dict(book)), 201


@app.route('/api/books/<int:book_id>', methods=['PUT'])
def update_book(book_id):
    data = request.json
    allowed = ['title', 'author', 'type', 'total_length', 'current_progress',
               'status', 'rating', 'notes', 'color', 'completed_at']
    fields, values = [], []
    for field in allowed:
        if field in data:
            fields.append(f'{field} = ?')
            values.append(data[field])
    if not fields:
        return jsonify({'error': 'No valid fields to update'}), 400
    values.append(book_id)
    with get_db() as conn:
        conn.execute(f'UPDATE books SET {", ".join(fields)} WHERE id = ?', values)
        conn.commit()
        book = conn.execute('SELECT * FROM books WHERE id = ?', (book_id,)).fetchone()
        if not book:
            return jsonify({'error': 'Not found'}), 404
        return jsonify(dict(book))


@app.route('/api/books/<int:book_id>', methods=['DELETE'])
def delete_book(book_id):
    with get_db() as conn:
        conn.execute('DELETE FROM books WHERE id = ?', (book_id,))
        conn.commit()
        return jsonify({'success': True})


@app.route('/api/books/<int:book_id>/sessions', methods=['GET'])
def get_sessions(book_id):
    with get_db() as conn:
        sessions = conn.execute(
            'SELECT * FROM sessions WHERE book_id = ? ORDER BY date DESC, created_at DESC',
            (book_id,),
        ).fetchall()
        return jsonify([dict(s) for s in sessions])


@app.route('/api/books/<int:book_id>/sessions', methods=['POST'])
def add_session(book_id):
    data = request.json
    with get_db() as conn:
        book = conn.execute('SELECT * FROM books WHERE id = ?', (book_id,)).fetchone()
        if not book:
            return jsonify({'error': 'Book not found'}), 404

        amount = int(data.get('amount', 0))
        conn.execute(
            'INSERT INTO sessions (book_id, date, amount, notes) VALUES (?, ?, ?, ?)',
            (book_id, data.get('date', datetime.now().strftime('%Y-%m-%d')), amount, data.get('notes', '')),
        )

        new_progress = min(book['current_progress'] + amount, book['total_length'])
        status = book['status']
        completed_at = book['completed_at']

        if new_progress >= book['total_length']:
            status = 'completed'
            if not completed_at:
                completed_at = datetime.now().isoformat()
        elif new_progress > 0:
            status = 'reading'

        conn.execute(
            'UPDATE books SET current_progress = ?, status = ?, completed_at = ? WHERE id = ?',
            (new_progress, status, completed_at, book_id),
        )
        conn.commit()

        book = conn.execute('SELECT * FROM books WHERE id = ?', (book_id,)).fetchone()
        return jsonify(dict(book)), 201


@app.route('/api/sessions/<int:session_id>', methods=['DELETE'])
def delete_session(session_id):
    with get_db() as conn:
        conn.execute('DELETE FROM sessions WHERE id = ?', (session_id,))
        conn.commit()
        return jsonify({'success': True})


@app.route('/api/stats', methods=['GET'])
def get_stats():
    with get_db() as conn:
        def scalar(sql, *args):
            row = conn.execute(sql, args).fetchone()
            return list(row)[0] if row else 0

        total      = scalar('SELECT COUNT(*) FROM books')
        completed  = scalar("SELECT COUNT(*) FROM books WHERE status = 'completed'")
        reading    = scalar("SELECT COUNT(*) FROM books WHERE status = 'reading'")
        ebooks     = scalar("SELECT COUNT(*) FROM books WHERE type = 'ebook'")
        audiobooks = scalar("SELECT COUNT(*) FROM books WHERE type = 'audiobook'")
        pages      = scalar("SELECT COALESCE(SUM(current_progress),0) FROM books WHERE type = 'ebook'")
        minutes    = scalar("SELECT COALESCE(SUM(current_progress),0) FROM books WHERE type = 'audiobook'")
        avg_row    = conn.execute('SELECT AVG(rating) FROM books WHERE rating IS NOT NULL').fetchone()
        avg_rating = round(list(avg_row)[0], 1) if avg_row and list(avg_row)[0] else None

        return jsonify({
            'total': total,
            'completed': completed,
            'reading': reading,
            'ebooks': ebooks,
            'audiobooks': audiobooks,
            'pages_read': pages,
            'hours_listened': round(minutes / 60, 1),
            'avg_rating': avg_rating,
        })


if __name__ == '__main__':
    init_db()
    print('\n  BookTracker running at http://localhost:5000\n')
    app.run(debug=True, port=5000)
