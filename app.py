from flask import Flask, render_template, request, jsonify, send_file
import database
from scraper import SmartScraper
import threading
import webbrowser
import os
import time
import sys
import atexit
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from concurrent.futures import ThreadPoolExecutor
import uuid
from functools import wraps
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

if getattr(sys, 'frozen', False):
    template_folder = os.path.join(sys._MEIPASS, 'templates')
    static_folder = os.path.join(sys._MEIPASS, 'static')
    app = Flask(__name__, template_folder=template_folder, static_folder=static_folder)
else:
    app = Flask(__name__)

scraper = SmartScraper()
executor = ThreadPoolExecutor(max_workers=3)
tasks = {}
last_ping_time = time.time()
MAX_CONCURRENT_TASKS = 3

def handle_errors(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        try:
            return f(*args, **kwargs)
        except Exception as e:
            logger.exception("Unhandled error in route")
            return jsonify({"error": str(e)}), 500
    return wrapper

# ── إحصاء المهام الجارية ──────────────────────────────────
def count_running_tasks():
    return sum(1 for t in tasks.values() if t.get("status") == "running")

# ── تنظيف قاعدة البيانات مع إغلاق المنفذ ────────────────
def cleanup_database():
    """إغلاق الـ executor ثم حذف قاعدة البيانات"""
    try:
        executor.shutdown(wait=False)          # لا تنتظر المهام الحالية
        database.delete_database_file()
        logger.info("Database file deleted on exit.")
    except Exception as e:
        logger.error(f"Failed to delete database: {e}")

atexit.register(cleanup_database)

# ── دوال الخروج القسري مع تنظيف ────────────────────────
def force_exit():
    cleanup_database()
    os._exit(0)

@app.route('/')
def index():
    return render_template('index.html')

_browser_status = {"ready": False, "error": None, "task_id": None}

@app.route('/api/start_browser', methods=['POST'])
def api_start_browser():
    data = request.json
    url = data.get('url')
    if not url:
        return jsonify({"error": "URL is required"}), 400

    task_id = str(uuid.uuid4())
    _browser_status["ready"] = False
    _browser_status["error"] = None
    _browser_status["task_id"] = task_id

    def _launch():
        try:
            scraper.start_browser(url)
            _browser_status["ready"] = True
        except Exception as e:
            _browser_status["error"] = str(e)

    threading.Thread(target=_launch, daemon=True).start()

    return jsonify({
        "status": "pending",
        "task_id": task_id,
        "message": "Browser is launching..."
    })

@app.route('/api/browser_status', methods=['GET'])
def api_browser_status():
    if _browser_status.get("ready"):
        return jsonify({"status": "ready", "message": "Browser opened successfully."})
    elif _browser_status.get("error"):
        return jsonify({"status": "error", "message": _browser_status["error"]}), 500
    else:
        return jsonify({"status": "loading", "message": "Browser is opening..."})

@app.route('/api/extract_current_page', methods=['POST'])
@handle_errors
def api_extract_current_page():
    if not scraper.page:
        return jsonify({"error": "Browser is not open. Please start the browser first."}), 400
    
    data = request.json
    url = data.get('url', 'Interactive Mode')
    session_id = database.create_session(url)
    products = scraper.extract_current_page()
    for p in products:
        database.add_product(session_id, p)
    database.update_session(session_id, "completed", len(products))
    return jsonify({
        "message": "Scraping completed",
        "items_found": len(products),
        "session_id": session_id
    })

@app.route('/api/auto_extract', methods=['POST'])
@handle_errors
def api_auto_extract():
    if not scraper.page:
        return jsonify({"error": "Browser is not open. Please start the browser first."}), 400

    # منع تجاوز عدد المهام الجارية
    if count_running_tasks() >= MAX_CONCURRENT_TASKS:
        return jsonify({"error": "Maximum concurrent tasks reached. Please wait for current tasks to finish."}), 429

    data = request.json
    url = data.get('url', 'Auto Mode')
    max_pages = data.get('max_pages', 100)
    task_id = str(uuid.uuid4())
    tasks[task_id] = {"status": "running", "progress": 0, "message": "Starting..."}
    logger.info(f"Auto extract task {task_id} submitted")
    scraper.stop_requested = False

    def run():
        session_id = database.create_session(url)
        def save_callback(products_list):
            for p in products_list:
                database.add_product(session_id, p)
        try:
            result = scraper.auto_extract_all(save_callback, max_pages=max_pages)
            database.update_session(session_id, "completed", result['total_products'])
            tasks[task_id] = {
                "status": "completed",
                "progress": 100,
                "result": result,
                "message": f"Scraped {result['pages_scraped']} pages, {result['total_products']} products"
            }
            logger.info(f"Task {task_id} completed")
        except Exception as e:
            logger.exception(f"Task {task_id} failed")
            database.update_session(session_id, f"error: {str(e)}", 0)
            tasks[task_id] = {"status": "error", "progress": 0, "message": str(e)}

    executor.submit(run)
    return jsonify({"task_id": task_id, "message": "Auto extraction started in background."})

@app.route('/api/auto_scroll', methods=['POST'])
@handle_errors
def api_auto_scroll():
    if not scraper.page:
        return jsonify({"error": "Browser is not open. Please start the browser first."}), 400

    if count_running_tasks() >= MAX_CONCURRENT_TASKS:
        return jsonify({"error": "Maximum concurrent tasks reached. Please wait for current tasks to finish."}), 429

    data = request.json
    url = data.get('url', 'Auto Scroll Mode')
    task_id = str(uuid.uuid4())
    tasks[task_id] = {"status": "running", "progress": 0, "message": "Scrolling..."}
    logger.info(f"Auto scroll task {task_id} submitted")
    scraper.stop_requested = False

    def run():
        session_id = database.create_session(url)
        def save_callback(products_list):
            for p in products_list:
                database.add_product(session_id, p)
        try:
            result = scraper.auto_scroll_and_extract(save_callback)
            database.update_session(session_id, "completed", result['total_products'])
            tasks[task_id] = {
                "status": "completed",
                "progress": 100,
                "result": result,
                "message": f"Scrolled and extracted {result['total_products']} products"
            }
            logger.info(f"Task {task_id} completed")
        except Exception as e:
            logger.exception(f"Task {task_id} failed")
            database.update_session(session_id, f"error: {str(e)}", 0)
            tasks[task_id] = {"status": "error", "progress": 0, "message": str(e)}

    executor.submit(run)
    return jsonify({"task_id": task_id, "message": "Auto scroll started in background."})

@app.route('/api/task_status/<task_id>')
def task_status(task_id):
    task = tasks.get(task_id)
    if not task:
        return jsonify({"error": "Task not found"}), 404
    return jsonify(task)

@app.route('/api/stop_scraping', methods=['POST'])
@handle_errors
def api_stop_scraping():
    scraper.stop_requested = True
    return jsonify({"success": True, "message": "Scraping stopped successfully."})

@app.route('/api/products', methods=['GET'])
def api_products():
    search = request.args.get('search', '')
    sort_by = request.args.get('sort_by', 'date_desc')
    products = database.get_all_products(search_query=search, sort_by=sort_by)
    return jsonify(products)

@app.route('/api/products/<int:product_id>', methods=['DELETE'])
@handle_errors
def api_delete_product(product_id):
    database.delete_product(product_id)
    return jsonify({"success": True})

@app.route('/api/products/bulk_delete', methods=['POST'])
@handle_errors
def api_bulk_delete():
    data = request.json
    ids = data.get('ids', [])
    if not ids:
        return jsonify({"error": "No product IDs provided"}), 400
    deleted = database.delete_multiple_products(ids)
    return jsonify({"success": True, "deleted_count": deleted})

@app.route('/api/products/all', methods=['DELETE'])
@handle_errors
def api_delete_all_products():
    database.delete_all_data()   # تمسح كل شيء (منتجات + جلسات)
    return jsonify({"success": True, "deleted_count": "all data cleared"})

@app.route('/api/stats', methods=['GET'])
def api_stats():
    stats = database.get_stats()
    return jsonify(stats)

@app.route('/api/export', methods=['GET'])
def api_export():
    products = database.get_all_products()
    
    wb = Workbook()
    ws = wb.active
    ws.title = "Scraped Products"
    
    headers = ['ID', 'Title', 'Price', 'Stock Status', 'Source', 'Product URL', 'Image URL', 'Date Added']
    ws.append(headers)
    
    header_fill = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
    header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
    center_align = Alignment(horizontal="center", vertical="center", wrap_text=False)
    left_align = Alignment(horizontal="left", vertical="center", wrap_text=False)
    right_align = Alignment(horizontal="right", vertical="center", wrap_text=False)
    
    thin_border = Border(
        left=Side(style='thin', color='BFBFBF'),
        right=Side(style='thin', color='BFBFBF'),
        top=Side(style='thin', color='BFBFBF'),
        bottom=Side(style='thin', color='BFBFBF')
    )
    
    for col_idx, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center_align
        cell.border = thin_border
        
    for idx, p in enumerate(products, 2):
        stock_text = p.get('stock_status', 'Unknown')
        if stock_text == 'In Stock':
            stock_text = 'In Stock'
        elif stock_text == 'Out of Stock':
            stock_text = 'Out of Stock'
        else:
            stock_text = 'Unknown'
            
        row_data = [
            p['id'], p['title'], p['price'], stock_text, p['source_domain'], 
            p['product_url'], p['image_url'], p['date_added']
        ]
        ws.append(row_data)
        
    for row in ws.iter_rows(min_row=2, max_row=len(products)+1, min_col=1, max_col=len(headers)):
        for cell in row:
            cell.border = thin_border
            cell.font = Font(name="Segoe UI", size=10)
            if cell.column in [1, 3, 4, 8]:
                cell.alignment = center_align
            elif cell.column in [2]:
                has_arabic = any(ord(c) > 128 for c in str(cell.value or ''))
                cell.alignment = right_align if has_arabic else left_align
            else:
                cell.alignment = left_align
                
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val = str(cell.value or '')
            val_len = len(val)
            if cell.column in [6, 7]:
                val_len = min(val_len, 35)
            if val_len > max_len:
                max_len = val_len
        ws.column_dimensions[col_letter].width = max(max_len + 3, 12)
        
    tmp_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'temp_exports')
    os.makedirs(tmp_dir, exist_ok=True)
    now = time.time()
    for f in os.listdir(tmp_dir):
        fp = os.path.join(tmp_dir, f)
        if os.path.isfile(fp) and (now - os.path.getmtime(fp)) > 600:
            os.unlink(fp)
    export_filename = f'smart_scraper_export_{int(now)}.xlsx'
    export_path = os.path.join(tmp_dir, export_filename)
    wb.save(export_path)
        
    return send_file(export_path, as_attachment=True, download_name=export_filename)

@app.route('/api/ping', methods=['POST'])
def api_ping():
    global last_ping_time
    last_ping_time = time.time()
    return jsonify({"status": "alive"})

def monitor_browser_status():
    global last_ping_time
    while True:
        time.sleep(2)
        if time.time() - last_ping_time > 45:
            print("التبويبة أُغلقت، جاري الإيقاف النهائي...")
            scraper.stop_requested = True
            time.sleep(3)
            force_exit()

def open_browser():
    for _ in range(20):
        try:
            import urllib.request
            urllib.request.urlopen("http://127.0.0.1:5000/api/ping", timeout=1)
            break
        except Exception:
            time.sleep(1)
    webbrowser.open_new("http://127.0.0.1:5000")

def auto_shutdown_after_two_hours():
    time.sleep(2 * 60 * 60)
    print("انتهت المهلة الزمنية (ساعتين). جاري الإغلاق...")
    scraper.stop_requested = True
    time.sleep(3)
    force_exit()

if __name__ == '__main__':
    print("Starting Smart Web Scraper...")
    last_ping_time = time.time() + 100
    
    threading.Thread(target=open_browser, daemon=True).start()
    threading.Thread(target=monitor_browser_status, daemon=True).start()
    threading.Thread(target=auto_shutdown_after_two_hours, daemon=True).start()
    
    app.run(host='127.0.0.1', port=5000, debug=False)