import sqlite3
import os
import sys
import json
from datetime import datetime
from urllib.parse import urlparse

DB_NAME = 'smart_scraper.db'

def get_db_dir():
    """Get the correct directory for the database file.
    When running as a frozen exe, use the exe's directory.
    When running as a script, use the script's directory.
    """
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    else:
        return os.path.dirname(os.path.abspath(__file__))

def get_db_connection():
    db_path = os.path.join(get_db_dir(), DB_NAME)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def init_db():
    conn = get_db_connection()
    c = conn.cursor()
    
    c.execute('''
        CREATE TABLE IF NOT EXISTS scrape_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            date TEXT NOT NULL,
            status TEXT NOT NULL,
            items_found INTEGER DEFAULT 0
        )
    ''')
    
    c.execute('''
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER,
            title TEXT,
            price TEXT,
            image_url TEXT,
            product_url TEXT,
            source_domain TEXT,
            category TEXT,
            file_type TEXT,
            date_added TEXT,
            stock_status TEXT DEFAULT 'Unknown',
            normalized_url TEXT UNIQUE,
            product_hash TEXT,
            FOREIGN KEY (session_id) REFERENCES scrape_sessions (id)
        )
    ''')
    
    # Add missing columns gracefully
    existing_columns = [col[1] for col in c.execute("PRAGMA table_info(products)").fetchall()]
    if 'stock_status' not in existing_columns:
        c.execute("ALTER TABLE products ADD COLUMN stock_status TEXT DEFAULT 'Unknown'")
    if 'normalized_url' not in existing_columns:
        c.execute("ALTER TABLE products ADD COLUMN normalized_url TEXT")
        try:
            c.execute("CREATE UNIQUE INDEX idx_normalized_url ON products(normalized_url)")
        except sqlite3.OperationalError:
            pass
    if 'product_hash' not in existing_columns:
        c.execute("ALTER TABLE products ADD COLUMN product_hash TEXT")
    
    c.execute("CREATE INDEX IF NOT EXISTS idx_products_title ON products(title)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_products_source_domain ON products(source_domain)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_products_date_added ON products(date_added)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_products_product_hash ON products(product_hash)")
    
    conn.commit()
    conn.close()

def create_session(url):
    conn = get_db_connection()
    c = conn.cursor()
    date_str = datetime.now().isoformat()
    c.execute("INSERT INTO scrape_sessions (url, date, status) VALUES (?, ?, ?)", (url, date_str, "running"))
    session_id = c.lastrowid
    conn.commit()
    conn.close()
    return session_id

def update_session(session_id, status, items_found):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("UPDATE scrape_sessions SET status = ?, items_found = ? WHERE id = ?", (status, items_found, session_id))
    conn.commit()
    conn.close()

def add_product(session_id, product_data):
    conn = get_db_connection()
    c = conn.cursor()
    
    product_url = product_data.get('product_url', '')
    
    # ---- الإصلاح: تجاهل المنتجات برابط فارغ أو غير صالح ----
    if not product_url:
        conn.close()
        return
    
    try:
        parsed = urlparse(product_url)
        if not parsed.scheme or not parsed.netloc:
            conn.close()
            return
    except Exception:
        conn.close()
        return
    # -------------------------------------------------
    
    normalized_url = product_data.get('normalized_url')
    if not normalized_url:
        normalized_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"
    
    product_hash = product_data.get('product_hash')
    if not product_hash:
        combined = f"{normalized_url}|{product_data.get('title','').strip().lower()}|{product_data.get('price','')}|{product_data.get('image_url','')}"
        product_hash = str(hash(combined))
    
    date_str = datetime.now().isoformat()
    
    c.execute('''
        INSERT OR IGNORE INTO products 
        (session_id, title, price, image_url, product_url, source_domain, category, file_type, date_added, stock_status, normalized_url, product_hash)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        session_id,
        product_data.get('title', ''),
        product_data.get('price', ''),
        product_data.get('image_url', ''),
        product_url,
        product_data.get('source_domain', ''),
        product_data.get('category', 'General'),
        product_data.get('file_type', 'image/jpeg'),
        date_str,
        product_data.get('stock_status', 'Unknown'),
        normalized_url,
        product_hash
    ))
    
    conn.commit()
    conn.close()

# ---- قائمة الترتيب المسموح بها ----
VALID_SORTS = {'date_desc', 'date_asc', 'price_desc', 'price_asc'}

def get_all_products(search_query=None, sort_by='date_desc'):
    # ---- الإصلاح: التحقق من صحة المدخلات ----
    if sort_by not in VALID_SORTS:
        sort_by = 'date_desc'
    # -----------------------------------------
    
    conn = get_db_connection()
    c = conn.cursor()
    
    query = "SELECT * FROM products"
    params = []
    
    if search_query:
        query += " WHERE title LIKE ? OR source_domain LIKE ?"
        params.extend([f"%{search_query}%", f"%{search_query}%"])
        
    if sort_by == 'date_desc':
        query += " ORDER BY date_added DESC"
    elif sort_by == 'date_asc':
        query += " ORDER BY date_added ASC"
    elif sort_by == 'price_desc':
        query += " ORDER BY CAST(REPLACE(REPLACE(REPLACE(price, '$', ''), '€', ''), ',', '') AS FLOAT) DESC"
    elif sort_by == 'price_asc':
        query += " ORDER BY CAST(REPLACE(REPLACE(REPLACE(price, '$', ''), '€', ''), ',', '') AS FLOAT) ASC"
    
    c.execute(query, params)
    rows = c.fetchall()
    conn.close()
    
    return [dict(ix) for ix in rows]

def get_stats():
    conn = get_db_connection()
    c = conn.cursor()
    
    c.execute("SELECT COUNT(*) FROM products")
    total_products = c.fetchone()[0]
    
    c.execute("SELECT COUNT(DISTINCT source_domain) FROM products")
    total_sources = c.fetchone()[0]
    
    c.execute("SELECT COUNT(*) FROM scrape_sessions")
    total_sessions = c.fetchone()[0]
    
    conn.close()
    
    return {
        "total_products": total_products,
        "total_sources": total_sources,
        "total_sessions": total_sessions
    }
    
def delete_product(product_id):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM products WHERE id = ?", (product_id,))
    conn.commit()
    conn.close()

def delete_multiple_products(product_ids):
    """Delete multiple products by their IDs in a single transaction."""
    if not product_ids:
        return 0
    conn = get_db_connection()
    c = conn.cursor()
    placeholders = ','.join('?' for _ in product_ids)
    c.execute(f"DELETE FROM products WHERE id IN ({placeholders})", product_ids)
    deleted = c.rowcount
    conn.commit()
    conn.close()
    return deleted

def delete_all_products():
    """Delete all products from the database."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM products")
    deleted = c.rowcount
    conn.commit()
    conn.close()
    return deleted

# ---- الإصلاح: دالة مستقلة تماماً ----
def delete_all_data():
    """Delete all products and sessions, reset autoincrement."""
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM products")
    c.execute("DELETE FROM scrape_sessions")
    c.execute("DELETE FROM sqlite_sequence WHERE name IN ('products', 'scrape_sessions')")
    conn.commit()
    conn.close()
# ------------------------------------

def delete_database_file():
    """حذف ملف قاعدة البيانات بالكامل"""
    db_path = os.path.join(get_db_dir(), DB_NAME)
    if os.path.exists(db_path):
        os.remove(db_path)

# Initialize DB on import
init_db()